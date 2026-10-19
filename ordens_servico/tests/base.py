from datetime import timedelta
from itertools import count

from django.contrib.auth.models import Permission

from orcamentos.models import Orcamento
from orcamentos.tests.base import (
    OrcamentoAPITestCase,
    criar_colaborador,
    criar_usuario,
    hoje,
    url,
)

from ..enums import AcaoHistoricoOrdemServicoEnum, StatusOrdemServicoEnum
from ..fluxo import registrar_transicao
from ..models import ConclusaoOrdemServico, HistoricoOrdemServico, OrdemServico


_sequencia = count(1)


MENSAGEM_SEM_PERMISSAO_DEFINICAO = (
    "O usuário não possui permissão para definir ordens de serviço."
)

MENSAGEM_SEM_PERMISSAO_CANCELAMENTO = (
    "O usuário não possui permissão para cancelar ordens de serviço."
)


# Início, pausa e conclusão pela função central do fluxo, sem passar
# pelas rotas do técnico.
PASSOS_EXECUCAO = {
    "AGUARDANDO_EXECUCAO": [],
    "EM_EXECUCAO": [
        (
            StatusOrdemServicoEnum.EM_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.INICIO,
            {},
        ),
    ],
    "PAUSADA": [
        (
            StatusOrdemServicoEnum.EM_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.INICIO,
            {},
        ),
        (
            StatusOrdemServicoEnum.PAUSADA,
            AcaoHistoricoOrdemServicoEnum.PAUSA,
            {"motivo_pausa": "FALTA_MATERIAL"},
        ),
    ],
    "CONCLUIDA": [
        (
            StatusOrdemServicoEnum.EM_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.INICIO,
            {},
        ),
        (
            StatusOrdemServicoEnum.CONCLUIDA,
            AcaoHistoricoOrdemServicoEnum.CONCLUSAO,
            {},
        ),
    ],
}


def permissoes_ordem_servico(*codenames):
    permissoes = list(
        Permission.objects.filter(
            content_type__app_label="ordens_servico",
            codename__in=codenames,
        )
    )

    if len(permissoes) != len(codenames):
        raise AssertionError(
            f"Permissões não encontradas: {codenames}"
        )

    return permissoes


def criar_usuario_ordem_servico(
    username,
    first_name="",
    permissoes=(),
    **extra
):
    usuario = criar_usuario(username, first_name, **extra)

    if permissoes:
        usuario.user_permissions.set(
            permissoes_ordem_servico(*permissoes)
        )

    return usuario


def criar_tecnico(
    nome="Técnico",
    cargo="TECNICO",
    com_permissao=True,
    usuario_ativo=True,
    acesso_sistema=True,
    ativo=True
):
    usuario = criar_usuario_ordem_servico(
        f"tecnico{next(_sequencia)}@prestserv.test",
        first_name=nome,
        permissoes=(
            ("executar_ordem_servico",)
            if com_permissao
            else ()
        ),
        is_active=usuario_ativo,
    )

    return criar_colaborador(
        nome,
        cargo,
        usuario=usuario,
        acesso_sistema=acesso_sistema,
        ativo=ativo,
    )


class OrdemServicoTestCase(OrcamentoAPITestCase):
    """Fixtures e atalhos compartilhados, sobre os do orçamento."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.usuario_consulta_ordem_servico = criar_usuario(
            "consulta.os@prestserv.test", "Consulta OS"
        )
        cls.usuario_consulta_ordem_servico.user_permissions.set(
            permissoes_ordem_servico("view_ordemservico")
        )

        # Cada usuário tem só a permissão própria da sua ação: as ações
        # não exigem view_ordemservico.
        cls.usuario_definicao_ordem_servico = criar_usuario_ordem_servico(
            "definicao.os@prestserv.test",
            "Definição OS",
            ["definir_ordem_servico"]
        )
        cls.usuario_cancelamento_ordem_servico = criar_usuario_ordem_servico(
            "cancelamento.os@prestserv.test",
            "Cancelamento OS",
            ["cancelar_ordem_servico"]
        )

        # Técnicos elegíveis para a OS. Os colaboradores do orçamento
        # (Carlos e Ana) só podem avaliar orçamentos.
        cls.tecnico = criar_tecnico("Rafael Técnico")
        cls.gestor_executor = criar_tecnico(
            "Gabriela Gestora",
            cargo="GESTOR"
        )

    def nova_ordem_servico(self, **campos):
        # Direto no banco, sobre um orçamento aprovado criado também
        # direto no banco, sem o fluxo da aprovação. A Conclusão nasce
        # junto com a OS, vazia.
        orcamento = Orcamento.objects.create(
            criado_por=self.usuario_decisao,
            status="APROVADO"
        )

        ordem_servico = OrdemServico.objects.create(
            orcamento=orcamento,
            **campos
        )

        ConclusaoOrdemServico.objects.create(
            ordem_servico=ordem_servico
        )

        return ordem_servico

    def criar_ordem_servico_pela_aprovacao(self, com_avaliacao=False):
        # Pela API, com o fluxo do orçamento até a aprovação, que cria a
        # OS. Com avaliação, o orçamento tem um item FIXO e um item sob
        # avaliação já precificado.
        if com_avaliacao:
            orcamento_id = self.criar_em_precificacao()
            self.concluir_precificacao(orcamento_id)
            self.registrar_envio(orcamento_id)

        else:
            orcamento_id = self.criar_aguardando_aprovacao()

        self.aprovar(orcamento_id)

        return OrdemServico.objects.get(orcamento_id=orcamento_id)

    def ordem_servico_em(self, status, **definicao):
        """
        OS levada até o status pelo fluxo: a definição e o cancelamento
        pela API; o início, a pausa e a conclusão pela função central, com
        o usuário do técnico responsável.
        """
        ordem_servico = self.nova_ordem_servico()

        if status == "DEFINICAO":
            return ordem_servico

        if status == "CANCELADA":
            self.assertResposta(self.cancelar(ordem_servico.id), 200)
            ordem_servico.refresh_from_db()
            return ordem_servico

        self.assertResposta(
            self.definir(
                ordem_servico.id,
                self.dados_definicao_ordem_servico(**definicao)
            ),
            200
        )
        ordem_servico.refresh_from_db()

        for status_novo, acao, campos in PASSOS_EXECUCAO[status]:
            registrar_transicao(
                ordem_servico,
                status_novo,
                acao,
                ordem_servico.tecnico_responsavel.usuario,
                **campos
            )

        return ordem_servico

    def estado(self, ordem_servico_id):
        ordem_servico = OrdemServico.objects.get(pk=ordem_servico_id)

        return {
            "status": ordem_servico.status,
            "prioridade": ordem_servico.prioridade,
            "tecnico_responsavel": ordem_servico.tecnico_responsavel_id,
            "data_prevista": ordem_servico.data_prevista,
            "observacoes_definicao": ordem_servico.observacoes_definicao,
            "definido_em": ordem_servico.definido_em,
            "cancelado_em": ordem_servico.cancelado_em,
            "cancelado_por": ordem_servico.cancelado_por_id,
            "motivo_cancelamento": ordem_servico.motivo_cancelamento,
            "historico": HistoricoOrdemServico.objects.filter(
                ordem_servico_id=ordem_servico_id
            ).count(),
        }

    def assertNaoMudou(self, ordem_servico_id, antes):
        self.assertEqual(self.estado(ordem_servico_id), antes)

    # Leituras pela API, com o usuário que tem view_ordemservico

    def consultar(self, nome, pk=None):
        resposta = self.como(self.usuario_consulta_ordem_servico).get(
            url(nome, pk)
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    def listar_ordens_servico(self):
        return self.consultar("ordens-servico-listar")

    def detalhar_ordem_servico(self, ordem_servico_id):
        return self.consultar("ordens-servico-detalhar", ordem_servico_id)

    def historico_ordem_servico(self, ordem_servico_id):
        return self.consultar("ordens-servico-historico", ordem_servico_id)

    # Ações pela API, com o usuário que tem a permissão de cada uma

    def dados_definicao_ordem_servico(self, tecnico=None, data=None, **extra):
        return {
            "tecnico_responsavel": (tecnico or self.tecnico).id,
            "data_prevista": (
                data or hoje() + timedelta(days=2)
            ).isoformat(),
            **extra,
        }

    def definir(self, ordem_servico_id, dados=None, usuario=None):
        return self.como(
            usuario or self.usuario_definicao_ordem_servico
        ).post(
            url("ordens-servico-definir", ordem_servico_id),
            self.dados_definicao_ordem_servico() if dados is None else dados,
            format="json"
        )

    def redefinir(self, ordem_servico_id, dados, usuario=None):
        return self.como(
            usuario or self.usuario_definicao_ordem_servico
        ).post(
            url("ordens-servico-redefinir", ordem_servico_id),
            dados,
            format="json"
        )

    def cancelar(self, ordem_servico_id, dados=None, usuario=None):
        return self.como(
            usuario or self.usuario_cancelamento_ordem_servico
        ).post(
            url("ordens-servico-cancelar", ordem_servico_id),
            (
                {"descricao": "Cliente desistiu do serviço."}
                if dados is None
                else dados
            ),
            format="json"
        )

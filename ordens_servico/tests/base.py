from django.contrib.auth.models import Permission

from orcamentos.models import Orcamento
from orcamentos.tests.base import OrcamentoAPITestCase, criar_usuario, url

from ..models import ConclusaoOrdemServico, OrdemServico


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

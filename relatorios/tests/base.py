from contextlib import nullcontext
from datetime import date, time

from django.contrib.auth.models import Permission

from orcamentos.tests.base import (
    criar_colaborador_do_grupo,
    criar_usuario,
    instante_local,
    relogio_em,
    url,
)
from ordens_servico.tests.base import OrdemServicoTestCase


# O dia de "hoje" da maioria dos testes, no meio do mês.
HOJE = date(2026, 11, 18)

MENSAGEM_SEM_PERMISSAO_RELATORIOS = (
    "O usuário não possui permissão para ver os relatórios."
)

MENSAGEM_DATA_INVALIDA = "Informe uma data válida, no formato AAAA-MM-DD."


def permissao_ver_relatorios():
    return Permission.objects.get(
        content_type__app_label="relatorios",
        codename="ver_relatorios",
    )


def criar_usuario_relatorios(username, permissoes=()):
    """
    Usuário com a permissão de ver os relatórios e só as permissões de
    orçamento dadas, sem as de ver todos.
    """
    usuario = criar_usuario(
        username,
        permissoes=permissoes,
        ver_todos=False
    )
    usuario.user_permissions.add(permissao_ver_relatorios())

    return usuario


def chaves_com_texto(dados, texto):
    """As chaves, em qualquer nível da resposta, que contêm o texto."""
    if isinstance(dados, dict):
        return {
            chave
            for chave, valor in dados.items()
            if texto in chave
        } | {
            chave
            for valor in dados.values()
            for chave in chaves_com_texto(valor, texto)
        }

    if isinstance(dados, list):
        return {
            chave
            for valor in dados
            for chave in chaves_com_texto(valor, texto)
        }

    return set()


class RelatoriosTestCase(OrdemServicoTestCase):
    """
    Atalhos para criar orçamentos e ordens de serviço em instantes fixos,
    sempre pelo fluxo da API, e para ler o Início e os relatórios.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.gestor_do_grupo = criar_colaborador_do_grupo(
            "Gestor do Painel",
            "GESTOR"
        )
        cls.atendente_do_grupo = criar_colaborador_do_grupo(
            "Atendente do Painel",
            "ATENDENTE"
        )
        cls.tecnico_do_grupo = criar_colaborador_do_grupo(
            "Técnico do Painel",
            "TECNICO"
        )

    # Relógio

    def em(self, dia, hora=time(12, 0)):
        """Congela o relógio numa hora local do dia."""
        return relogio_em(instante_local(dia, hora))

    # Leituras

    def obter(self, nome, usuario=None, parametros=None, instante=None):
        relogio = (
            relogio_em(instante)
            if instante is not None
            else nullcontext()
        )

        with relogio:
            return self.como(usuario).get(url(nome), parametros or {})

    def pedir_relatorio(
        self,
        nome,
        usuario=None,
        dia=HOJE,
        hora=time(12, 0),
        **parametros
    ):
        """A resposta do relatório, pelo gestor do grupo por padrão."""
        return self.obter(
            nome,
            usuario or self.gestor_do_grupo.usuario,
            parametros,
            instante=instante_local(dia, hora)
        )

    def relatorio(
        self,
        nome,
        usuario=None,
        dia=HOJE,
        hora=time(12, 0),
        **parametros
    ):
        resposta = self.pedir_relatorio(
            nome,
            usuario,
            dia,
            hora,
            **parametros
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    def inicio(self, usuario=None, dia=HOJE, hora=time(12, 0)):
        resposta = self.obter(
            "inicio-painel",
            usuario or self.gestor_do_grupo.usuario,
            instante=instante_local(dia, hora)
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    # Orçamentos criados pelo fluxo, com o relógio no instante dado

    def a_enviar_em(self, dia, hora=time(12, 0), quantidade="3"):
        with self.em(dia, hora):
            return self.criar_a_enviar(quantidade)

    def aguardando_em(self, dia, hora=time(12, 0), quantidade="3"):
        with self.em(dia, hora):
            orcamento_id = self.criar_a_enviar(quantidade)
            self.registrar_envio(orcamento_id)

        return orcamento_id

    def aprovado_em(self, dia, hora=time(12, 0), quantidade="3"):
        # 3 x 80,00 = 240,00 por padrão, concluído, enviado e aprovado no
        # mesmo instante.
        orcamento_id = self.aguardando_em(dia, hora, quantidade)

        with self.em(dia, hora):
            self.aprovar(orcamento_id)

        return orcamento_id

    def reprovado_em(
        self,
        dia,
        hora=time(12, 0),
        quantidade="3",
        motivo="PRECO",
        descricao=""
    ):
        orcamento_id = self.aguardando_em(dia, hora, quantidade)

        with self.em(dia, hora):
            self.reprovar(orcamento_id, motivo, descricao)

        return orcamento_id

    # Ordens de serviço criadas pelo fluxo, com o relógio no dia dado

    def os_em(self, status, dia=HOJE, hora=time(12, 0), **definicao):
        """
        OS levada até o status no dia, sobre um orçamento criado direto no
        banco. A definição aceita o técnico e a data prevista.
        """
        with self.em(dia, hora):
            return self.ordem_servico_em(status, **definicao)

    def os_do_cliente_em(
        self,
        status,
        dia=HOJE,
        hora=time(12, 0),
        **definicao
    ):
        """
        OS nascida da aprovação de um orçamento do cliente padrão, levada
        até o status no dia.
        """
        with self.em(dia, hora):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao()

            if status == "DEFINICAO":
                return ordem_servico

            self.assertResposta(
                self.definir(
                    ordem_servico.id,
                    self.dados_definicao_ordem_servico(**definicao)
                ),
                200
            )

            if status in ("EM_EXECUCAO", "PAUSADA", "CONCLUIDA"):
                self.assertResposta(self.iniciar(ordem_servico.id), 200)

            if status == "PAUSADA":
                self.assertResposta(self.pausar(ordem_servico.id), 200)

            if status == "CONCLUIDA":
                self.assertResposta(
                    self.salvar_conclusao(ordem_servico.id),
                    200
                )
                self.assertResposta(self.concluir(ordem_servico.id), 200)

            if status == "CANCELADA":
                self.assertResposta(self.cancelar(ordem_servico.id), 200)

        ordem_servico.refresh_from_db()

        return ordem_servico

    def aprovar_reprovado_em(self, orcamento_id, dia, hora=time(12, 0)):
        with self.em(dia, hora):
            resposta = self.como(self.usuario_decisao).post(
                url("orcamentos-aprovar-reprovado", orcamento_id),
                {"motivo": "Cliente voltou atrás"},
                format="json"
            )

        self.assertResposta(resposta, 200)

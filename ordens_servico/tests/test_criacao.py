from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

from orcamentos.enums import AcaoHistoricoOrcamentoEnum
from orcamentos.fluxo import registrar_aprovacao
from orcamentos.models import HistoricoOrcamento
from orcamentos.tests.base import (
    MENSAGEM_CLIENTE_INATIVO,
    hoje,
    instante_local,
    relogio_em,
    url,
)
from orcamentos.tests.test_aprovacao_reprovado import (
    AprovacaoReprovadoTestCase,
)

from ..models import (
    ConclusaoOrdemServico,
    HistoricoOrdemServico,
    OrdemServico,
)


class CriacaoOrdemServicoTests(AprovacaoReprovadoTestCase):
    """
    A OS nasce na aprovação do orçamento, normal ou de reprovado, na
    mesma transação da aprovação.
    """

    def historico(self, ordem_servico):
        return [
            (
                registro.acao,
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
            )
            for registro in HistoricoOrdemServico.objects.filter(
                ordem_servico=ordem_servico
            )
        ]

    def assertCriouOrdemServico(self, orcamento_id, usuario):
        ordem_servico = OrdemServico.objects.get(orcamento_id=orcamento_id)

        self.assertEqual(ordem_servico.status, "DEFINICAO")
        self.assertEqual(self.historico(ordem_servico), [
            ("CRIACAO", "", "DEFINICAO", usuario),
        ])

        return ordem_servico

    def assertNaoAprovou(self, orcamento_id):
        orcamento = self.recarregar(orcamento_id)

        self.assertEqual(orcamento.status, "AGUARDANDO_APROVACAO")
        self.assertIsNone(orcamento.decisao_em)
        self.assertIsNone(orcamento.decisao_registrada_por)
        self.assertFalse(
            HistoricoOrcamento.objects.filter(
                orcamento_id=orcamento_id,
                acao="DECISAO"
            ).exists()
        )
        self.assertFalse(OrdemServico.objects.exists())
        self.assertFalse(ConclusaoOrdemServico.objects.exists())

    def falha_no_registro_da_criacao(self):
        # O registro da criação é a última escrita da criação da OS.
        return mock.patch.object(
            HistoricoOrdemServico.objects,
            "create",
            side_effect=RuntimeError("falha simulada")
        )

    def test_aprovacao_cria_uma_ordem_servico_em_definicao(self):
        orcamento_id = self.criar_aguardando_aprovacao()
        instante = instante_local(hoje() + timedelta(days=1), time(9, 30))

        with relogio_em(instante):
            self.aprovar(orcamento_id)

        ordem_servico = self.assertCriouOrdemServico(
            orcamento_id,
            self.usuario_decisao
        )
        self.assertEqual(OrdemServico.objects.count(), 1)

        # A OS e o registro da criação têm o instante da decisão.
        self.assertEqual(self.recarregar(orcamento_id).decisao_em, instante)
        self.assertEqual(ordem_servico.criado_em, instante)

        registro = HistoricoOrdemServico.objects.get(
            ordem_servico=ordem_servico
        )
        self.assertEqual(
            (
                registro.registrado_em,
                registro.motivo_pausa,
                registro.descricao,
                registro.dados,
            ),
            (instante, "", "", {})
        )

        conclusao = ordem_servico.conclusao
        self.assertEqual(
            (
                conclusao.descricao_solucao,
                conclusao.observacoes,
                conclusao.atualizado_em,
                conclusao.atualizado_por,
            ),
            ("", "", None, None)
        )

    def test_aprovacao_de_reprovado_que_termina_em_aprovado_cria(self):
        casos = [
            ("na validade", self.na_validade),
            ("vencido sem preço alterado", self.vencido),
        ]

        for descricao, relogio in casos:
            with self.subTest(descricao):
                orcamento_id = self.criar_reprovado("MANUAL")

                with relogio(orcamento_id):
                    resposta = self.aprovar_reprovado(orcamento_id)

                self.assertResposta(resposta, 200)
                self.assertEqual(resposta.json()["status"], "APROVADO")
                self.assertCriouOrdemServico(
                    orcamento_id,
                    self.usuario_decisao
                )

    def test_aprovacao_de_reprovado_que_volta_para_a_enviar_nao_cria(self):
        orcamento_id = self.criar_reprovado("MANUAL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")
        self.assertFalse(OrdemServico.objects.exists())

        # A OS nasce na aprovação depois do reenvio.
        self.registrar_envio(orcamento_id)
        self.aprovar(orcamento_id)

        self.assertCriouOrdemServico(orcamento_id, self.usuario_decisao)
        self.assertEqual(OrdemServico.objects.count(), 1)

    def test_decisao_que_nao_aprova_nao_cria(self):
        reprovado_id = self.criar_aguardando_aprovacao()
        self.reprovar(reprovado_id)

        recusado_id = self.criar_aguardando_aprovacao()
        self.desativar_cliente()

        resposta = self.como(self.usuario_decisao).post(
            url("orcamentos-aprovar", recusado_id),
            format="json"
        )

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertEqual(self.recarregar(reprovado_id).status, "REPROVADO")
        self.assertFalse(OrdemServico.objects.exists())

    def test_falha_na_criacao_desfaz_a_aprovacao(self):
        orcamento_id = self.criar_aguardando_aprovacao()
        api = self.como(self.usuario_decisao)
        api.raise_request_exception = False

        with (
            self.falha_no_registro_da_criacao(),
            self.assertLogs("django.request", "ERROR"),
        ):
            resposta = api.post(
                url("orcamentos-aprovar", orcamento_id),
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNaoAprovou(orcamento_id)

    def test_falha_na_criacao_desfaz_a_aprovacao_de_reprovado(self):
        casos = [
            ("na validade", self.na_validade),
            ("vencido sem preço alterado", self.vencido),
        ]

        for descricao, relogio in casos:
            with self.subTest(descricao):
                orcamento_id = self.criar_reprovado("MANUAL")
                antes = self.estado(orcamento_id)
                api = self.como(self.usuario_decisao)
                api.raise_request_exception = False

                with (
                    relogio(orcamento_id),
                    self.falha_no_registro_da_criacao(),
                    self.assertLogs("django.request", "ERROR"),
                ):
                    resposta = api.post(
                        url("orcamentos-aprovar-reprovado", orcamento_id),
                        {"motivo": "Cliente voltou atrás"},
                        format="json"
                    )

                # O orçamento continua reprovado, com a decisão, os preços,
                # as datas e o histórico como estavam.
                self.assertEqual(resposta.status_code, 500)
                self.assertNadaMudou(orcamento_id, antes)
                self.assertFalse(OrdemServico.objects.exists())
                self.assertFalse(ConclusaoOrdemServico.objects.exists())

    def test_rotina_da_aprovacao_desfaz_tudo_sem_depender_de_quem_chama(self):
        # Chamada direta, fora da transação do serializer: a própria
        # rotina da aprovação desfaz a transição quando a criação falha.
        orcamento_id = self.criar_aguardando_aprovacao()
        orcamento = self.recarregar(orcamento_id)

        with (
            self.falha_no_registro_da_criacao(),
            self.assertRaisesMessage(RuntimeError, "falha simulada"),
        ):
            registrar_aprovacao(
                orcamento,
                self.usuario_decisao,
                AcaoHistoricoOrcamentoEnum.DECISAO
            )

        self.assertNaoAprovou(orcamento_id)

from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from ordens_servico.models import OrdemServico

from ..enums import StatusOrcamentoEnum
from ..fluxo import TRANSICOES_PERMITIDAS
from ..models import HistoricoOrcamento, Orcamento
from .base import (
    MENSAGEM_CLIENTE_INATIVO,
    criar_usuario,
    hoje,
    instante_local,
    relogio_em,
    url,
)
from .test_decisao import MENSAGEM_SEM_PERMISSAO_DECISAO
from .test_reativacao import (
    MENSAGEM_LIMITE,
    ReativacaoTestCase,
    resumo_preco,
)


MENSAGEM_NAO_REPROVADO = (
    "Somente orçamentos com status Reprovado podem ser aprovados por "
    "esta operação."
)

MENSAGEM_SEM_VALIDADE = "O orçamento não possui data de validade definida."

MENSAGEM_APROVADO = "Orçamento aprovado com sucesso."

MENSAGEM_REENVIO = (
    "Os preços do orçamento foram atualizados. Reenvie a proposta ao "
    "cliente antes de registrar a aprovação."
)


class AprovacaoReprovadoTestCase(ReativacaoTestCase):
    """Atalhos para reprovar um orçamento e aprová-lo depois."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        # Quem também pode precificar confirma a aprovação que renova a
        # proposta vencida mantendo preços que não vêm do catálogo.
        cls.usuario_decisao_precificacao = criar_usuario(
            "decisao.precificacao@prestserv.test",
            "Decisão e precificação",
            ["decidir_orcamento", "precificar_orcamento"]
        )

    def criar_reprovado(self, forma_envio="EMAIL"):
        # 3 x 80,00 + 10 x 12,50 = 365,00, enviado e reprovado.
        orcamento_id = self.criar_com_dois_fixos(forma_envio)
        self.reprovar(orcamento_id, "OUTRO", "Cliente achou caro")
        return orcamento_id

    def aprovar_reprovado(
        self,
        orcamento_id,
        motivo="Cliente voltou atrás",
        usuario=None
    ):
        return self.como(usuario or self.usuario_decisao).post(
            url("orcamentos-aprovar-reprovado", orcamento_id),
            {} if motivo is None else {"motivo": motivo},
            format="json"
        )

    def na_validade(self, orcamento_id, hora=time(23, 59)):
        """Congela o relógio no último dia da validade."""
        validade = self.recarregar(orcamento_id).data_validade

        return relogio_em(instante_local(validade, hora))

    def estado(self, orcamento_id):
        orcamento = self.recarregar(orcamento_id)

        return {
            **super().estado(orcamento_id),
            "decisao_em": orcamento.decisao_em,
            "decisao_registrada_por": orcamento.decisao_registrada_por_id,
            "motivo_reprovacao": orcamento.motivo_reprovacao,
            "descricao_motivo_reprovacao": (
                orcamento.descricao_motivo_reprovacao
            ),
        }

    def assertNadaMudou(self, orcamento_id, antes):
        self.assertEqual(self.estado(orcamento_id), antes)


class AprovarReprovadoTests(AprovacaoReprovadoTestCase):
    def test_na_validade_aprova_direto_sem_consultar_o_catalogo(self):
        orcamento_id = self.criar_reprovado()
        antes = self.estado(orcamento_id)
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        self.mudar_catalogo(self.servico_fixo_metro, ativo=False)
        instante = instante_local(hoje() + timedelta(days=1), time(9, 30))

        with relogio_em(instante):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "APROVADO",
            "detail": MENSAGEM_APROVADO,
        })

        # Preços, total, datas e envio continuam os mesmos.
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "status": "APROVADO",
            "decisao_em": instante,
            "decisao_registrada_por": self.usuario_decisao.id,
            "motivo_reprovacao": "",
            "descricao_motivo_reprovacao": "",
            "historico": antes["historico"] + 1,
        })

    def test_ultimo_dia_da_validade_ainda_aprova_direto(self):
        orcamento_id = self.criar_reprovado()
        antes = self.estado(orcamento_id)
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.na_validade(orcamento_id):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "APROVADO")
        depois = self.estado(orcamento_id)

        for campo in ("valor_total", "concluido_em", "data_validade", "precos"):
            with self.subTest(campo):
                self.assertEqual(depois[campo], antes[campo])

    def test_vencido_sem_mudanca_aprova_com_data_da_proposta_e_validade_renovadas(
        self
    ):
        orcamento_id = self.criar_reprovado()
        antes = self.estado(orcamento_id)
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "APROVADO",
            "detail": MENSAGEM_APROVADO,
        })

        # O envio continua valendo: os preços da proposta não mudaram.
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "status": "APROVADO",
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "decisao_em": instante,
            "decisao_registrada_por": self.usuario_decisao.id,
            "motivo_reprovacao": "",
            "descricao_motivo_reprovacao": "",
            "historico": antes["historico"] + 1,
        })

    def test_vencido_com_servico_inativo_ou_incompativel_mantem_preco_e_aprova(
        self
    ):
        orcamento_id = self.criar_reprovado()
        self.mudar_catalogo(
            self.servico_fixo,
            ativo=False,
            preco=Decimal("95.00")
        )
        self.mudar_catalogo(
            self.servico_fixo_metro,
            unidade_medida="HORA",
            preco=Decimal("20.00")
        )

        with self.vencido(orcamento_id):
            resposta = self.aprovar_reprovado(
                orcamento_id,
                usuario=self.usuario_decisao_precificacao
            )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "APROVADO")
        self.assertEqual(
            [
                self.preco_do_item(orcamento_id, servico)
                for servico in (self.servico_fixo, self.servico_fixo_metro)
            ],
            [Decimal("80.00"), Decimal("12.50")]
        )
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("365.00")
        )

    def test_vencido_com_mudanca_volta_para_a_enviar_e_limpa_decisao_e_envio(
        self
    ):
        orcamento_id = self.criar_reprovado("EMAIL")
        antes = self.estado(orcamento_id)
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        # Primeiro instante do dia seguinte ao fim da validade.
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(0, 0)
        )

        with relogio_em(instante):
            resposta = self.aprovar_reprovado(orcamento_id)
            detalhe = self.detalhe(orcamento_id)

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "A_ENVIAR",
            "detail": MENSAGEM_REENVIO,
        })
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "status": "A_ENVIAR",
            "valor_total": Decimal("410.00"),
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "forma_envio": "",
            "email_envio": "",
            "enviado_em": None,
            "enviado_por": None,
            "precos": [
                (
                    self.item_id(orcamento_id, self.servico_fixo),
                    Decimal("95.00"),
                ),
                (
                    self.item_id(orcamento_id, self.servico_fixo_metro),
                    Decimal("12.50"),
                ),
            ],
            "decisao_em": None,
            "decisao_registrada_por": None,
            "motivo_reprovacao": "",
            "descricao_motivo_reprovacao": "",
            "historico": antes["historico"] + 1,
        })
        self.assertIsNone(detalhe["decisao_registrada_por_nome"])
        self.assertIsNone(detalhe["enviado_por_nome"])
        self.assertFalse(detalhe["esta_vencido"])

    def test_precos_mudam_com_total_igual_vai_para_a_enviar(self):
        # +15,00 na tomada e -15,00 no cabo: o total não muda.
        orcamento_id = self.criar_reprovado()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("85.00"))
        self.mudar_catalogo(self.servico_fixo_metro, preco=Decimal("11.00"))

        with self.vencido(orcamento_id):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("365.00")
        )

    def test_item_avaliacao_mantem_valor(self):
        # 2 x 80,00 do item FIXO + 1.000,00 do item AVALIACAO.
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        self.registrar_envio(orcamento_id)
        self.reprovar(orcamento_id)
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("90.00"))
        self.mudar_catalogo(
            self.servico_avaliacao,
            tipo_preco="FIXO",
            preco=Decimal("50.00"),
            unidade_medida="UNIDADE"
        )

        with self.vencido(orcamento_id):
            resposta = self.aprovar_reprovado(
                orcamento_id,
                usuario=self.usuario_decisao_precificacao
            )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")
        self.assertEqual(
            self.preco_do_item(orcamento_id, self.servico_avaliacao),
            Decimal("1000.00")
        )
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("1180.00")
        )

    def test_vencido_com_item_avaliacao_e_fixos_iguais_aprova_e_cria_a_os(
        self
    ):
        # 2 x 80,00 do item FIXO + 1.000,00 do item AVALIACAO, sem mudança
        # no catálogo.
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        self.registrar_envio(orcamento_id)
        self.reprovar(orcamento_id)
        antes = self.estado(orcamento_id)
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.aprovar_reprovado(
                orcamento_id,
                usuario=self.usuario_decisao_precificacao
            )

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "APROVADO",
            "detail": MENSAGEM_APROVADO,
        })

        # Nenhum preço mudou: a proposta é renovada, e o envio continua
        # valendo.
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "status": "APROVADO",
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "decisao_em": instante,
            "decisao_registrada_por": self.usuario_decisao_precificacao.id,
            "motivo_reprovacao": "",
            "descricao_motivo_reprovacao": "",
            "historico": antes["historico"] + 1,
        })
        self.assertEqual(
            OrdemServico.objects.get(orcamento_id=orcamento_id).status,
            "DEFINICAO"
        )

    def test_volta_para_a_enviar_e_pode_ser_reenviado_e_aprovado(self):
        orcamento_id = self.criar_reprovado("EMAIL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            self.assertResposta(self.aprovar_reprovado(orcamento_id), 200)
            self.registrar_envio(orcamento_id, "EMAIL")
            self.aprovar(orcamento_id)

        orcamento = self.recarregar(orcamento_id)
        self.assertEqual(orcamento.status, "APROVADO")
        self.assertEqual(orcamento.valor_total, Decimal("410.00"))
        self.assertEqual(
            [
                registro.acao
                for registro in HistoricoOrcamento.objects.filter(
                    orcamento_id=orcamento_id
                )
            ],
            ["CRIACAO", "ENVIO", "DECISAO", "REATIVACAO", "ENVIO", "DECISAO"]
        )

    def test_falha_dentro_da_transacao_desfaz_tudo(self):
        # O histórico é a última escrita; uma falha nele desfaz os preços,
        # o total, as datas, a decisão, o envio e o status.
        orcamento_id = self.criar_reprovado()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        antes = self.estado(orcamento_id)
        api = self.como(self.usuario_decisao)
        api.raise_request_exception = False

        with (
            self.vencido(orcamento_id),
            mock.patch.object(
                HistoricoOrcamento.objects,
                "create",
                side_effect=RuntimeError("falha simulada")
            ),
            self.assertLogs("django.request", "ERROR"),
        ):
            resposta = api.post(
                url("orcamentos-aprovar-reprovado", orcamento_id),
                {"motivo": "Cliente voltou atrás"},
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNadaMudou(orcamento_id, antes)


class AprovarReprovadoRecusasTests(AprovacaoReprovadoTestCase):
    def test_status_errado_vem_antes_da_permissao(self):
        aprovado = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado)

        casos = {
            "RASCUNHO": self.criar_rascunho(),
            "A_ENVIAR": self.criar_a_enviar(),
            "AGUARDANDO_APROVACAO": self.criar_aguardando_aprovacao(),
            "APROVADO": aprovado,
        }

        for status, orcamento_id in casos.items():
            for usuario in (self.usuario_decisao, self.usuario_sem_permissao):
                with self.subTest(status=status, usuario=usuario.username):
                    antes = self.estado(orcamento_id)

                    resposta = self.aprovar_reprovado(
                        orcamento_id,
                        usuario=usuario
                    )

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_NAO_REPROVADO]
                    })
                    self.assertNadaMudou(orcamento_id, antes)

    def test_cliente_inativo_vem_antes_da_permissao(self):
        orcamento_id = self.criar_reprovado()
        self.desativar_cliente()
        antes = self.estado(orcamento_id)
        validade = antes["data_validade"]

        casos = [
            ("na validade", instante_local(validade, time(23, 59))),
            ("vencido", instante_local(validade + timedelta(days=1))),
        ]

        for descricao, instante in casos:
            for usuario in (self.usuario_decisao, self.usuario_sem_permissao):
                with self.subTest(descricao, usuario=usuario.username):
                    with relogio_em(instante):
                        resposta = self.aprovar_reprovado(
                            orcamento_id,
                            usuario=usuario
                        )

                    self.assertResposta(resposta, 400, {
                        "cliente": [MENSAGEM_CLIENTE_INATIVO]
                    })

        self.assertNadaMudou(orcamento_id, antes)

    def test_sem_decidir_orcamento_e_recusado_com_403(self):
        orcamento_id = self.criar_reprovado()
        antes = self.estado(orcamento_id)
        validade = antes["data_validade"]

        casos = [
            ("na validade", instante_local(validade, time(23, 59))),
            ("vencido", instante_local(validade + timedelta(days=1))),
        ]

        for descricao, instante in casos:
            for usuario in (
                self.usuario_sem_permissao,
                self.usuario_reativacao,
                self.usuario_envio,
                self.usuario_consulta,
            ):
                with self.subTest(descricao, usuario=usuario.username):
                    with relogio_em(instante):
                        resposta = self.aprovar_reprovado(
                            orcamento_id,
                            usuario=usuario
                        )

                    self.assertResposta(resposta, 403, {
                        "detail": MENSAGEM_SEM_PERMISSAO_DECISAO
                    })

        self.assertNadaMudou(orcamento_id, antes)

    def test_motivo_ausente_em_branco_ou_longo(self):
        orcamento_id = self.criar_reprovado()
        antes = self.estado(orcamento_id)

        casos = [
            ("ausente", None, "Este campo é obrigatório."),
            ("em branco", "   ", "Este campo não pode estar em branco."),
            (
                "longo",
                "x" * 501,
                "Certifique-se de que este campo não tenha mais de "
                "500 caracteres.",
            ),
        ]

        for descricao, motivo, mensagem in casos:
            with self.subTest(descricao):
                resposta = self.aprovar_reprovado(orcamento_id, motivo=motivo)

                self.assertResposta(resposta, 400, {"motivo": [mensagem]})

        self.assertNadaMudou(orcamento_id, antes)

        # O motivo é checado antes do status.
        self.assertResposta(
            self.aprovar_reprovado(self.criar_a_enviar(), motivo=None),
            400,
            {"motivo": ["Este campo é obrigatório."]}
        )

    def test_limite_do_total_so_e_checado_com_a_proposta_vencida(self):
        # 10 x 6.500.000,00 + 4 x 9.000.000,00 = 101.000.000,00
        orcamento_id, servico = self.criar_perto_do_limite()
        self.registrar_envio(orcamento_id)
        self.reprovar(orcamento_id)
        self.mudar_catalogo(servico, preco=Decimal("6500000.00"))
        antes = self.estado(orcamento_id)

        with self.vencido(orcamento_id):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_LIMITE]
        })
        self.assertNadaMudou(orcamento_id, antes)

        # Na validade, o catálogo não é consultado.
        with self.na_validade(orcamento_id):
            resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("86000000.00")
        )

    def test_sem_data_de_validade_e_recusado(self):
        # Pela API, um orçamento reprovado sempre tem validade.
        orcamento_id = self.criar_reprovado()
        Orcamento.objects.filter(pk=orcamento_id).update(data_validade=None)
        antes = self.estado(orcamento_id)

        casos = [
            ("aprovação", self.aprovar_reprovado),
            ("prévia", self.previa),
        ]

        for descricao, requisitar in casos:
            with self.subTest(descricao):
                self.assertResposta(requisitar(orcamento_id), 400, {
                    "non_field_errors": [MENSAGEM_SEM_VALIDADE]
                })

        self.assertNadaMudou(orcamento_id, antes)

    def test_segunda_aprovacao_seguida_e_recusada(self):
        orcamento_id = self.criar_reprovado()

        self.assertResposta(self.aprovar_reprovado(orcamento_id), 200)
        resposta = self.aprovar_reprovado(orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_NAO_REPROVADO]
        })
        self.assertEqual(
            HistoricoOrcamento.objects.filter(
                orcamento_id=orcamento_id,
                acao="APROVACAO_APOS_REPROVACAO"
            ).count(),
            1
        )


class PreviaAprovacaoReprovadoTests(AprovacaoReprovadoTestCase):
    def test_na_validade_mostra_aprovacao_sem_mudanca(self):
        # O catálogo mudou, mas não é consultado.
        orcamento_id = self.criar_reprovado()
        validade = self.recarregar(orcamento_id).data_validade
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        self.mudar_catalogo(self.servico_fixo_metro, ativo=False)

        with self.na_validade(orcamento_id):
            resposta = self.previa(orcamento_id)

        def item_mantido(servico, nome, unidade, quantidade, preco, subtotal):
            return {
                "id": self.item_id(orcamento_id, servico),
                "servico": servico.id,
                "nome_servico": nome,
                "unidade_medida": unidade,
                "quantidade": quantidade,
                "preco_unitario_atual": preco,
                "preco_unitario_catalogo": None,
                "preco_unitario_novo": preco,
                "subtotal_atual": subtotal,
                "subtotal_novo": subtotal,
                "preco_alterado": False,
                "aviso": None,
            }

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status_atual": "REPROVADO",
            "status_resultante": "APROVADO",
            "precos_alterados": False,
            "exige_precificacao": False,
            "valor_total_atual": "365.00",
            "valor_total_novo": "365.00",
            "data_validade_atual": validade.isoformat(),
            "data_validade_nova": validade.isoformat(),
            "itens_fixos": [
                item_mantido(
                    self.servico_fixo,
                    "Instalação de tomada",
                    "UNIDADE",
                    "3.00",
                    "80.00",
                    "240.00"
                ),
                item_mantido(
                    self.servico_fixo_metro,
                    "Passagem de cabo",
                    "METRO",
                    "10.00",
                    "12.50",
                    "125.00"
                ),
            ],
            "itens_avaliacao": [],
        })

    def test_vencido_sem_mudanca_mostra_aprovado_com_validade_nova(self):
        orcamento_id = self.criar_reprovado()

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)
            validade_nova = hoje() + timedelta(days=10)

        self.assertResposta(resposta, 200)
        previa = resposta.json()
        self.assertEqual(
            (previa["status_atual"], previa["status_resultante"]),
            ("REPROVADO", "APROVADO")
        )
        self.assertFalse(previa["precos_alterados"])
        self.assertEqual(
            previa["data_validade_nova"],
            validade_nova.isoformat()
        )
        self.assertEqual(
            previa["itens_fixos"][0]["preco_unitario_catalogo"],
            "80.00"
        )

    def test_vencido_com_mudanca_mostra_a_enviar(self):
        orcamento_id = self.criar_reprovado()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 200)
        previa = resposta.json()
        self.assertEqual(previa["status_resultante"], "A_ENVIAR")
        self.assertTrue(previa["precos_alterados"])
        self.assertEqual(
            (previa["valor_total_atual"], previa["valor_total_novo"]),
            ("365.00", "410.00")
        )

        tomada, _ = previa["itens_fixos"]
        self.assertEqual(resumo_preco(tomada), {
            "preco_unitario_atual": "80.00",
            "preco_unitario_catalogo": "95.00",
            "preco_unitario_novo": "95.00",
            "preco_alterado": True,
            "aviso": None,
        })

    def test_previa_nao_grava_nada(self):
        orcamento_id = self.criar_reprovado()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        antes = self.estado(orcamento_id)

        for relogio in (
            self.na_validade(orcamento_id),
            self.vencido(orcamento_id),
        ):
            with relogio:
                self.assertResposta(self.previa(orcamento_id), 200)

        self.assertNadaMudou(orcamento_id, antes)

    def test_cliente_inativo_impede_a_previa(self):
        orcamento_id = self.criar_reprovado()
        self.desativar_cliente()

        casos = [
            ("na validade", self.na_validade(orcamento_id)),
            ("vencido", self.vencido(orcamento_id)),
        ]

        for descricao, relogio in casos:
            with self.subTest(descricao):
                with relogio:
                    resposta = self.previa(orcamento_id)

                self.assertResposta(resposta, 400, {
                    "cliente": [MENSAGEM_CLIENTE_INATIVO]
                })

    def test_limite_do_total_so_impede_a_previa_com_a_proposta_vencida(self):
        orcamento_id, servico = self.criar_perto_do_limite()
        self.registrar_envio(orcamento_id)
        self.reprovar(orcamento_id)
        self.mudar_catalogo(servico, preco=Decimal("6500000.00"))

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_LIMITE]
        })

        with self.na_validade(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status_resultante"], "APROVADO")


class HistoricoAprovacaoReprovadoTests(AprovacaoReprovadoTestCase):
    def test_na_validade_grava_aprovacao_apos_reprovacao_sem_dados(self):
        orcamento_id = self.criar_reprovado()
        quantidade_antes = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).count()
        instante = instante_local(hoje() + timedelta(days=1), time(9, 30))

        with relogio_em(instante):
            resposta = self.aprovar_reprovado(
                orcamento_id,
                motivo="  Cliente voltou atrás  "
            )

        self.assertResposta(resposta, 200)
        registros = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        )
        self.assertEqual(registros.count(), quantidade_antes + 1)

        registro = registros.last()
        self.assertEqual(
            (
                registro.acao,
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
                registro.motivo,
                registro.registrado_em,
                registro.dados,
            ),
            (
                "APROVACAO_APOS_REPROVACAO",
                "REPROVADO",
                "APROVADO",
                self.usuario_decisao,
                "Cliente voltou atrás",
                instante,
                {},
            )
        )

    def test_vencido_sem_mudanca_grava_aprovacao_com_dados_da_renovacao(self):
        orcamento_id = self.criar_reprovado()
        self.mudar_catalogo(
            self.servico_fixo,
            ativo=False,
            preco=Decimal("95.00")
        )
        antes = self.recarregar(orcamento_id)
        instante = instante_local(
            antes.data_validade + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            self.assertResposta(
                self.aprovar_reprovado(
                    orcamento_id,
                    usuario=self.usuario_decisao_precificacao
                ),
                200
            )

        registro = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).last()
        self.assertEqual(
            (registro.acao, registro.status_anterior, registro.status_novo),
            ("APROVACAO_APOS_REPROVACAO", "REPROVADO", "APROVADO")
        )
        self.assertEqual(registro.dados, {
            "concluido_em_anterior": (
                timezone.localtime(antes.concluido_em).isoformat()
            ),
            "concluido_em_novo": timezone.localtime(instante).isoformat(),
            "data_validade_anterior": antes.data_validade.isoformat(),
            "data_validade_nova": (
                antes.data_validade + timedelta(days=11)
            ).isoformat(),
            "valor_total_anterior": "365.00",
            "valor_total_novo": "365.00",
            "itens_atualizados": [],
            "itens_mantidos": [
                {
                    "id": self.item_id(orcamento_id, self.servico_fixo),
                    "servico": self.servico_fixo.id,
                    "nome_servico": "Instalação de tomada",
                    "preco_unitario": "80.00",
                    "aviso": "SERVICO_INATIVO",
                },
            ],
        })

    def test_vencido_com_mudanca_grava_reativacao_e_mantem_decisao_e_envio(
        self
    ):
        orcamento_id = self.criar_reprovado("EMAIL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            self.assertResposta(self.aprovar_reprovado(orcamento_id), 200)

        resposta = self.como(self.usuario_consulta).get(
            url("orcamentos-historico", orcamento_id)
        )

        self.assertResposta(resposta, 200)
        historico = resposta.json()
        self.assertEqual(
            [
                (
                    registro["acao"],
                    registro["status_anterior"],
                    registro["status_novo"],
                )
                for registro in historico
            ],
            [
                ("CRIACAO", "", "A_ENVIAR"),
                ("ENVIO", "A_ENVIAR", "AGUARDANDO_APROVACAO"),
                ("DECISAO", "AGUARDANDO_APROVACAO", "REPROVADO"),
                ("REATIVACAO", "REPROVADO", "A_ENVIAR"),
            ]
        )

        # A decisão e o envio limpos no orçamento continuam no histórico.
        _, envio, decisao, reativacao = historico
        self.assertEqual(envio["dados"], {
            "forma_envio": "EMAIL",
            "email_envio": "joao@exemplo.com",
        })
        self.assertEqual(decisao["dados"], {
            "motivo_reprovacao": "OUTRO",
            "descricao_motivo_reprovacao": "Cliente achou caro",
        })
        self.assertEqual(
            (reativacao["usuario_nome"], reativacao["motivo"]),
            ("Decisão", "Cliente voltou atrás")
        )
        self.assertEqual(reativacao["dados"]["itens_atualizados"], [
            {
                "id": self.item_id(orcamento_id, self.servico_fixo),
                "servico": self.servico_fixo.id,
                "nome_servico": "Instalação de tomada",
                "preco_unitario_anterior": "80.00",
                "preco_unitario_novo": "95.00",
            },
        ])

    def test_recusas_nao_gravam(self):
        orcamento_id = self.criar_reprovado()
        a_enviar = self.criar_a_enviar()

        casos = [
            ("status errado", a_enviar, self.usuario_decisao, "Retomar", 400),
            (
                "sem permissão",
                orcamento_id,
                self.usuario_sem_permissao,
                "Retomar",
                403,
            ),
            ("sem motivo", orcamento_id, self.usuario_decisao, None, 400),
        ]

        quantidade_antes = HistoricoOrcamento.objects.count()

        for descricao, alvo, usuario, motivo, status_http in casos:
            with self.subTest(descricao):
                resposta = self.aprovar_reprovado(
                    alvo,
                    motivo=motivo,
                    usuario=usuario
                )

                self.assertResposta(resposta, status_http)

        self.desativar_cliente()
        self.assertResposta(self.aprovar_reprovado(orcamento_id), 400)

        self.assertEqual(
            HistoricoOrcamento.objects.count(),
            quantidade_antes
        )


class AprovacaoReprovadoNoMapaTests(AprovacaoReprovadoTestCase):
    def test_transicoes_a_partir_de_reprovado(self):
        transicoes = {
            (destino.value, acao.value): permissao
            for (origem, destino, acao), permissao
            in TRANSICOES_PERMITIDAS.items()
            if origem is StatusOrcamentoEnum.REPROVADO
        }

        self.assertEqual(transicoes, {
            ("APROVADO", "APROVACAO_APOS_REPROVACAO"): (
                "orcamentos.decidir_orcamento"
            ),
            ("A_ENVIAR", "REATIVACAO"): "orcamentos.decidir_orcamento",
        })

    def test_rota_exige_autenticacao(self):
        orcamento_id = self.criar_reprovado()

        resposta = self.como(None).post(
            url("orcamentos-aprovar-reprovado", orcamento_id),
            {"motivo": "Cliente voltou atrás"},
            format="json"
        )

        self.assertResposta(resposta, 401, {
            "detail": (
                "As credenciais de autenticação "
                "não foram fornecidas."
            )
        })

    def test_orcamento_inexistente_devolve_404(self):
        resposta = self.aprovar_reprovado(999999)

        self.assertResposta(resposta, 404, {
            "detail": "No Orcamento matches the given query."
        })

from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from servicos.models import Servico

from ..enums import AcaoHistoricoOrcamentoEnum, StatusOrcamentoEnum
from ..fluxo import (
    TRANSICOES_PERMITIDAS,
    TransicaoNaoPermitida,
    registrar_transicao,
)
from ..models import HistoricoOrcamento, ItemOrcamento
from .base import (
    MENSAGEM_CLIENTE_INATIVO,
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    criar_usuario,
    hoje,
    instante_local,
    relogio_em,
    url,
)


CAMPOS_ITEM_FIXO_PREVIA = {
    "id",
    "servico",
    "nome_servico",
    "unidade_medida",
    "quantidade",
    "preco_unitario_atual",
    "preco_unitario_catalogo",
    "preco_unitario_novo",
    "subtotal_atual",
    "subtotal_novo",
    "preco_alterado",
    "aviso",
}

MENSAGEM_STATUS = (
    "Somente orçamentos com status A enviar ou "
    "Aguardando aprovação podem ser reativados."
)

MENSAGEM_NAO_VENCIDO = "Somente orçamentos vencidos podem ser reativados."

MENSAGEM_LIMITE = (
    "Com os preços atuais do catálogo, o valor total do orçamento "
    "ultrapassaria o limite permitido de R$ 99.999.999,99."
)

MENSAGEM_SEM_PERMISSAO_REATIVACAO = (
    "O usuário não possui permissão para reativar orçamentos."
)


def resumo_preco(item):
    return {
        chave: item[chave]
        for chave in (
            "preco_unitario_atual",
            "preco_unitario_catalogo",
            "preco_unitario_novo",
            "preco_alterado",
            "aviso",
        )
    }


class ReativacaoTestCase(OrcamentoAPITestCase):
    """Atalhos para vencer, pré-visualizar e reativar orçamentos."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.usuario_reativacao = criar_usuario(
            "reativacao@prestserv.test",
            "Reativação",
            ["reativar_orcamento"]
        )

        # Quem também pode precificar confirma a renovação que mantém
        # preços que não vêm do catálogo (itens por avaliação ou itens com
        # aviso).
        cls.usuario_reativacao_precificacao = criar_usuario(
            "reativacao.precificacao@prestserv.test",
            "Reativação e precificação",
            ["reativar_orcamento", "precificar_orcamento"]
        )

    def vencido(self, orcamento_id, hora=time(12, 0)):
        """Congela o relógio no dia seguinte ao fim da validade."""
        validade = self.recarregar(orcamento_id).data_validade

        return relogio_em(
            instante_local(validade + timedelta(days=1), hora)
        )

    def previa(self, orcamento_id, usuario=None):
        return self.como(usuario or self.usuario_consulta).get(
            url("orcamentos-previa-reativacao", orcamento_id)
        )

    def reativar(
        self,
        orcamento_id,
        motivo="Cliente pediu para retomar a proposta",
        usuario=None
    ):
        return self.como(usuario or self.usuario_reativacao).post(
            url("orcamentos-reativar", orcamento_id),
            {} if motivo is None else {"motivo": motivo},
            format="json"
        )

    def mudar_catalogo(self, servico, **campos):
        Servico.objects.filter(pk=servico.pk).update(**campos)

    def preco_do_item(self, orcamento_id, servico):
        return ItemOrcamento.objects.get(
            orcamento_id=orcamento_id,
            servico=servico
        ).preco_unitario

    def estado(self, orcamento_id):
        orcamento = self.recarregar(orcamento_id)

        return {
            "status": orcamento.status,
            "valor_total": orcamento.valor_total,
            "concluido_em": orcamento.concluido_em,
            "data_validade": orcamento.data_validade,
            "forma_envio": orcamento.forma_envio,
            "email_envio": orcamento.email_envio,
            "enviado_em": orcamento.enviado_em,
            "enviado_por": orcamento.enviado_por_id,
            "precos": list(
                ItemOrcamento.objects
                .filter(orcamento_id=orcamento_id)
                .values_list("id", "preco_unitario")
            ),
            "historico": HistoricoOrcamento.objects.filter(
                orcamento_id=orcamento_id
            ).count(),
        }

    def assertNaoReativou(self, orcamento_id, antes):
        self.assertEqual(self.estado(orcamento_id), antes)

    def criar_com_dois_fixos(self, forma_envio=None):
        # 3 x 80,00 + 10 x 12,50 = 365,00. Com a forma de envio, o
        # orçamento já sai enviado (AGUARDANDO_APROVACAO).
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_fixo.id, "quantidade": "3"},
            {"servico": self.servico_fixo_metro.id, "quantidade": "10"},
        ])

        if forma_envio is not None:
            self.registrar_envio(orcamento_id, forma_envio)

        return orcamento_id

    def criar_com_avaliacao_a_enviar(self):
        # 2 x 80,00 do item FIXO + 1.000,00 do item AVALIACAO.
        orcamento_id = self.criar_em_precificacao()
        self.concluir_precificacao(orcamento_id)
        return orcamento_id

    def criar_so_com_avaliacao_a_enviar(self):
        # Dois itens AVALIACAO de 1.000,00 e nenhum item FIXO.
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_avaliacao.id},
            {"servico": self.servico_avaliacao_2.id},
        ])
        self.concluir_definicao(orcamento_id)
        self.concluir_avaliacao(orcamento_id)
        self.concluir_precificacao(orcamento_id)
        return orcamento_id

    def criar_perto_do_limite(self):
        # 10 x 5.000.000,00 + 4 x 9.000.000,00 = 86.000.000,00
        servico_grande = Servico.objects.create(
            nome="Montagem de subestação",
            tipo_preco="FIXO",
            preco=Decimal("5000000.00"),
            unidade_medida="UNIDADE",
        )
        servico_maior = Servico.objects.create(
            nome="Construção de linha de transmissão",
            tipo_preco="FIXO",
            preco=Decimal("9000000.00"),
            unidade_medida="UNIDADE",
        )

        orcamento_id = self.criar_orcamento([
            {"servico": servico_grande.id, "quantidade": "10"},
            {"servico": servico_maior.id, "quantidade": "4"},
        ])

        return orcamento_id, servico_grande


class PreviaReativacaoTests(ReativacaoTestCase):
    def test_sem_mudanca_de_preco_mantem_o_status(self):
        casos = [
            ("A_ENVIAR", self.criar_a_enviar),
            ("AGUARDANDO_APROVACAO", self.criar_aguardando_aprovacao),
        ]

        for status, criar in casos:
            with self.subTest(status):
                orcamento_id = criar()
                validade = self.recarregar(orcamento_id).data_validade

                with self.vencido(orcamento_id):
                    resposta = self.previa(orcamento_id)
                    validade_nova = hoje() + timedelta(days=10)

                self.assertResposta(resposta, 200, {
                    "id": orcamento_id,
                    "status_atual": status,
                    "status_resultante": status,
                    "precos_alterados": False,
                    "exige_precificacao": False,
                    "valor_total_atual": "240.00",
                    "valor_total_novo": "240.00",
                    "data_validade_atual": validade.isoformat(),
                    "data_validade_nova": validade_nova.isoformat(),
                    "itens_fixos": [
                        {
                            "id": self.item_id(
                                orcamento_id,
                                self.servico_fixo
                            ),
                            "servico": self.servico_fixo.id,
                            "nome_servico": "Instalação de tomada",
                            "unidade_medida": "UNIDADE",
                            "quantidade": "3.00",
                            "preco_unitario_atual": "80.00",
                            "preco_unitario_catalogo": "80.00",
                            "preco_unitario_novo": "80.00",
                            "subtotal_atual": "240.00",
                            "subtotal_novo": "240.00",
                            "preco_alterado": False,
                            "aviso": None,
                        },
                    ],
                    "itens_avaliacao": [],
                })

    def test_mudanca_de_preco_mostra_valor_antigo_e_novo(self):
        orcamento_id = self.criar_com_dois_fixos("MANUAL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 200)
        previa = resposta.json()
        self.assertEqual(previa["status_atual"], "AGUARDANDO_APROVACAO")
        self.assertEqual(previa["status_resultante"], "A_ENVIAR")
        self.assertTrue(previa["precos_alterados"])
        self.assertEqual(previa["valor_total_atual"], "365.00")
        self.assertEqual(previa["valor_total_novo"], "410.00")

        tomada, cabo = previa["itens_fixos"]
        self.assertEqual(set(tomada), CAMPOS_ITEM_FIXO_PREVIA)
        self.assertEqual(resumo_preco(tomada), {
            "preco_unitario_atual": "80.00",
            "preco_unitario_catalogo": "95.00",
            "preco_unitario_novo": "95.00",
            "preco_alterado": True,
            "aviso": None,
        })
        self.assertEqual(tomada["subtotal_atual"], "240.00")
        self.assertEqual(tomada["subtotal_novo"], "285.00")
        self.assertEqual(resumo_preco(cabo), {
            "preco_unitario_atual": "12.50",
            "preco_unitario_catalogo": "12.50",
            "preco_unitario_novo": "12.50",
            "preco_alterado": False,
            "aviso": None,
        })

    def test_precos_mudam_com_total_igual_vai_para_a_enviar(self):
        # +15,00 na tomada e -15,00 no cabo: o total não muda, mas a
        # proposta que está com o cliente tem outros preços.
        orcamento_id = self.criar_com_dois_fixos("MANUAL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("85.00"))
        self.mudar_catalogo(self.servico_fixo_metro, preco=Decimal("11.00"))

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 200)
        previa = resposta.json()
        self.assertEqual(previa["valor_total_atual"], "365.00")
        self.assertEqual(previa["valor_total_novo"], "365.00")
        self.assertTrue(previa["precos_alterados"])
        self.assertEqual(previa["status_resultante"], "A_ENVIAR")

    def test_servico_inativo_mantem_preco_com_aviso(self):
        orcamento_id = self.criar_com_dois_fixos()
        self.mudar_catalogo(
            self.servico_fixo,
            ativo=False,
            preco=Decimal("95.00")
        )

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 200)
        previa = resposta.json()
        tomada, _ = previa["itens_fixos"]
        self.assertEqual(resumo_preco(tomada), {
            "preco_unitario_atual": "80.00",
            "preco_unitario_catalogo": "95.00",
            "preco_unitario_novo": "80.00",
            "preco_alterado": False,
            "aviso": "SERVICO_INATIVO",
        })
        self.assertFalse(previa["precos_alterados"])
        self.assertEqual(previa["valor_total_novo"], "365.00")
        self.assertEqual(previa["status_resultante"], "A_ENVIAR")

    def test_servico_incompativel_mantem_preco_com_aviso(self):
        virou_avaliacao = self.criar_a_enviar()
        mudou_de_unidade = self.criar_orcamento([
            {"servico": self.servico_fixo_metro.id, "quantidade": "4"},
        ])
        self.mudar_catalogo(
            self.servico_fixo,
            tipo_preco="AVALIACAO",
            preco=None,
            unidade_medida=None
        )
        self.mudar_catalogo(
            self.servico_fixo_metro,
            unidade_medida="HORA",
            preco=Decimal("20.00")
        )

        casos = [
            ("virou AVALIACAO", virou_avaliacao, "80.00", None),
            ("mudou de unidade", mudou_de_unidade, "12.50", "20.00"),
        ]

        # Os dois orçamentos foram criados no mesmo dia.
        with self.vencido(virou_avaliacao):
            for descricao, orcamento_id, preco, preco_catalogo in casos:
                with self.subTest(descricao):
                    resposta = self.previa(orcamento_id)

                    self.assertResposta(resposta, 200)
                    previa = resposta.json()
                    item, = previa["itens_fixos"]
                    self.assertEqual(resumo_preco(item), {
                        "preco_unitario_atual": preco,
                        "preco_unitario_catalogo": preco_catalogo,
                        "preco_unitario_novo": preco,
                        "preco_alterado": False,
                        "aviso": "SERVICO_INCOMPATIVEL",
                    })
                    self.assertFalse(previa["precos_alterados"])

    def test_item_avaliacao_mantem_valor(self):
        # Vale o tipo do item, mesmo que o serviço tenha virado FIXO.
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        self.mudar_catalogo(
            self.servico_avaliacao,
            tipo_preco="FIXO",
            preco=Decimal("50.00"),
            unidade_medida="UNIDADE"
        )

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 200)
        previa = resposta.json()
        self.assertEqual(previa["itens_avaliacao"], [
            {
                "id": self.item_id(orcamento_id, self.servico_avaliacao),
                "servico": self.servico_avaliacao.id,
                "nome_servico": "Revisão do quadro",
                "descricao_comercial": "Execução: Revisão do quadro",
                "unidade_medida": "SERVICO_COMPLETO",
                "quantidade": "1.00",
                "preco_unitario": "1000.00",
                "subtotal": "1000.00",
            },
        ])
        self.assertEqual(len(previa["itens_fixos"]), 1)
        self.assertEqual(previa["valor_total_novo"], "1160.00")
        self.assertFalse(previa["precos_alterados"])

    def test_previa_nao_grava_nada(self):
        orcamento_id = self.criar_com_dois_fixos("EMAIL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        antes = self.estado(orcamento_id)

        with self.vencido(orcamento_id):
            self.assertResposta(self.previa(orcamento_id), 200)

        self.assertNaoReativou(orcamento_id, antes)

    def test_status_ou_validade_impedem_a_previa(self):
        a_enviar = self.criar_a_enviar()
        aprovado = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado)
        validade = self.recarregar(a_enviar).data_validade
        depois = instante_local(validade + timedelta(days=1))

        casos = [
            (
                "dentro da validade",
                a_enviar,
                instante_local(hoje()),
                MENSAGEM_NAO_VENCIDO,
            ),
            (
                "último dia da validade",
                a_enviar,
                instante_local(validade, time(23, 59)),
                MENSAGEM_NAO_VENCIDO,
            ),
            ("RASCUNHO", self.criar_rascunho(), depois, MENSAGEM_STATUS),
            (
                "DEFINICAO_TECNICA",
                self.criar_em_definicao_tecnica(),
                depois,
                MENSAGEM_STATUS,
            ),
            ("APROVADO", aprovado, depois, MENSAGEM_STATUS),
        ]

        for descricao, orcamento_id, instante, mensagem in casos:
            with self.subTest(descricao):
                with relogio_em(instante):
                    resposta = self.previa(orcamento_id)

                self.assertResposta(resposta, 400, {
                    "non_field_errors": [mensagem]
                })

    def test_cliente_inativo_impede_a_previa(self):
        orcamento_id = self.criar_a_enviar()
        self.desativar_cliente()

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })

    def test_total_acima_do_limite_impede_a_previa(self):
        orcamento_id, servico = self.criar_perto_do_limite()
        self.mudar_catalogo(servico, preco=Decimal("6500000.00"))

        with self.vencido(orcamento_id):
            resposta = self.previa(orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_LIMITE]
        })

    def test_previa_exige_view_orcamento(self):
        orcamento_id = self.criar_a_enviar()

        with self.vencido(orcamento_id):
            for usuario in (
                self.usuario_sem_permissao,
                self.usuario_reativacao,
                self.usuario_decisao,
            ):
                with self.subTest(usuario.username):
                    self.assertResposta(
                        self.previa(orcamento_id, usuario),
                        403,
                        {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
                    )

            self.assertResposta(self.previa(orcamento_id), 200)


class ReativarOrcamentoTests(ReativacaoTestCase):
    def test_a_enviar_sem_mudanca_renova_validade_e_data_da_proposta(self):
        orcamento_id = self.criar_a_enviar()
        validade = self.recarregar(orcamento_id).data_validade
        instante = instante_local(validade + timedelta(days=1), time(9, 30))

        with relogio_em(instante):
            resposta = self.reativar(orcamento_id)
            detalhe = self.detalhe(orcamento_id)

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "A_ENVIAR",
            "detail": "Orçamento reativado com sucesso.",
        })
        orcamento = self.recarregar(orcamento_id)
        self.assertEqual(orcamento.status, "A_ENVIAR")
        self.assertEqual(orcamento.valor_total, Decimal("240.00"))
        self.assertEqual(orcamento.concluido_em, instante)
        self.assertEqual(
            orcamento.data_validade,
            validade + timedelta(days=11)
        )
        self.assertEqual(
            self.preco_do_item(orcamento_id, self.servico_fixo),
            Decimal("80.00")
        )
        self.assertFalse(detalhe["esta_vencido"])
        self.assertEqual(
            detalhe["data_validade"],
            orcamento.data_validade.isoformat()
        )

    def test_aguardando_sem_mudanca_continua_aguardando_e_pode_ser_decidido(
        self
    ):
        orcamento_id = self.criar_aguardando_aprovacao()
        antes = self.recarregar(orcamento_id)

        with self.vencido(orcamento_id):
            resposta = self.reativar(orcamento_id)

            self.assertResposta(resposta, 200)
            self.assertEqual(
                resposta.json()["status"],
                "AGUARDANDO_APROVACAO"
            )

            # O envio da proposta continua valendo.
            orcamento = self.recarregar(orcamento_id)
            self.assertEqual(orcamento.forma_envio, "MANUAL")
            self.assertEqual(orcamento.enviado_em, antes.enviado_em)
            self.assertEqual(orcamento.enviado_por, self.usuario_envio)

            self.aprovar(orcamento_id)

        self.assertEqual(self.recarregar(orcamento_id).status, "APROVADO")

    def test_aguardando_com_mudanca_volta_para_a_enviar_limpa_envio_e_reenvia(
        self
    ):
        orcamento_id = self.criar_com_dois_fixos("EMAIL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            resposta = self.reativar(orcamento_id)

            self.assertResposta(resposta, 200)
            self.assertEqual(resposta.json()["status"], "A_ENVIAR")

            orcamento = self.recarregar(orcamento_id)
            self.assertEqual(orcamento.valor_total, Decimal("410.00"))
            self.assertEqual(
                self.preco_do_item(orcamento_id, self.servico_fixo),
                Decimal("95.00")
            )
            self.assertEqual(
                self.preco_do_item(orcamento_id, self.servico_fixo_metro),
                Decimal("12.50")
            )
            self.assertEqual(
                (
                    orcamento.forma_envio,
                    orcamento.email_envio,
                    orcamento.enviado_em,
                    orcamento.enviado_por,
                ),
                ("", "", None, None)
            )

            self.registrar_envio(orcamento_id, "EMAIL")

        self.assertEqual(
            self.recarregar(orcamento_id).status,
            "AGUARDANDO_APROVACAO"
        )

    def test_a_enviar_com_mudanca_atualiza_itens_total_e_pdf(self):
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_fixo_metro.id, "quantidade": "2.5"},
        ])
        self.mudar_catalogo(self.servico_fixo_metro, preco=Decimal("12.33"))

        with self.vencido(orcamento_id):
            resposta = self.reativar(orcamento_id)
            pdf = self.como(self.usuario_consulta).get(
                url("orcamentos-pdf", orcamento_id)
            )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")

        # 2,5 x 12,33 = 30,825, arredondado para 30,83: o total continua
        # igual à soma dos itens, que o PDF confere.
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("30.83")
        )
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_servico_inativo_ou_incompativel_mantem_preco_e_os_demais_atualizam(
        self
    ):
        luminaria = Servico.objects.create(
            nome="Instalação de luminária",
            tipo_preco="FIXO",
            preco=Decimal("45.00"),
            unidade_medida="UNIDADE",
        )
        # 3 x 80,00 + 10 x 12,50 + 2 x 45,00 = 455,00
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_fixo.id, "quantidade": "3"},
            {"servico": self.servico_fixo_metro.id, "quantidade": "10"},
            {"servico": luminaria.id, "quantidade": "2"},
        ])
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
        self.mudar_catalogo(luminaria, preco=Decimal("50.00"))

        with self.vencido(orcamento_id):
            resposta = self.reativar(
                orcamento_id,
                usuario=self.usuario_reativacao_precificacao
            )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            [
                self.preco_do_item(orcamento_id, servico)
                for servico in (
                    self.servico_fixo,
                    self.servico_fixo_metro,
                    luminaria,
                )
            ],
            [Decimal("80.00"), Decimal("12.50"), Decimal("50.00")]
        )
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("465.00")
        )

    def test_aguardando_com_todos_os_fixos_com_aviso_continua_aguardando(self):
        # 3 x 80,00 + 10 x 12,50 = 365,00, enviado. Os dois itens mantêm o
        # preço, com aviso: nenhum preço muda.
        orcamento_id = self.criar_com_dois_fixos("MANUAL")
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
        antes = self.estado(orcamento_id)
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.reativar(
                orcamento_id,
                usuario=self.usuario_reativacao_precificacao
            )

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "AGUARDANDO_APROVACAO",
            "detail": "Orçamento reativado com sucesso.",
        })

        # O envio da proposta continua valendo.
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "historico": antes["historico"] + 1,
        })

        registro = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).last()
        self.assertEqual(registro.dados["itens_atualizados"], [])
        self.assertEqual(
            [item["aviso"] for item in registro.dados["itens_mantidos"]],
            ["SERVICO_INATIVO", "SERVICO_INCOMPATIVEL"]
        )

    def test_item_avaliacao_mantem_valor(self):
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("90.00"))
        self.mudar_catalogo(
            self.servico_avaliacao,
            tipo_preco="FIXO",
            preco=Decimal("50.00"),
            unidade_medida="UNIDADE"
        )

        with self.vencido(orcamento_id):
            resposta = self.reativar(
                orcamento_id,
                usuario=self.usuario_reativacao_precificacao
            )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.preco_do_item(orcamento_id, self.servico_avaliacao),
            Decimal("1000.00")
        )
        self.assertEqual(
            self.preco_do_item(orcamento_id, self.servico_fixo),
            Decimal("90.00")
        )
        self.assertEqual(
            self.recarregar(orcamento_id).valor_total,
            Decimal("1180.00")
        )

    def test_a_enviar_com_item_avaliacao_continua_a_enviar(self):
        # 2 x 80,00 do item FIXO + 1.000,00 do item AVALIACAO, sem mudança
        # no catálogo: os preços e o total continuam os mesmos.
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        antes = self.estado(orcamento_id)
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.reativar(
                orcamento_id,
                usuario=self.usuario_reativacao_precificacao
            )

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "A_ENVIAR",
            "detail": "Orçamento reativado com sucesso.",
        })
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "historico": antes["historico"] + 1,
        })

    def test_aguardando_com_item_avaliacao_e_fixos_iguais_continua_aguardando(
        self
    ):
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        self.registrar_envio(orcamento_id)
        antes = self.estado(orcamento_id)
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.reativar(
                orcamento_id,
                usuario=self.usuario_reativacao_precificacao
            )

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "AGUARDANDO_APROVACAO",
            "detail": "Orçamento reativado com sucesso.",
        })

        # Nenhum preço mudou: o envio da proposta continua valendo.
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "historico": antes["historico"] + 1,
        })

    def test_aguardando_com_item_avaliacao_e_fixo_alterado_volta_para_a_enviar(
        self
    ):
        orcamento_id = self.criar_com_avaliacao_a_enviar()
        self.registrar_envio(orcamento_id)
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("90.00"))
        antes = self.estado(orcamento_id)
        instante = instante_local(
            antes["data_validade"] + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.reativar(
                orcamento_id,
                usuario=self.usuario_reativacao_precificacao
            )

        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "A_ENVIAR",
            "detail": "Orçamento reativado com sucesso.",
        })

        # 2 x 90,00 do item FIXO + 1.000,00 do item AVALIACAO, que mantém o
        # valor. A proposta precisa ser reenviada, e o envio é limpo.
        self.assertEqual(self.estado(orcamento_id), {
            **antes,
            "status": "A_ENVIAR",
            "valor_total": Decimal("1180.00"),
            "concluido_em": instante,
            "data_validade": antes["data_validade"] + timedelta(days=11),
            "forma_envio": "",
            "email_envio": "",
            "enviado_em": None,
            "enviado_por": None,
            "precos": [
                (
                    self.item_id(orcamento_id, self.servico_fixo),
                    Decimal("90.00"),
                ),
                (
                    self.item_id(orcamento_id, self.servico_avaliacao),
                    Decimal("1000.00"),
                ),
            ],
            "historico": antes["historico"] + 1,
        })

    def test_so_com_itens_avaliacao_mantem_o_status(self):
        # Sem item FIXO, nenhum preço muda, e o status continua.
        a_enviar = self.criar_so_com_avaliacao_a_enviar()
        aguardando = self.criar_so_com_avaliacao_a_enviar()
        self.registrar_envio(aguardando)

        # Os dois orçamentos foram criados no mesmo dia.
        validade = self.recarregar(a_enviar).data_validade
        instante = instante_local(validade + timedelta(days=1), time(9, 30))

        casos = [
            ("A_ENVIAR", a_enviar),
            ("AGUARDANDO_APROVACAO", aguardando),
        ]

        for status, orcamento_id in casos:
            with self.subTest(status):
                antes = self.estado(orcamento_id)
                self.assertEqual(antes["valor_total"], Decimal("2000.00"))

                with relogio_em(instante):
                    resposta_previa = self.previa(orcamento_id)
                    resposta = self.reativar(
                        orcamento_id,
                        usuario=self.usuario_reativacao_precificacao
                    )

                self.assertResposta(resposta_previa, 200)
                previa = resposta_previa.json()
                self.assertEqual(previa["status_resultante"], status)
                self.assertFalse(previa["precos_alterados"])
                self.assertEqual(previa["itens_fixos"], [])
                self.assertEqual(len(previa["itens_avaliacao"]), 2)

                self.assertResposta(resposta, 200)
                self.assertEqual(resposta.json()["status"], status)
                self.assertEqual(self.estado(orcamento_id), {
                    **antes,
                    "concluido_em": instante,
                    "data_validade": validade + timedelta(days=11),
                    "historico": antes["historico"] + 1,
                })

    def test_precos_mudam_com_total_igual_vai_para_a_enviar(self):
        orcamento_id = self.criar_com_dois_fixos("MANUAL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("85.00"))
        self.mudar_catalogo(self.servico_fixo_metro, preco=Decimal("11.00"))

        with self.vencido(orcamento_id):
            resposta = self.reativar(orcamento_id)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")
        orcamento = self.recarregar(orcamento_id)
        self.assertEqual(orcamento.valor_total, Decimal("365.00"))
        self.assertEqual(
            self.preco_do_item(orcamento_id, self.servico_fixo),
            Decimal("85.00")
        )
        self.assertEqual(orcamento.forma_envio, "")

    def test_aplica_o_preco_do_catalogo_no_momento_da_confirmacao(self):
        orcamento_id = self.criar_a_enviar()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))

        with self.vencido(orcamento_id):
            previa = self.previa(orcamento_id).json()
            self.mudar_catalogo(self.servico_fixo, preco=Decimal("99.00"))
            resposta = self.reativar(orcamento_id)

        self.assertEqual(
            previa["itens_fixos"][0]["preco_unitario_novo"],
            "95.00"
        )
        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.preco_do_item(orcamento_id, self.servico_fixo),
            Decimal("99.00")
        )
        registro = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).last()
        self.assertEqual(
            registro.dados["itens_atualizados"][0]["preco_unitario_novo"],
            "99.00"
        )

    def test_status_errado_vem_antes_da_permissao(self):
        aprovado = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado)
        reprovado = self.criar_aguardando_aprovacao()
        self.reprovar(reprovado)
        validade = self.recarregar(aprovado).data_validade

        casos = {
            "RASCUNHO": self.criar_rascunho(),
            "PRECIFICACAO": self.criar_em_precificacao(),
            "APROVADO": aprovado,
            "REPROVADO": reprovado,
        }

        with relogio_em(instante_local(validade + timedelta(days=1))):
            for status, orcamento_id in casos.items():
                for usuario in (
                    self.usuario_reativacao,
                    self.usuario_sem_permissao,
                ):
                    with self.subTest(status=status, usuario=usuario.username):
                        antes = self.estado(orcamento_id)

                        resposta = self.reativar(
                            orcamento_id,
                            usuario=usuario
                        )

                        self.assertResposta(resposta, 400, {
                            "non_field_errors": [MENSAGEM_STATUS]
                        })
                        self.assertNaoReativou(orcamento_id, antes)

    def test_nao_vencido_vem_antes_da_permissao(self):
        orcamento_id = self.criar_aguardando_aprovacao()
        validade = self.recarregar(orcamento_id).data_validade
        antes = self.estado(orcamento_id)

        casos = [
            ("dentro da validade", instante_local(hoje())),
            ("último dia da validade", instante_local(validade, time(23, 59))),
        ]

        for descricao, instante in casos:
            for usuario in (
                self.usuario_reativacao,
                self.usuario_sem_permissao,
            ):
                with self.subTest(descricao, usuario=usuario.username):
                    with relogio_em(instante):
                        resposta = self.reativar(orcamento_id, usuario=usuario)

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_NAO_VENCIDO]
                    })
                    self.assertNaoReativou(orcamento_id, antes)

    def test_cliente_inativo_e_recusado(self):
        orcamento_id = self.criar_a_enviar()
        self.desativar_cliente()
        antes = self.estado(orcamento_id)

        with self.vencido(orcamento_id):
            for usuario in (
                self.usuario_reativacao,
                self.usuario_sem_permissao,
            ):
                with self.subTest(usuario.username):
                    resposta = self.reativar(orcamento_id, usuario=usuario)

                    self.assertResposta(resposta, 400, {
                        "cliente": [MENSAGEM_CLIENTE_INATIVO]
                    })

        self.assertNaoReativou(orcamento_id, antes)

    def test_sem_permissao_e_recusado_com_403(self):
        orcamento_id = self.criar_aguardando_aprovacao()
        antes = self.estado(orcamento_id)

        with self.vencido(orcamento_id):
            for usuario in (
                self.usuario_sem_permissao,
                self.usuario_decisao,
                self.usuario_envio,
                self.usuario_consulta,
            ):
                with self.subTest(usuario.username):
                    resposta = self.reativar(orcamento_id, usuario=usuario)

                    self.assertResposta(resposta, 403, {
                        "detail": MENSAGEM_SEM_PERMISSAO_REATIVACAO
                    })

        self.assertNaoReativou(orcamento_id, antes)

    def test_motivo_ausente_em_branco_ou_longo(self):
        orcamento_id = self.criar_a_enviar()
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

        with self.vencido(orcamento_id):
            for descricao, motivo, mensagem in casos:
                with self.subTest(descricao):
                    resposta = self.reativar(orcamento_id, motivo=motivo)

                    self.assertResposta(resposta, 400, {
                        "motivo": [mensagem]
                    })

        self.assertNaoReativou(orcamento_id, antes)

    def test_total_acima_do_limite_e_recusado_sem_gravar(self):
        # 10 x 6.500.000,00 + 4 x 9.000.000,00 = 101.000.000,00
        orcamento_id, servico = self.criar_perto_do_limite()
        self.mudar_catalogo(servico, preco=Decimal("6500000.00"))
        antes = self.estado(orcamento_id)

        with self.vencido(orcamento_id):
            resposta = self.reativar(orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_LIMITE]
        })
        self.assertNaoReativou(orcamento_id, antes)

    def test_segunda_reativacao_seguida_e_recusada(self):
        orcamento_id = self.criar_a_enviar()

        with self.vencido(orcamento_id):
            self.assertResposta(self.reativar(orcamento_id), 200)
            resposta = self.reativar(orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_NAO_VENCIDO]
        })
        self.assertEqual(
            HistoricoOrcamento.objects.filter(
                orcamento_id=orcamento_id,
                acao="REATIVACAO"
            ).count(),
            1
        )

    def test_falha_dentro_da_transacao_desfaz_tudo(self):
        # O histórico é a última escrita; uma falha nele desfaz os preços,
        # o total, a validade e o status.
        orcamento_id = self.criar_com_dois_fixos("MANUAL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        antes = self.estado(orcamento_id)
        api = self.como(self.usuario_reativacao)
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
                url("orcamentos-reativar", orcamento_id),
                {"motivo": "Cliente pediu para retomar"},
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNaoReativou(orcamento_id, antes)


class HistoricoReativacaoTests(ReativacaoTestCase):
    def test_grava_um_registro_com_motivo_e_dados(self):
        orcamento_id = self.criar_com_dois_fixos("EMAIL")
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        self.mudar_catalogo(
            self.servico_fixo_metro,
            ativo=False,
            preco=Decimal("15.00")
        )
        antes = self.recarregar(orcamento_id)
        quantidade_antes = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).count()
        instante = instante_local(
            antes.data_validade + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            resposta = self.reativar(
                orcamento_id,
                motivo="  Cliente pediu para retomar  ",
                usuario=self.usuario_reativacao_precificacao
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
            ),
            (
                "REATIVACAO",
                "AGUARDANDO_APROVACAO",
                "A_ENVIAR",
                self.usuario_reativacao_precificacao,
                "Cliente pediu para retomar",
                instante,
            )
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
            "valor_total_novo": "410.00",
            "itens_atualizados": [
                {
                    "id": self.item_id(orcamento_id, self.servico_fixo),
                    "servico": self.servico_fixo.id,
                    "nome_servico": "Instalação de tomada",
                    "preco_unitario_anterior": "80.00",
                    "preco_unitario_novo": "95.00",
                },
            ],
            "itens_mantidos": [
                {
                    "id": self.item_id(
                        orcamento_id,
                        self.servico_fixo_metro
                    ),
                    "servico": self.servico_fixo_metro.id,
                    "nome_servico": "Passagem de cabo",
                    "preco_unitario": "12.50",
                    "aviso": "SERVICO_INATIVO",
                },
            ],
        })

    def test_recusas_nao_gravam(self):
        orcamento_id = self.criar_a_enviar()
        rascunho = self.criar_rascunho()

        casos = [
            (
                "status errado",
                rascunho,
                self.usuario_reativacao,
                "Retomar",
                400,
            ),
            (
                "sem permissão",
                orcamento_id,
                self.usuario_sem_permissao,
                "Retomar",
                403,
            ),
            ("sem motivo", orcamento_id, self.usuario_reativacao, None, 400),
        ]

        with self.vencido(orcamento_id):
            for descricao, alvo, usuario, motivo, status_http in casos:
                with self.subTest(descricao):
                    resposta = self.reativar(
                        alvo,
                        motivo=motivo,
                        usuario=usuario
                    )

                    self.assertResposta(resposta, status_http)

            self.desativar_cliente()
            self.assertResposta(self.reativar(orcamento_id), 400)

        self.assertFalse(
            HistoricoOrcamento.objects.filter(acao="REATIVACAO").exists()
        )


class ReativacaoNoMapaTests(ReativacaoTestCase):
    def test_transicoes_de_reativacao(self):
        reativacoes = {
            (origem.value, destino.value): permissao
            for (origem, destino, acao), permissao
            in TRANSICOES_PERMITIDAS.items()
            if acao is AcaoHistoricoOrcamentoEnum.REATIVACAO
        }

        self.assertEqual(reativacoes, {
            ("A_ENVIAR", "A_ENVIAR"): "orcamentos.reativar_orcamento",
            ("AGUARDANDO_APROVACAO", "A_ENVIAR"): (
                "orcamentos.reativar_orcamento"
            ),
            ("AGUARDANDO_APROVACAO", "AGUARDANDO_APROVACAO"): (
                "orcamentos.reativar_orcamento"
            ),
            ("REPROVADO", "A_ENVIAR"): "orcamentos.decidir_orcamento",
        })

    def test_reativacao_fora_do_mapa_e_barrada(self):
        aprovado = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado)

        casos = [
            (
                "de APROVADO",
                aprovado,
                StatusOrcamentoEnum.A_ENVIAR,
                "APROVADO -> A_ENVIAR (REATIVACAO)",
            ),
            (
                "de RASCUNHO",
                self.criar_rascunho(),
                StatusOrcamentoEnum.RASCUNHO,
                "RASCUNHO -> RASCUNHO (REATIVACAO)",
            ),
        ]

        for descricao, orcamento_id, status_novo, mensagem in casos:
            with self.subTest(descricao):
                orcamento = self.recarregar(orcamento_id)
                status_atual = orcamento.status
                antes = HistoricoOrcamento.objects.filter(
                    orcamento_id=orcamento_id
                ).count()

                with self.assertRaisesMessage(
                    TransicaoNaoPermitida,
                    mensagem
                ):
                    registrar_transicao(
                        orcamento,
                        status_novo,
                        AcaoHistoricoOrcamentoEnum.REATIVACAO,
                        self.superusuario
                    )

                self.assertEqual(
                    self.recarregar(orcamento_id).status,
                    status_atual
                )
                self.assertEqual(
                    HistoricoOrcamento.objects.filter(
                        orcamento_id=orcamento_id
                    ).count(),
                    antes
                )

    def test_rotas_novas_exigem_autenticacao(self):
        orcamento_id = self.criar_a_enviar()

        for metodo, nome in (
            ("get", "orcamentos-previa-reativacao"),
            ("post", "orcamentos-reativar"),
        ):
            with self.subTest(nome):
                resposta = getattr(self.como(None), metodo)(
                    url(nome, orcamento_id),
                    {},
                    format="json"
                )

                self.assertResposta(resposta, 401, {
                    "detail": (
                        "As credenciais de autenticação "
                        "não foram fornecidas."
                    )
                })

    def test_orcamento_inexistente_devolve_404(self):
        for metodo, nome, usuario in (
            ("get", "orcamentos-previa-reativacao", self.usuario_consulta),
            ("post", "orcamentos-reativar", self.usuario_reativacao),
        ):
            with self.subTest(nome):
                resposta = getattr(self.como(usuario), metodo)(
                    url(nome, 999999),
                    {"motivo": "Retomar"},
                    format="json"
                )

                self.assertResposta(resposta, 404, {
                    "detail": "No Orcamento matches the given query."
                })

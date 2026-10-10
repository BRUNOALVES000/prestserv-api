from datetime import timedelta
from decimal import Decimal

from servicos.models import Servico

from ..models import ItemOrcamento
from .base import (
    MENSAGEM_CLIENTE_INATIVO,
    OrcamentoAPITestCase,
    hoje,
    url,
)


class ConcluirPrecificacaoTests(OrcamentoAPITestCase):
    def setUp(self):
        self.orcamento_id = self.criar_em_precificacao()
        self.item_fixo_id = self.item_id(self.orcamento_id, self.servico_fixo)
        self.item_avaliacao_id = self.item_id(
            self.orcamento_id,
            self.servico_avaliacao
        )

    def precificar(self, dados, usuario=None, orcamento_id=None):
        return self.como(usuario or self.usuario_precificacao).post(
            url(
                "orcamentos-concluir-precificacao",
                orcamento_id or self.orcamento_id
            ),
            dados,
            format="json"
        )

    def dados(self, item_avaliacao=None, itens_fixos=None):
        return {
            "itens_avaliacao": [
                {
                    "id": self.item_avaliacao_id,
                    "descricao_comercial": "Troca de 2 disjuntores",
                    "unidade_medida": "SERVICO_COMPLETO",
                    "quantidade": "1",
                    "preco_unitario": "1000.00",
                    **(item_avaliacao or {}),
                }
            ],
            "itens_fixos": (
                itens_fixos
                if itens_fixos is not None
                else [{"id": self.item_fixo_id, "quantidade": "3"}]
            ),
        }

    def assertNaoAvancou(self, orcamento_id=None):
        orcamento = self.recarregar(orcamento_id or self.orcamento_id)
        self.assertEqual(orcamento.status, "PRECIFICACAO")
        self.assertIsNone(orcamento.valor_total)
        self.assertIsNone(orcamento.concluido_em)
        self.assertIsNone(orcamento.data_validade)
        self.assertFalse(
            orcamento.itens.filter(
                tipo_preco="AVALIACAO",
                preco_unitario__isnull=False
            ).exists()
        )

    def test_conclui_e_avanca_para_a_enviar(self):
        resposta = self.precificar(self.dados(
            item_avaliacao={"descricao_comercial": "  Troca de 2 disjuntores  "}
        ))

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "A_ENVIAR",
            "detail": "Precificação concluída com sucesso.",
        })

        detalhe = self.detalhe(self.orcamento_id)
        self.assertEqual(detalhe["valor_total"], "1240.00")
        self.assertTrue(detalhe["concluido_em"].endswith("-03:00"))
        self.assertEqual(
            detalhe["data_validade"],
            (hoje() + timedelta(days=10)).isoformat()
        )
        itens = {item["id"]: item for item in detalhe["itens"]}
        self.assertEqual(itens[self.item_avaliacao_id], {
            "id": self.item_avaliacao_id,
            "servico": self.servico_avaliacao.id,
            "nome_servico": "Revisão do quadro",
            "descricao_servico": "Revisão completa do quadro de distribuição",
            "descricao_comercial": "Troca de 2 disjuntores",
            "tipo_preco": "AVALIACAO",
            "unidade_medida": "SERVICO_COMPLETO",
            "quantidade": "1.00",
            "preco_unitario": "1000.00",
            "parecer_tecnico": "Parecer técnico: Revisão do quadro",
            "descricao_valor_zero": "",
            "subtotal": "1000.00",
        })
        self.assertEqual(itens[self.item_fixo_id]["quantidade"], "3.00")
        self.assertEqual(itens[self.item_fixo_id]["subtotal"], "240.00")

    def test_itens_fixos_substituem_a_composicao_fixa(self):
        Servico.objects.filter(pk=self.servico_fixo_metro.pk).update(
            preco=Decimal("15.00")
        )

        resposta = self.precificar(self.dados(itens_fixos=[
            {"servico": self.servico_fixo_metro.id, "quantidade": "2"},
        ]))

        self.assertResposta(resposta, 200)
        itens = ItemOrcamento.objects.filter(orcamento_id=self.orcamento_id)
        self.assertEqual(
            {item.servico_id for item in itens},
            {self.servico_avaliacao.id, self.servico_fixo_metro.id}
        )
        item_metro = itens.get(servico=self.servico_fixo_metro)
        self.assertEqual(item_metro.preco_unitario, Decimal("15.00"))
        self.assertEqual(item_metro.quantidade, Decimal("2.00"))
        self.assertEqual(
            self.recarregar(self.orcamento_id).valor_total,
            Decimal("1030.00")
        )

    def test_item_fixo_existente_mantem_o_preco_gravado(self):
        # O item guarda o próprio preço, mesmo que o catálogo mude.
        Servico.objects.filter(pk=self.servico_fixo.pk).update(
            preco=Decimal("100.00")
        )

        resposta = self.precificar(self.dados())

        self.assertResposta(resposta, 200)
        self.assertEqual(
            ItemOrcamento.objects.get(id=self.item_fixo_id).preco_unitario,
            Decimal("80.00")
        )
        self.assertEqual(
            self.recarregar(self.orcamento_id).valor_total,
            Decimal("1240.00")
        )

    def test_preco_zero_com_justificativa_e_aceito(self):
        resposta = self.precificar(self.dados(
            item_avaliacao={
                "preco_unitario": "0",
                "descricao_valor_zero": "Cortesia na instalação",
            },
            itens_fixos=[{"id": self.item_fixo_id, "quantidade": "2"}],
        ))

        self.assertResposta(resposta, 200)
        item = ItemOrcamento.objects.get(id=self.item_avaliacao_id)
        self.assertEqual(item.preco_unitario, Decimal("0.00"))
        self.assertEqual(item.descricao_valor_zero, "Cortesia na instalação")
        self.assertEqual(item.subtotal, Decimal("0.00"))
        self.assertEqual(
            self.recarregar(self.orcamento_id).valor_total,
            Decimal("160.00")
        )

    def test_sem_permissao_e_recusado_com_400(self):
        resposta = self.precificar(
            self.dados(),
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "O usuário não possui permissão para precificar orçamentos."
            ]
        })
        self.assertNaoAvancou()

    def test_status_errado_e_recusado(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.precificar(
            {
                "itens_avaliacao": [
                    {
                        "id": self.item_id(
                            orcamento_id,
                            self.servico_avaliacao
                        ),
                        "descricao_comercial": "Troca",
                        "unidade_medida": "SERVICO_COMPLETO",
                        "quantidade": "1",
                        "preco_unitario": "100.00",
                    }
                ],
                "itens_fixos": [],
            },
            orcamento_id=orcamento_id
        )

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "O orçamento não está na etapa de precificação."
            ]
        })
        self.assertEqual(
            self.recarregar(orcamento_id).status,
            "AVALIACAO_TECNICA"
        )

    def test_cliente_inativo_e_recusado(self):
        self.desativar_cliente()

        resposta = self.precificar(self.dados())

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoAvancou()

    def test_item_avaliacao_faltando_e_recusado(self):
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_avaliacao.id},
            {"servico": self.servico_avaliacao_2.id},
        ])
        self.concluir_definicao(orcamento_id)
        self.concluir_avaliacao(orcamento_id)
        item_faltante = self.item_id(orcamento_id, self.servico_avaliacao_2)

        resposta = self.precificar(
            {
                "itens_avaliacao": [
                    {
                        "id": self.item_id(
                            orcamento_id,
                            self.servico_avaliacao
                        ),
                        "descricao_comercial": "Troca",
                        "unidade_medida": "SERVICO_COMPLETO",
                        "quantidade": "1",
                        "preco_unitario": "100.00",
                    }
                ],
                "itens_fixos": [],
            },
            orcamento_id=orcamento_id
        )

        self.assertResposta(resposta, 400, {
            "itens_avaliacao": [
                f"Faltam dados de precificação para os itens {item_faltante}."
            ]
        })
        self.assertNaoAvancou(orcamento_id)

    def test_regras_do_item_avaliacao(self):
        casos = [
            (
                "preço zero sem justificativa",
                {"preco_unitario": "0"},
                {"descricao_valor_zero": [
                    "Informe o motivo para o item possuir preço "
                    "unitário igual a zero."
                ]},
            ),
            (
                "justificativa com preço maior que zero",
                {"descricao_valor_zero": "Cortesia"},
                {"descricao_valor_zero": [
                    "A descrição de valor zero somente deve ser informada "
                    "quando o preço unitário for igual a zero."
                ]},
            ),
            (
                "SERVICO_COMPLETO com quantidade diferente de 1",
                {"quantidade": "2"},
                {"quantidade": [
                    "Itens definidos como Serviço completo devem possuir "
                    "quantidade igual a 1."
                ]},
            ),
            (
                "UNIDADE com quantidade fracionada",
                {"unidade_medida": "UNIDADE", "quantidade": "1.5"},
                {"quantidade": [
                    "Itens medidos por Unidade devem possuir "
                    "quantidade inteira."
                ]},
            ),
            (
                "subtotal acima do limite",
                {
                    "unidade_medida": "HORA",
                    "quantidade": "99999.99",
                    "preco_unitario": "9999999.99",
                },
                {"non_field_errors": [
                    "O subtotal do item ultrapassa o valor máximo "
                    "permitido para um orçamento."
                ]},
            ),
        ]

        for descricao, alteracao, erro in casos:
            with self.subTest(descricao):
                resposta = self.precificar(
                    self.dados(item_avaliacao=alteracao)
                )

                self.assertResposta(resposta, 400, {
                    "itens_avaliacao": [erro]
                })
                self.assertNaoAvancou()

    def test_servico_duplicado_em_itens_fixos_e_recusado(self):
        resposta = self.precificar(self.dados(itens_fixos=[
            {"id": self.item_fixo_id, "quantidade": "1"},
            {"servico": self.servico_fixo.id, "quantidade": "1"},
        ]))

        self.assertResposta(resposta, 400, {
            "itens_fixos": [
                "Um mesmo serviço não pode aparecer "
                "mais de uma vez no orçamento."
            ]
        })
        self.assertNaoAvancou()

    def test_servico_repetido_entre_as_listas_e_recusado(self):
        # O serviço do item AVALIACAO passou a ser FIXO no catálogo e
        # volta como item novo em itens_fixos.
        Servico.objects.filter(pk=self.servico_avaliacao.pk).update(
            tipo_preco="FIXO",
            preco=Decimal("50.00"),
            unidade_medida="UNIDADE",
        )

        resposta = self.precificar(self.dados(itens_fixos=[
            {"id": self.item_fixo_id, "quantidade": "3"},
            {"servico": self.servico_avaliacao.id, "quantidade": "1"},
        ]))

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "Um mesmo serviço não pode aparecer "
                "mais de uma vez no orçamento."
            ]
        })
        self.assertNaoAvancou()

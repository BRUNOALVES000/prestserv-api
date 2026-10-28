from datetime import timedelta
from decimal import Decimal

from ..models import ItemOrcamento
from .base import (
    MENSAGEM_CLIENTE_INATIVO,
    OrcamentoAPITestCase,
    criar_avaliador,
    criar_colaborador,
    hoje,
    url,
)


MENSAGEM_SEM_PERMISSAO = (
    "O usuário não possui permissão para realizar a definição técnica "
    "do orçamento."
)


class ConcluirDefinicaoTecnicaTests(OrcamentoAPITestCase):
    def setUp(self):
        self.orcamento_id = self.criar_em_definicao_tecnica()
        self.item_fixo_id = self.item_id(self.orcamento_id, self.servico_fixo)
        self.item_avaliacao_id = self.item_id(
            self.orcamento_id,
            self.servico_avaliacao
        )

    def concluir(self, dados, usuario=None, orcamento_id=None):
        return self.como(usuario or self.usuario_definicao).post(
            url(
                "orcamentos-concluir-definicao-tecnica",
                orcamento_id or self.orcamento_id
            ),
            dados,
            format="json"
        )

    def assertNaoAvancou(self):
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(orcamento.status, "DEFINICAO_TECNICA")
        self.assertIsNone(orcamento.avaliador_responsavel)
        self.assertIsNone(orcamento.data_avaliacao)
        self.assertEqual(
            set(orcamento.itens.values_list("id", flat=True)),
            {self.item_fixo_id, self.item_avaliacao_id}
        )

    def test_conclui_e_avanca_para_avaliacao_tecnica(self):
        data = hoje() + timedelta(days=3)

        resposta = self.concluir(
            self.dados_definicao(self.orcamento_id, data=data)
        )

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "AVALIACAO_TECNICA",
            "detail": "Definição técnica concluída com sucesso.",
        })
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(
            orcamento.avaliador_responsavel,
            self.colaborador_tecnico
        )
        self.assertEqual(orcamento.data_avaliacao, data)
        self.assertEqual(
            set(orcamento.itens.values_list("id", flat=True)),
            {self.item_fixo_id, self.item_avaliacao_id}
        )
        self.assertEqual(
            orcamento.itens.get(id=self.item_fixo_id).quantidade,
            Decimal("2.00")
        )

    def test_composicao_pode_manter_remover_e_acrescentar_itens(self):
        resposta = self.concluir(self.dados_definicao(
            self.orcamento_id,
            itens=[
                {"id": self.item_avaliacao_id},
                {"servico": self.servico_fixo_metro.id, "quantidade": "4.5"},
                {"servico": self.servico_avaliacao_2.id},
            ]
        ))

        self.assertResposta(resposta, 200)
        itens = {
            item.servico_id: item
            for item in ItemOrcamento.objects.filter(
                orcamento_id=self.orcamento_id
            )
        }
        self.assertEqual(set(itens), {
            self.servico_avaliacao.id,
            self.servico_fixo_metro.id,
            self.servico_avaliacao_2.id,
        })
        self.assertEqual(
            itens[self.servico_avaliacao.id].id,
            self.item_avaliacao_id
        )
        item_metro = itens[self.servico_fixo_metro.id]
        self.assertEqual(item_metro.tipo_preco, "FIXO")
        self.assertEqual(item_metro.unidade_medida, "METRO")
        self.assertEqual(item_metro.quantidade, Decimal("4.50"))
        self.assertEqual(item_metro.preco_unitario, Decimal("12.50"))
        item_avaliacao_2 = itens[self.servico_avaliacao_2.id]
        self.assertEqual(item_avaliacao_2.tipo_preco, "AVALIACAO")
        self.assertIsNone(item_avaliacao_2.quantidade)
        self.assertIsNone(item_avaliacao_2.preco_unitario)

    def test_data_de_hoje_e_gestor_como_avaliador_sao_aceitos(self):
        resposta = self.concluir(self.dados_definicao(
            self.orcamento_id,
            avaliador=self.colaborador_gestor,
            data=hoje(),
        ))

        self.assertResposta(resposta, 200)
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(
            orcamento.avaliador_responsavel,
            self.colaborador_gestor
        )
        self.assertEqual(orcamento.data_avaliacao, hoje())

    def test_sem_permissao_e_recusado_com_403(self):
        resposta = self.concluir(
            self.dados_definicao(self.orcamento_id),
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 403, {
            "detail": (
                "O usuário não possui permissão para realizar "
                "a definição técnica do orçamento."
            )
        })
        self.assertNaoAvancou()

    def test_status_errado_vem_antes_da_permissao(self):
        orcamento_id = self.criar_a_enviar()
        dados = self.dados_definicao(orcamento_id)

        for usuario in (self.usuario_definicao, self.usuario_sem_permissao):
            with self.subTest(usuario.username):
                resposta = self.concluir(
                    dados,
                    usuario=usuario,
                    orcamento_id=orcamento_id
                )

                self.assertResposta(resposta, 400, {
                    "non_field_errors": [
                        "O orçamento não está na etapa de definição técnica."
                    ]
                })
                self.assertEqual(
                    self.recarregar(orcamento_id).status,
                    "A_ENVIAR"
                )

    def test_cliente_inativo_vem_antes_da_permissao(self):
        self.desativar_cliente()

        resposta = self.concluir(
            self.dados_definicao(self.orcamento_id),
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoAvancou()

    def test_permissao_vem_antes_das_regras_do_corpo(self):
        # O avaliador, a data e a composição dos itens são conferidos depois
        # da permissão.
        casos = [
            (
                "avaliador inelegível",
                self.dados_definicao(
                    self.orcamento_id,
                    avaliador=criar_avaliador("Inativo", ativo=False)
                ),
            ),
            (
                "data anterior a hoje",
                self.dados_definicao(
                    self.orcamento_id,
                    data=hoje() - timedelta(days=1)
                ),
            ),
            (
                "sem item por avaliação",
                self.dados_definicao(
                    self.orcamento_id,
                    itens=[{"id": self.item_fixo_id}]
                ),
            ),
        ]

        for descricao, dados in casos:
            with self.subTest(descricao):
                resposta = self.concluir(
                    dados,
                    usuario=self.usuario_sem_permissao
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO
                })
                self.assertNaoAvancou()

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        orcamento_id = self.criar_a_enviar()
        dados = self.dados_definicao(orcamento_id)
        del dados["data_avaliacao"]

        resposta = self.concluir(
            dados,
            usuario=self.usuario_sem_permissao,
            orcamento_id=orcamento_id
        )

        self.assertResposta(resposta, 400, {
            "data_avaliacao": ["Este campo é obrigatório."]
        })
        self.assertEqual(self.recarregar(orcamento_id).status, "A_ENVIAR")

    def test_cliente_inativo_e_recusado(self):
        self.desativar_cliente()

        resposta = self.concluir(self.dados_definicao(self.orcamento_id))

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoAvancou()

    def test_avaliador_inelegivel_e_recusado(self):
        casos = [
            (
                "inativo",
                criar_avaliador("Inativo", ativo=False),
                "O avaliador está inativo.",
            ),
            (
                "sem acesso ao sistema",
                criar_avaliador("Sem Acesso", acesso_sistema=False),
                "O avaliador não possui acesso ao sistema.",
            ),
            (
                "sem usuário",
                criar_colaborador("Sem Usuário", "TECNICO"),
                "O avaliador não possui usuário vinculado.",
            ),
            (
                "usuário inativo",
                criar_avaliador("Usuário Inativo", usuario_ativo=False),
                "O usuário vinculado ao avaliador está inativo.",
            ),
            (
                "cargo ATENDENTE",
                criar_avaliador("Atendente", cargo="ATENDENTE"),
                "A avaliação técnica deve ser atribuída "
                "a um Técnico ou Gestor.",
            ),
            (
                "sem avaliar_orcamento",
                criar_avaliador("Sem Permissão", com_permissao=False),
                "O avaliador não possui permissão para realizar "
                "avaliações de orçamento.",
            ),
        ]

        for descricao, avaliador, mensagem in casos:
            with self.subTest(descricao):
                resposta = self.concluir(self.dados_definicao(
                    self.orcamento_id,
                    avaliador=avaliador
                ))

                self.assertResposta(resposta, 400, {
                    "avaliador_responsavel": [mensagem]
                })
                self.assertNaoAvancou()

    def test_data_anterior_a_hoje_e_recusada(self):
        resposta = self.concluir(self.dados_definicao(
            self.orcamento_id,
            data=hoje() - timedelta(days=1)
        ))

        self.assertResposta(resposta, 400, {
            "data_avaliacao": [
                "A data da avaliação não pode ser anterior à data atual."
            ]
        })
        self.assertNaoAvancou()

    def test_sem_item_avaliacao_restante_e_recusado(self):
        resposta = self.concluir(self.dados_definicao(
            self.orcamento_id,
            itens=[{"id": self.item_fixo_id}]
        ))

        self.assertResposta(resposta, 400, {
            "itens": [
                "A definição técnica deve manter pelo menos "
                "um serviço sob avaliação."
            ]
        })
        self.assertNaoAvancou()

    def test_servico_duplicado_e_recusado(self):
        resposta = self.concluir(self.dados_definicao(
            self.orcamento_id,
            itens=[
                {"id": self.item_fixo_id},
                {"id": self.item_avaliacao_id},
                {"servico": self.servico_fixo.id, "quantidade": "1"},
            ]
        ))

        self.assertResposta(resposta, 400, {
            "itens": [
                "Um mesmo serviço não pode aparecer "
                "mais de uma vez no orçamento."
            ]
        })
        self.assertNaoAvancou()

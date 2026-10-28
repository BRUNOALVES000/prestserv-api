from datetime import timedelta

from colaboradores.models import Colaborador

from ..models import ItemOrcamento
from .base import (
    CAMPOS_AVALIACAO_TECNICA,
    CAMPOS_ITEM_AVALIACAO_TECNICA,
    MENSAGEM_CLIENTE_INATIVO,
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    hoje,
    url,
)


MENSAGEM_STATUS = "O orçamento não está na etapa de avaliação técnica."

MENSAGEM_SEM_PERMISSAO_AVALIACAO = (
    "O usuário não possui permissão para realizar avaliações de orçamento."
)

MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO = (
    "Somente o avaliador responsável pode concluir esta avaliação técnica."
)


class VisaoAvaliacaoTecnicaTests(OrcamentoAPITestCase):
    def ver(self, orcamento_id, usuario=None):
        # Por padrão, pelo Carlos, o avaliador dos orçamentos das fixtures.
        return self.como(usuario or self.usuario_avaliador).get(
            url("orcamentos-avaliacao-tecnica", orcamento_id)
        )

    def test_visao_reduzida_sem_precos(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.ver(orcamento_id)

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        self.assertEqual(set(corpo), CAMPOS_AVALIACAO_TECNICA)

        for item in corpo["itens"]:
            self.assertEqual(set(item), CAMPOS_ITEM_AVALIACAO_TECNICA)

        self.assertEqual(corpo, {
            "id": orcamento_id,
            "status": "AVALIACAO_TECNICA",
            "cliente": self.cliente.id,
            "cliente_nome": "João da Silva",
            "observacoes": "",
            "cep_execucao": "76380000",
            "logradouro_execucao": "Rua 1",
            "numero_execucao": "100",
            "complemento_execucao": "Casa",
            "bairro_execucao": "Centro",
            "cidade_execucao": "Goianésia",
            "estado_execucao": "GO",
            "avaliador_responsavel": self.colaborador_tecnico.id,
            "avaliador_responsavel_nome": "Carlos Técnico",
            "data_avaliacao": (hoje() + timedelta(days=2)).isoformat(),
            "itens": [
                {
                    "id": self.item_id(orcamento_id, self.servico_fixo),
                    "servico": self.servico_fixo.id,
                    "nome_servico": "Instalação de tomada",
                    "descricao_servico": "Tomada 10A",
                    "tipo_preco": "FIXO",
                    "unidade_medida": "UNIDADE",
                    "quantidade": "2.00",
                },
                {
                    "id": self.item_id(orcamento_id, self.servico_avaliacao),
                    "servico": self.servico_avaliacao.id,
                    "nome_servico": "Revisão do quadro",
                    "descricao_servico": (
                        "Revisão completa do quadro de distribuição"
                    ),
                    "tipo_preco": "AVALIACAO",
                    "unidade_medida": None,
                    "quantidade": None,
                },
            ],
        })

    def test_fora_da_avaliacao_tecnica_e_recusado(self):
        # Quem vê o orçamento e não é o avaliador recebe o erro de status, e
        # não o 403: o status vem antes do avaliador responsável.
        orcamento_id = self.criar_em_definicao_tecnica()

        resposta = self.ver(orcamento_id, self.usuario_consulta)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_STATUS]
        })

    def test_sem_view_orcamento_e_recusado(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.ver(orcamento_id, self.usuario_sem_permissao)

        self.assertResposta(resposta, 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_MODEL
        })


class ConcluirAvaliacaoTecnicaTests(OrcamentoAPITestCase):
    def setUp(self):
        self.orcamento_id = self.criar_em_avaliacao_tecnica()
        self.item_fixo_id = self.item_id(self.orcamento_id, self.servico_fixo)
        self.item_avaliacao_id = self.item_id(
            self.orcamento_id,
            self.servico_avaliacao
        )
        self.dados = {
            "itens": [
                {
                    "id": self.item_avaliacao_id,
                    "parecer_tecnico": "Quadro precisa de 2 disjuntores.",
                },
            ]
        }

    def concluir(self, dados, usuario=None, orcamento_id=None):
        return self.como(usuario or self.usuario_avaliador).post(
            url(
                "orcamentos-concluir-avaliacao-tecnica",
                orcamento_id or self.orcamento_id
            ),
            dados,
            format="json"
        )

    def assertNaoAvancou(self, orcamento_id=None):
        orcamento = self.recarregar(orcamento_id or self.orcamento_id)
        self.assertEqual(orcamento.status, "AVALIACAO_TECNICA")
        self.assertIsNone(orcamento.avaliacao_realizada_por)
        self.assertIsNone(orcamento.avaliacao_concluida_em)
        self.assertFalse(
            orcamento.itens.exclude(parecer_tecnico="").exists()
        )

    def test_avaliador_responsavel_conclui(self):
        resposta = self.concluir({
            "itens": [
                {
                    "id": self.item_avaliacao_id,
                    "parecer_tecnico": "  Quadro precisa de 2 disjuntores.  ",
                },
            ]
        })

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "PRECIFICACAO",
            "detail": "Avaliação técnica concluída com sucesso.",
        })
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(
            orcamento.avaliacao_realizada_por,
            self.colaborador_tecnico
        )
        self.assertIsNotNone(orcamento.avaliacao_concluida_em)
        self.assertEqual(
            orcamento.itens.get(id=self.item_avaliacao_id).parecer_tecnico,
            "Quadro precisa de 2 disjuntores."
        )
        self.assertEqual(
            orcamento.itens.get(id=self.item_fixo_id).parecer_tecnico,
            ""
        )

        detalhe = self.detalhe(self.orcamento_id)
        self.assertEqual(
            detalhe["avaliacao_realizada_por"],
            self.colaborador_tecnico.id
        )
        self.assertEqual(
            detalhe["avaliacao_realizada_por_nome"],
            "Carlos Técnico"
        )
        self.assertTrue(detalhe["avaliacao_concluida_em"].endswith("-03:00"))

    def test_quem_nao_e_o_avaliador_responsavel_e_recusado(self):
        # Sem a permissão de avaliar, o 403 é o da permissão. A Ana pode
        # avaliar, e o superusuário passa em qualquer has_perm, mas nenhum
        # dos dois passa na checagem por objeto do avaliador responsável.
        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_AVALIACAO),
            (self.usuario_avaliador_gestor, MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO),
            (self.superusuario, MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO),
        ):
            with self.subTest(usuario.username):
                resposta = self.concluir(self.dados, usuario=usuario)

                self.assertResposta(resposta, 403, {"detail": mensagem})
                self.assertNaoAvancou()

    def test_status_errado_e_recusado(self):
        orcamento_id = self.criar_em_definicao_tecnica()

        # Pela Ana, que vê todos os orçamentos. O Carlos não vê um orçamento
        # fora da avaliação técnica e receberia 404.
        resposta = self.concluir(
            {
                "itens": [
                    {
                        "id": self.item_id(
                            orcamento_id,
                            self.servico_avaliacao
                        ),
                        "parecer_tecnico": "Parecer",
                    },
                ]
            },
            usuario=self.usuario_avaliador_gestor,
            orcamento_id=orcamento_id
        )

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "O orçamento não está na etapa de avaliação técnica."
            ]
        })
        self.assertEqual(
            self.recarregar(orcamento_id).status,
            "DEFINICAO_TECNICA"
        )

    def test_cliente_inativo_e_recusado(self):
        self.desativar_cliente()

        resposta = self.concluir(self.dados)

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoAvancou()

    def test_avaliador_inativado_depois_da_definicao_e_recusado(self):
        Colaborador.objects.filter(pk=self.colaborador_tecnico.pk).update(
            ativo=False
        )

        resposta = self.concluir(self.dados)

        self.assertResposta(resposta, 400, {
            "non_field_errors": ["O avaliador está inativo."]
        })
        self.assertNaoAvancou()

    def test_item_avaliacao_sem_parecer_e_recusado(self):
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_avaliacao.id},
            {"servico": self.servico_avaliacao_2.id},
        ])
        self.concluir_definicao(orcamento_id)

        resposta = self.concluir(
            {
                "itens": [
                    {
                        "id": self.item_id(
                            orcamento_id,
                            self.servico_avaliacao
                        ),
                        "parecer_tecnico": "Parecer",
                    },
                ]
            },
            orcamento_id=orcamento_id
        )

        self.assertResposta(resposta, 400, {
            "itens": [
                "Todos os itens sob avaliação devem possuir parecer "
                "técnico antes da conclusão."
            ]
        })
        self.assertNaoAvancou(orcamento_id)

    def test_parecer_em_item_fixo_e_recusado(self):
        resposta = self.concluir({
            "itens": [
                *self.dados["itens"],
                {"id": self.item_fixo_id, "parecer_tecnico": "Parecer"},
            ]
        })

        self.assertResposta(resposta, 400, {
            "itens": [
                f"O item {self.item_fixo_id} não é um item sob avaliação "
                "e não pode receber parecer técnico."
            ]
        })
        self.assertNaoAvancou()

    def test_parecer_em_branco_e_recusado(self):
        resposta = self.concluir({
            "itens": [
                {"id": self.item_avaliacao_id, "parecer_tecnico": "   "},
            ]
        })

        self.assertResposta(resposta, 400, {
            "itens": [
                {"parecer_tecnico": ["Este campo não pode estar em branco."]}
            ]
        })
        self.assertNaoAvancou()
        self.assertFalse(
            ItemOrcamento.objects.exclude(parecer_tecnico="").exists()
        )

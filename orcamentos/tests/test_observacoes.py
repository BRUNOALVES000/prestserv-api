from datetime import timedelta

from ..models import HistoricoOrcamento
from .base import OrcamentoAPITestCase, hoje, url


TEXTO_INICIAL = "Atendimento em horário comercial."

TEXTO_NOVO = "Material não incluso."

MENSAGEM_LIMITE = (
    "Certifique-se de que este campo não tenha mais de 1000 caracteres."
)

MENSAGEM_NULO = "Este campo não pode ser nulo."

MENSAGEM_NAO_TEXTO = "Não é uma string válida."

MENSAGEM_SO_RASCUNHO = (
    "Somente orçamentos em rascunho podem ser alterados por esta operação."
)

MENSAGEM_SEM_PERMISSAO_DEFINICAO = (
    "O usuário não possui permissão para realizar a definição técnica "
    "do orçamento."
)

MENSAGEM_SEM_PERMISSAO_PRECIFICACAO = (
    "O usuário não possui permissão para precificar orçamentos."
)

# Valores recusados pelo campo, com a mensagem de cada um.
VALORES_INVALIDOS = [
    ("acima de 1000 caracteres", "x" * 1001, MENSAGEM_LIMITE),
    ("nulo", None, MENSAGEM_NULO),
    ("lista", ["Texto"], MENSAGEM_NAO_TEXTO),
]


class ObservacoesTestCase(OrcamentoAPITestCase):
    """Atalhos para os testes das observações da proposta."""

    def criar_com_observacoes(self, itens=None):
        # Sem itens informados, o orçamento tem um item fixo e um por
        # avaliação e nasce na definição técnica.
        if itens is None:
            itens = [
                {"servico": self.servico_fixo.id, "quantidade": "2"},
                {"servico": self.servico_avaliacao.id},
            ]

        resposta = self.como(self.usuario_criacao).post(
            url("orcamentos-listar-criar"),
            {
                "cliente": self.cliente.id,
                "endereco_cliente": self.endereco.id,
                "observacoes": TEXTO_INICIAL,
                "itens": itens,
            },
            format="json"
        )

        self.assertResposta(resposta, 201)

        return resposta.json()["id"]

    def estado(self, orcamento_id):
        """O texto, o status, os itens e o histórico do orçamento."""
        orcamento = self.recarregar(orcamento_id)

        return {
            "observacoes": orcamento.observacoes,
            "status": orcamento.status,
            "itens": list(
                orcamento.itens.order_by("pk").values_list(
                    "pk",
                    "servico_id",
                    "quantidade",
                    "preco_unitario",
                    "descricao_comercial",
                )
            ),
            "historico": list(
                HistoricoOrcamento.objects.filter(
                    orcamento_id=orcamento_id
                ).order_by("pk").values_list("pk", flat=True)
            ),
        }

    def registros(self, orcamento_id):
        return list(
            HistoricoOrcamento.objects.filter(
                orcamento_id=orcamento_id
            ).order_by("pk").values_list(
                "acao",
                "status_anterior",
                "status_novo",
            )
        )

    def ultimo_registro(self, orcamento_id):
        return HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).order_by("pk").last()

    def assertObservacoes(self, orcamento_id, texto):
        self.assertEqual(self.recarregar(orcamento_id).observacoes, texto)

    def assertEdicaoRecusada(self, orcamento_id):
        resposta = self.como(self.usuario_edicao).patch(
            url("orcamentos-detalhar-atualizar-rascunho", orcamento_id),
            {"observacoes": TEXTO_NOVO},
            format="json"
        )

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_SO_RASCUNHO]
        })
        self.assertObservacoes(orcamento_id, TEXTO_INICIAL)


class ObservacoesDefinicaoTecnicaTests(ObservacoesTestCase):
    def setUp(self):
        self.orcamento_id = self.criar_com_observacoes()
        self.assertEqual(
            self.recarregar(self.orcamento_id).status,
            "DEFINICAO_TECNICA"
        )

    def concluir(self, extra, usuario=None, data=None):
        return self.como(usuario or self.usuario_definicao).post(
            url(
                "orcamentos-concluir-definicao-tecnica",
                self.orcamento_id
            ),
            {
                **self.dados_definicao(self.orcamento_id, data=data),
                **extra,
            },
            format="json"
        )

    def test_grava_o_texto_aparado(self):
        resposta = self.concluir({
            "observacoes": "  Material não incluso.\nPrazo: 2 dias.  "
        })

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "AVALIACAO_TECNICA",
            "detail": "Definição técnica concluída com sucesso.",
        })
        self.assertEqual(
            self.detalhe(self.orcamento_id)["observacoes"],
            "Material não incluso.\nPrazo: 2 dias."
        )

    def test_texto_vazio_apaga_as_observacoes(self):
        resposta = self.concluir({"observacoes": ""})

        self.assertResposta(resposta, 200)
        self.assertObservacoes(self.orcamento_id, "")

    def test_campo_ausente_mantem_o_texto(self):
        resposta = self.concluir({})

        self.assertResposta(resposta, 200)
        self.assertObservacoes(self.orcamento_id, TEXTO_INICIAL)

    def test_texto_mudado_nao_entra_no_historico(self):
        resposta = self.concluir({"observacoes": TEXTO_NOVO})

        self.assertResposta(resposta, 200)
        self.assertObservacoes(self.orcamento_id, TEXTO_NOVO)
        self.assertEqual(self.registros(self.orcamento_id), [
            ("CRIACAO", "", "DEFINICAO_TECNICA"),
            ("AVANCO", "DEFINICAO_TECNICA", "AVALIACAO_TECNICA"),
        ])
        self.assertEqual(self.ultimo_registro(self.orcamento_id).dados, {})

    def test_campo_invalido_e_recusado_sem_gravar(self):
        # O erro do campo vem antes da permissão.
        antes = self.estado(self.orcamento_id)

        for usuario in (self.usuario_definicao, self.usuario_sem_permissao):
            for descricao, valor, mensagem in VALORES_INVALIDOS:
                with self.subTest(usuario=usuario.username, caso=descricao):
                    resposta = self.concluir(
                        {"observacoes": valor},
                        usuario=usuario
                    )

                    self.assertResposta(resposta, 400, {
                        "observacoes": [mensagem]
                    })
                    self.assertEqual(self.estado(self.orcamento_id), antes)

    def test_sem_permissao_nao_grava(self):
        antes = self.estado(self.orcamento_id)

        resposta = self.concluir(
            {"observacoes": TEXTO_NOVO},
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_DEFINICAO
        })
        self.assertEqual(self.estado(self.orcamento_id), antes)

    def test_regra_do_corpo_violada_nao_grava(self):
        antes = self.estado(self.orcamento_id)

        resposta = self.concluir(
            {"observacoes": TEXTO_NOVO},
            data=hoje() - timedelta(days=1)
        )

        self.assertResposta(resposta, 400, {
            "data_avaliacao": [
                "A data da avaliação não pode ser anterior à data atual."
            ]
        })
        self.assertEqual(self.estado(self.orcamento_id), antes)


class ObservacoesPrecificacaoTests(ObservacoesTestCase):
    def setUp(self):
        self.orcamento_id = self.criar_com_observacoes()
        self.concluir_definicao(self.orcamento_id)
        self.concluir_avaliacao(self.orcamento_id)

    def precificar(self, extra, usuario=None, dados=None):
        if dados is None:
            dados = self.dados_precificacao(self.orcamento_id)

        return self.como(usuario or self.usuario_precificacao).post(
            url("orcamentos-concluir-precificacao", self.orcamento_id),
            {**dados, **extra},
            format="json"
        )

    def test_grava_o_texto_aparado(self):
        resposta = self.precificar({
            "observacoes": "  Material não incluso.\nPrazo: 2 dias.  "
        })

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "A_ENVIAR",
            "detail": "Precificação concluída com sucesso.",
        })
        self.assertEqual(
            self.detalhe(self.orcamento_id)["observacoes"],
            "Material não incluso.\nPrazo: 2 dias."
        )

    def test_texto_vazio_apaga_as_observacoes(self):
        resposta = self.precificar({"observacoes": ""})

        self.assertResposta(resposta, 200)
        self.assertObservacoes(self.orcamento_id, "")

    def test_campo_ausente_mantem_o_texto(self):
        resposta = self.precificar({})

        self.assertResposta(resposta, 200)
        self.assertObservacoes(self.orcamento_id, TEXTO_INICIAL)

    def test_texto_mudado_nao_entra_no_historico(self):
        resposta = self.precificar({"observacoes": TEXTO_NOVO})

        self.assertResposta(resposta, 200)
        self.assertObservacoes(self.orcamento_id, TEXTO_NOVO)
        self.assertEqual(self.registros(self.orcamento_id), [
            ("CRIACAO", "", "DEFINICAO_TECNICA"),
            ("AVANCO", "DEFINICAO_TECNICA", "AVALIACAO_TECNICA"),
            ("AVANCO", "AVALIACAO_TECNICA", "PRECIFICACAO"),
            ("AVANCO", "PRECIFICACAO", "A_ENVIAR"),
        ])
        self.assertEqual(self.ultimo_registro(self.orcamento_id).dados, {})

    def test_campo_invalido_e_recusado_sem_gravar(self):
        # O erro do campo vem antes da permissão.
        antes = self.estado(self.orcamento_id)

        for usuario in (
            self.usuario_precificacao,
            self.usuario_sem_permissao,
        ):
            for descricao, valor, mensagem in VALORES_INVALIDOS:
                with self.subTest(usuario=usuario.username, caso=descricao):
                    resposta = self.precificar(
                        {"observacoes": valor},
                        usuario=usuario
                    )

                    self.assertResposta(resposta, 400, {
                        "observacoes": [mensagem]
                    })
                    self.assertEqual(self.estado(self.orcamento_id), antes)

    def test_sem_permissao_nao_grava(self):
        antes = self.estado(self.orcamento_id)

        resposta = self.precificar(
            {"observacoes": TEXTO_NOVO},
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_PRECIFICACAO
        })
        self.assertEqual(self.estado(self.orcamento_id), antes)

    def test_regra_do_corpo_violada_nao_grava(self):
        antes = self.estado(self.orcamento_id)
        item_avaliacao_id = self.item_id(
            self.orcamento_id,
            self.servico_avaliacao
        )
        dados = self.dados_precificacao(self.orcamento_id)
        dados["itens_avaliacao"] = []

        resposta = self.precificar(
            {"observacoes": TEXTO_NOVO},
            dados=dados
        )

        self.assertResposta(resposta, 400, {
            "itens_avaliacao": [
                "Faltam dados de precificação para os itens "
                f"{item_avaliacao_id}."
            ]
        })
        self.assertEqual(self.estado(self.orcamento_id), antes)


class ObservacoesBloqueadasTests(ObservacoesTestCase):
    """As demais ações ignoram o campo, e o PATCH só vale no rascunho."""

    def test_avaliacao_tecnica_nao_altera_o_texto(self):
        orcamento_id = self.criar_com_observacoes()
        self.concluir_definicao(orcamento_id)

        self.assertEdicaoRecusada(orcamento_id)

        resposta = self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": self.colaborador_gestor.id,
                "motivo": "Carlos de férias",
                "nova_data_avaliacao": (
                    hoje() + timedelta(days=5)
                ).isoformat(),
                "observacoes": TEXTO_NOVO,
            },
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertObservacoes(orcamento_id, TEXTO_INICIAL)

        # Depois da reatribuição, quem conclui é a nova avaliadora.
        resposta = self.como(self.usuario_avaliador_gestor).post(
            url("orcamentos-concluir-avaliacao-tecnica", orcamento_id),
            {
                **self.dados_avaliacao(orcamento_id),
                "observacoes": TEXTO_NOVO,
            },
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "PRECIFICACAO")
        self.assertObservacoes(orcamento_id, TEXTO_INICIAL)

    def test_de_a_enviar_em_diante_nao_altera_o_texto(self):
        # Só com item fixo, o orçamento nasce em A_ENVIAR.
        so_fixo = [{"servico": self.servico_fixo.id, "quantidade": "2"}]
        a_aprovar = self.criar_com_observacoes(so_fixo)
        a_reprovar = self.criar_com_observacoes(so_fixo)

        self.assertEqual(self.recarregar(a_aprovar).status, "A_ENVIAR")
        self.assertEdicaoRecusada(a_aprovar)

        for orcamento_id in (a_aprovar, a_reprovar):
            resposta = self.como(self.usuario_envio).post(
                url("orcamentos-registrar-envio", orcamento_id),
                {"forma_envio": "MANUAL", "observacoes": TEXTO_NOVO},
                format="json"
            )

            self.assertResposta(resposta, 200)
            self.assertObservacoes(orcamento_id, TEXTO_INICIAL)

        self.assertEqual(
            self.recarregar(a_aprovar).status,
            "AGUARDANDO_APROVACAO"
        )
        self.assertEdicaoRecusada(a_aprovar)

        resposta = self.como(self.usuario_decisao).post(
            url("orcamentos-aprovar", a_aprovar),
            {"observacoes": TEXTO_NOVO},
            format="json"
        )

        self.assertResposta(resposta, 200)

        resposta = self.como(self.usuario_decisao).post(
            url("orcamentos-reprovar", a_reprovar),
            {
                "motivo_reprovacao": "PRECO",
                "descricao_motivo_reprovacao": "",
                "observacoes": TEXTO_NOVO,
            },
            format="json"
        )

        self.assertResposta(resposta, 200)

        self.assertEqual(self.recarregar(a_aprovar).status, "APROVADO")
        self.assertEqual(self.recarregar(a_reprovar).status, "REPROVADO")
        self.assertEdicaoRecusada(a_aprovar)
        self.assertEdicaoRecusada(a_reprovar)

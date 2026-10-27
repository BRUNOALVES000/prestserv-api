from .base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    criar_avaliador,
    criar_colaborador_do_grupo,
    criar_usuario,
    url,
)


ORCAMENTO_NAO_ENCONTRADO = {
    "detail": "No Orcamento matches the given query."
}

# (método, nome da rota) de todas as rotas do orçamento que recebem o id.
ROTAS_COM_ID = [
    ("get", "orcamentos-detalhar-atualizar-rascunho"),
    ("patch", "orcamentos-detalhar-atualizar-rascunho"),
    ("get", "orcamentos-avaliacao-tecnica"),
    ("get", "orcamentos-historico"),
    ("get", "orcamentos-reatribuicoes-avaliador"),
    ("get", "orcamentos-pdf"),
    ("get", "orcamentos-previa-reativacao"),
    ("post", "orcamentos-concluir-definicao-tecnica"),
    ("post", "orcamentos-concluir-avaliacao-tecnica"),
    ("post", "orcamentos-reatribuir-avaliador"),
    ("post", "orcamentos-concluir-precificacao"),
    ("post", "orcamentos-registrar-envio"),
    ("post", "orcamentos-aprovar"),
    ("post", "orcamentos-reprovar"),
    ("post", "orcamentos-reativar"),
    ("post", "orcamentos-aprovar-reprovado"),
]

LEITURAS_COM_ID = [nome for metodo, nome in ROTAS_COM_ID if metodo == "get"]


class VisibilidadeOrcamentoTests(OrcamentoAPITestCase):
    """
    O técnico vê só os orçamentos em avaliação técnica em que é o avaliador
    responsável, e quem não vê um orçamento recebe 404 em todas as rotas com
    id. O técnico, o gestor e o atendente têm as permissões dos grupos reais.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.tecnico = criar_colaborador_do_grupo("Técnico do Grupo", "TECNICO")
        cls.outro_tecnico = criar_colaborador_do_grupo(
            "Outro Técnico do Grupo",
            "TECNICO"
        )
        cls.gestor = criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR")
        cls.atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )

    def requisitar(self, usuario, metodo, nome, orcamento_id):
        return getattr(self.como(usuario), metodo)(
            url(nome, orcamento_id),
            {},
            format="json"
        )

    def ids_da_lista(self, usuario):
        resposta = self.como(usuario).get(url("orcamentos-listar-criar"))

        self.assertResposta(resposta, 200)

        return [item["id"] for item in resposta.json()]

    def estado(self, orcamento_id):
        orcamento = self.recarregar(orcamento_id)

        return (
            orcamento.status,
            orcamento.avaliador_responsavel_id,
            orcamento.valor_total,
            orcamento.historico.count(),
            orcamento.reatribuicoes_avaliador.count(),
        )

    def em_avaliacao_com(self, avaliador):
        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id, avaliador=avaliador)
        return orcamento_id

    def avaliado_pelo_tecnico(self):
        orcamento_id = self.em_avaliacao_com(self.tecnico)
        self.concluir_avaliacao(orcamento_id)
        return orcamento_id

    def orcamentos_de_cada_situacao(self):
        return {
            "rascunho": self.criar_rascunho(),
            "em definição técnica": self.criar_em_definicao_tecnica(),
            "em avaliação com o técnico": self.em_avaliacao_com(self.tecnico),
            "em avaliação com outro avaliador": (
                self.criar_em_avaliacao_tecnica()
            ),
            "avaliado pelo técnico": self.avaliado_pelo_tecnico(),
            "a enviar": self.criar_a_enviar(),
        }

    def test_lista_do_tecnico_traz_so_o_orcamento_que_ele_avalia(self):
        orcamentos = self.orcamentos_de_cada_situacao()

        self.assertEqual(
            self.ids_da_lista(self.tecnico.usuario),
            [orcamentos["em avaliação com o técnico"]]
        )

    def test_gestor_atendente_e_superusuario_veem_todos(self):
        orcamentos = self.orcamentos_de_cada_situacao()

        for usuario in (
            self.gestor.usuario,
            self.atendente.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                self.assertEqual(
                    set(self.ids_da_lista(usuario)),
                    set(orcamentos.values())
                )

                for orcamento_id in orcamentos.values():
                    self.assertResposta(
                        self.requisitar(
                            usuario,
                            "get",
                            "orcamentos-detalhar-atualizar-rascunho",
                            orcamento_id
                        ),
                        200
                    )

    def test_tecnico_le_o_orcamento_que_avalia_ate_concluir_a_avaliacao(self):
        orcamento_id = self.em_avaliacao_com(self.tecnico)

        for nome in (
            "orcamentos-detalhar-atualizar-rascunho",
            "orcamentos-avaliacao-tecnica",
            "orcamentos-historico",
            "orcamentos-reatribuicoes-avaliador",
        ):
            with self.subTest(nome):
                self.assertResposta(
                    self.requisitar(
                        self.tecnico.usuario,
                        "get",
                        nome,
                        orcamento_id
                    ),
                    200
                )

        # Concluída a avaliação, o orçamento sai da avaliação técnica, e o
        # técnico deixa de vê-lo.
        self.concluir_avaliacao(orcamento_id)

        self.assertEqual(self.ids_da_lista(self.tecnico.usuario), [])
        self.assertResposta(
            self.requisitar(
                self.tecnico.usuario,
                "get",
                "orcamentos-detalhar-atualizar-rascunho",
                orcamento_id
            ),
            404,
            ORCAMENTO_NAO_ENCONTRADO
        )

    def test_fora_do_filtro_o_tecnico_recebe_404_em_todas_as_rotas(self):
        # A edição do rascunho exige change_orcamento, que o técnico não tem:
        # o 403 da permissão de model vem antes do filtro.
        for situacao, orcamento_id in (
            ("de outro avaliador", self.criar_em_avaliacao_tecnica()),
            ("já avaliado por ele", self.avaliado_pelo_tecnico()),
        ):
            antes = self.estado(orcamento_id)

            for metodo, nome in ROTAS_COM_ID:
                with self.subTest(situacao, rota=f"{metodo.upper()} {nome}"):
                    resposta = self.requisitar(
                        self.tecnico.usuario,
                        metodo,
                        nome,
                        orcamento_id
                    )

                    if metodo == "patch":
                        self.assertResposta(resposta, 403, {
                            "detail": MENSAGEM_SEM_PERMISSAO_MODEL
                        })
                    else:
                        self.assertResposta(
                            resposta,
                            404,
                            ORCAMENTO_NAO_ENCONTRADO
                        )

            self.assertEqual(self.estado(orcamento_id), antes)

    def test_sem_ver_todos_e_sem_colaborador_lista_vazia_e_404(self):
        # Mesmo com todas as outras permissões do orçamento, quem não vê o
        # orçamento recebe 404 em todas as rotas, antes das validações.
        usuario = criar_usuario(
            "sem.ver.todos@prestserv.test",
            permissoes=[
                "view_orcamento",
                "add_orcamento",
                "change_orcamento",
                "definir_tecnica_orcamento",
                "avaliar_orcamento",
                "reatribuir_avaliador_orcamento",
                "precificar_orcamento",
                "enviar_orcamento",
                "decidir_orcamento",
                "reativar_orcamento",
                "ver_valores_orcamento",
            ],
            ver_todos=False,
        )
        orcamento_id = self.criar_em_avaliacao_tecnica()
        antes = self.estado(orcamento_id)

        self.assertEqual(self.ids_da_lista(usuario), [])

        for metodo, nome in ROTAS_COM_ID:
            with self.subTest(f"{metodo.upper()} {nome}"):
                self.assertResposta(
                    self.requisitar(usuario, metodo, nome, orcamento_id),
                    404,
                    ORCAMENTO_NAO_ENCONTRADO
                )

        self.assertEqual(self.estado(orcamento_id), antes)

    def test_permissao_de_model_vem_antes_do_filtro(self):
        # Sem view_orcamento, as leituras dão 403, e não 404, no orçamento
        # que o avaliador vê e no que ele não vê.
        avaliador = criar_avaliador("Avaliador Sem Consulta")
        do_avaliador = self.em_avaliacao_com(avaliador)
        de_outro = self.criar_em_avaliacao_tecnica()

        self.assertResposta(
            self.como(avaliador.usuario).get(url("orcamentos-listar-criar")),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
        )

        for orcamento_id in (do_avaliador, de_outro):
            for nome in LEITURAS_COM_ID:
                with self.subTest(orcamento_id=orcamento_id, rota=nome):
                    self.assertResposta(
                        self.requisitar(
                            avaliador.usuario,
                            "get",
                            nome,
                            orcamento_id
                        ),
                        403,
                        {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
                    )

    def test_tecnico_substituido_na_reatribuicao_deixa_de_ver(self):
        orcamento_id = self.em_avaliacao_com(self.tecnico)
        self.assertEqual(
            self.ids_da_lista(self.tecnico.usuario),
            [orcamento_id]
        )

        self.assertResposta(
            self.como(self.usuario_reatribuicao).post(
                url("orcamentos-reatribuir-avaliador", orcamento_id),
                {
                    "avaliador_novo": self.outro_tecnico.id,
                    "motivo": "Troca de avaliador.",
                },
                format="json"
            ),
            200
        )

        # O substituído deixa de ver o orçamento, inclusive para concluir a
        # avaliação, e o novo avaliador passa a vê-lo.
        self.assertEqual(self.ids_da_lista(self.tecnico.usuario), [])

        for metodo, nome in (
            ("get", "orcamentos-detalhar-atualizar-rascunho"),
            ("post", "orcamentos-concluir-avaliacao-tecnica"),
        ):
            with self.subTest(nome):
                self.assertResposta(
                    self.requisitar(
                        self.tecnico.usuario,
                        metodo,
                        nome,
                        orcamento_id
                    ),
                    404,
                    ORCAMENTO_NAO_ENCONTRADO
                )

        self.assertEqual(
            self.ids_da_lista(self.outro_tecnico.usuario),
            [orcamento_id]
        )
        self.assertResposta(
            self.requisitar(
                self.outro_tecnico.usuario,
                "get",
                "orcamentos-detalhar-atualizar-rascunho",
                orcamento_id
            ),
            200
        )

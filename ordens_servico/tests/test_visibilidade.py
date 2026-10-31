from orcamentos.tests.base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    criar_colaborador_do_grupo,
    url,
)

from .base import (
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_usuario_ordem_servico,
)


# (método, nome da rota) de todas as rotas da OS que recebem o id.
ROTAS_COM_ID = [
    ("get", "ordens-servico-detalhar"),
    ("get", "ordens-servico-historico"),
    ("get", "ordens-servico-conclusao"),
    ("patch", "ordens-servico-conclusao"),
    ("post", "ordens-servico-definir"),
    ("post", "ordens-servico-redefinir"),
    ("post", "ordens-servico-iniciar"),
    ("post", "ordens-servico-pausar"),
    ("post", "ordens-servico-continuar"),
    ("post", "ordens-servico-concluir"),
    ("post", "ordens-servico-cancelar"),
]

LEITURAS_COM_ID = [nome for metodo, nome in ROTAS_COM_ID if metodo == "get"]


class VisibilidadeOrdemServicoTests(OrdemServicoTestCase):
    """
    O técnico vê só as ordens de serviço em que é o técnico responsável
    atual, fora da definição, e quem não vê uma OS recebe 404 em todas as
    rotas com id. O técnico, o gestor e o atendente têm as permissões dos
    grupos reais.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.tecnico_do_grupo = criar_colaborador_do_grupo(
            "Técnico do Grupo",
            "TECNICO"
        )
        cls.outro_tecnico_do_grupo = criar_colaborador_do_grupo(
            "Outro Técnico do Grupo",
            "TECNICO"
        )
        cls.gestor = criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR")
        cls.atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )

    def requisitar(self, usuario, metodo, nome, ordem_servico_id):
        return getattr(self.como(usuario), metodo)(
            url(nome, ordem_servico_id),
            {},
            format="json"
        )

    def ids_da_lista(self, usuario):
        resposta = self.como(usuario).get(url("ordens-servico-listar"))

        self.assertResposta(resposta, 200)

        return [item["id"] for item in resposta.json()]

    def ordens_servico_do_tecnico(self):
        """As OS do técnico do grupo, em cada status depois da definição."""
        tecnico = self.tecnico_do_grupo

        cancelada = self.ordem_servico_em(
            "AGUARDANDO_EXECUCAO",
            tecnico=tecnico
        )
        self.assertResposta(self.cancelar(cancelada.id), 200)

        return {
            "aguardando execução": self.ordem_servico_em(
                "AGUARDANDO_EXECUCAO",
                tecnico=tecnico
            ).id,
            "em execução": self.ordem_servico_em(
                "EM_EXECUCAO",
                tecnico=tecnico
            ).id,
            "pausada": self.ordem_servico_em("PAUSADA", tecnico=tecnico).id,
            "concluída": self.ordem_servico_em(
                "CONCLUIDA",
                tecnico=tecnico
            ).id,
            "cancelada": cancelada.id,
        }

    def ordens_servico_fora_do_tecnico(self):
        """As OS que o técnico do grupo não vê."""
        return {
            "em definição": self.ordem_servico_em("DEFINICAO").id,
            "cancelada na definição": self.ordem_servico_em("CANCELADA").id,
            "de outro técnico": self.ordem_servico_em(
                "AGUARDANDO_EXECUCAO"
            ).id,
        }

    def test_lista_do_tecnico_traz_so_as_dele_a_partir_de_aguardando_execucao(
        self
    ):
        dele = self.ordens_servico_do_tecnico()
        self.ordens_servico_fora_do_tecnico()

        self.assertEqual(
            set(self.ids_da_lista(self.tecnico_do_grupo.usuario)),
            set(dele.values())
        )

    def test_tecnico_le_as_dele_inclusive_concluidas_e_canceladas(self):
        for situacao, ordem_servico_id in (
            self.ordens_servico_do_tecnico().items()
        ):
            for nome in LEITURAS_COM_ID:
                with self.subTest(situacao, rota=nome):
                    self.assertResposta(
                        self.requisitar(
                            self.tecnico_do_grupo.usuario,
                            "get",
                            nome,
                            ordem_servico_id
                        ),
                        200
                    )

    def test_os_em_definicao_fica_fora_mesmo_com_o_tecnico_gravado(self):
        # Pela API, a definição grava o técnico e tira a OS da definição na
        # mesma ação. Mesmo com o técnico gravado direto no banco, a OS em
        # definição fica fora do que ele vê.
        ordem_servico = self.nova_ordem_servico(
            tecnico_responsavel=self.tecnico_do_grupo
        )
        self.assertEqual(ordem_servico.status, "DEFINICAO")

        self.assertEqual(self.ids_da_lista(self.tecnico_do_grupo.usuario), [])
        self.assertResposta(
            self.requisitar(
                self.tecnico_do_grupo.usuario,
                "get",
                "ordens-servico-detalhar",
                ordem_servico.id
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

    def test_fora_do_filtro_o_tecnico_recebe_404_em_todas_as_rotas(self):
        for situacao, ordem_servico_id in (
            self.ordens_servico_fora_do_tecnico().items()
        ):
            antes = self.estado(ordem_servico_id)

            for metodo, nome in ROTAS_COM_ID:
                with self.subTest(situacao, rota=f"{metodo.upper()} {nome}"):
                    self.assertResposta(
                        self.requisitar(
                            self.tecnico_do_grupo.usuario,
                            metodo,
                            nome,
                            ordem_servico_id
                        ),
                        404,
                        ORDEM_SERVICO_NAO_ENCONTRADA
                    )

            self.assertNaoMudou(ordem_servico_id, antes)

    def test_sem_ver_todas_e_sem_colaborador_lista_vazia_e_404(self):
        # Mesmo com todas as outras permissões da OS, quem não vê a OS recebe
        # 404 em todas as rotas, antes das validações.
        usuario = criar_usuario_ordem_servico(
            "sem.ver.todas@prestserv.test",
            permissoes=[
                "view_ordemservico",
                "definir_ordem_servico",
                "executar_ordem_servico",
                "cancelar_ordem_servico",
            ],
            ver_todos=False,
        )
        ordem_servico_id = self.ordem_servico_em("EM_EXECUCAO").id
        antes = self.estado(ordem_servico_id)

        self.assertEqual(self.ids_da_lista(usuario), [])

        for metodo, nome in ROTAS_COM_ID:
            with self.subTest(f"{metodo.upper()} {nome}"):
                self.assertResposta(
                    self.requisitar(usuario, metodo, nome, ordem_servico_id),
                    404,
                    ORDEM_SERVICO_NAO_ENCONTRADA
                )

        self.assertNaoMudou(ordem_servico_id, antes)

    def test_permissao_de_model_vem_antes_do_filtro(self):
        # O Rafael executa, mas não tem view_ordemservico: as leituras dão
        # 403, e não 404, na OS dele e na de outro técnico.
        do_rafael = self.ordem_servico_em("AGUARDANDO_EXECUCAO").id
        de_outro = self.ordem_servico_em(
            "AGUARDANDO_EXECUCAO",
            tecnico=self.tecnico_do_grupo
        ).id

        self.assertResposta(
            self.como(self.tecnico.usuario).get(url("ordens-servico-listar")),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
        )

        for ordem_servico_id in (do_rafael, de_outro):
            for nome in LEITURAS_COM_ID:
                with self.subTest(ordem_servico_id=ordem_servico_id, rota=nome):
                    self.assertResposta(
                        self.requisitar(
                            self.tecnico.usuario,
                            "get",
                            nome,
                            ordem_servico_id
                        ),
                        403,
                        {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
                    )

    def test_tecnico_substituido_na_redefinicao_deixa_de_ver(self):
        ordem_servico_id = self.ordem_servico_em(
            "AGUARDANDO_EXECUCAO",
            tecnico=self.tecnico_do_grupo
        ).id
        self.assertEqual(
            self.ids_da_lista(self.tecnico_do_grupo.usuario),
            [ordem_servico_id]
        )

        self.assertResposta(
            self.redefinir(ordem_servico_id, {
                "descricao": "Troca de técnico.",
                "tecnico_responsavel": self.outro_tecnico_do_grupo.id,
            }),
            200
        )

        # O substituído deixa de ver a OS, e o novo técnico passa a vê-la.
        self.assertEqual(self.ids_da_lista(self.tecnico_do_grupo.usuario), [])
        self.assertResposta(
            self.requisitar(
                self.tecnico_do_grupo.usuario,
                "get",
                "ordens-servico-detalhar",
                ordem_servico_id
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

        self.assertEqual(
            self.ids_da_lista(self.outro_tecnico_do_grupo.usuario),
            [ordem_servico_id]
        )
        self.assertResposta(
            self.requisitar(
                self.outro_tecnico_do_grupo.usuario,
                "get",
                "ordens-servico-detalhar",
                ordem_servico_id
            ),
            200
        )

    def test_tecnico_ve_o_numero_do_orcamento_de_origem_mas_nao_o_orcamento(
        self
    ):
        ordem_servico = self.ordem_servico_em(
            "AGUARDANDO_EXECUCAO",
            tecnico=self.tecnico_do_grupo
        )

        resposta = self.requisitar(
            self.tecnico_do_grupo.usuario,
            "get",
            "ordens-servico-detalhar",
            ordem_servico.id
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            resposta.json()["orcamento"],
            ordem_servico.orcamento_id
        )

        # O orçamento aprovado fica fora do que o técnico vê.
        self.assertResposta(
            self.requisitar(
                self.tecnico_do_grupo.usuario,
                "get",
                "orcamentos-detalhar-atualizar-rascunho",
                ordem_servico.orcamento_id
            ),
            404,
            {"detail": "No Orcamento matches the given query."}
        )

    def test_gestor_atendente_e_superusuario_veem_todas(self):
        todas = {
            *self.ordens_servico_do_tecnico().values(),
            *self.ordens_servico_fora_do_tecnico().values(),
        }

        for usuario in (
            self.gestor.usuario,
            self.atendente.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                self.assertEqual(set(self.ids_da_lista(usuario)), todas)

                for ordem_servico_id in todas:
                    self.assertResposta(
                        self.requisitar(
                            usuario,
                            "get",
                            "ordens-servico-detalhar",
                            ordem_servico_id
                        ),
                        200
                    )

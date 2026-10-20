from orcamentos.tests.base import MENSAGEM_SEM_PERMISSAO_MODEL, url

from .base import OrdemServicoTestCase


# (nome da rota, recebe {id})
ROTAS = [
    ("ordens-servico-listar", False),
    ("ordens-servico-detalhar", True),
    ("ordens-servico-historico", True),
]


class AcessoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.nova_ordem_servico()

    def requisitar(self, usuario, nome, pk=None):
        return self.como(usuario).get(url(nome, pk))

    def test_todas_as_rotas_exigem_autenticacao(self):
        for nome, com_id in ROTAS:
            with self.subTest(nome):
                resposta = self.requisitar(
                    None,
                    nome,
                    self.ordem_servico.id if com_id else None
                )

                self.assertResposta(resposta, 401, {
                    "detail": (
                        "As credenciais de autenticação "
                        "não foram fornecidas."
                    )
                })

    def test_sem_view_ordemservico_e_recusado_com_403(self):
        # Ver o orçamento ou registrar a decisão dele não dá acesso à OS.
        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta,
            self.usuario_decisao,
        ):
            for nome, com_id in ROTAS:
                with self.subTest(usuario=usuario.username, rota=nome):
                    resposta = self.requisitar(
                        usuario,
                        nome,
                        self.ordem_servico.id if com_id else None
                    )

                    self.assertResposta(resposta, 403, {
                        "detail": MENSAGEM_SEM_PERMISSAO_MODEL
                    })

    def test_view_ordemservico_basta_para_as_tres_rotas(self):
        for nome, com_id in ROTAS:
            with self.subTest(nome):
                resposta = self.requisitar(
                    self.usuario_consulta_ordem_servico,
                    nome,
                    self.ordem_servico.id if com_id else None
                )

                self.assertResposta(resposta, 200)

    def test_ordem_servico_inexistente_devolve_404(self):
        # O DRF repassa a mensagem do Http404 do get_object_or_404, em
        # inglês, como nas demais rotas da API.
        for nome, com_id in ROTAS:
            if not com_id:
                continue

            with self.subTest(nome):
                self.assertResposta(
                    self.requisitar(
                        self.usuario_consulta_ordem_servico,
                        nome,
                        999999
                    ),
                    404,
                    {"detail": "No OrdemServico matches the given query."}
                )

                # A permissão é checada antes da busca da OS.
                self.assertResposta(
                    self.requisitar(self.usuario_sem_permissao, nome, 999999),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
                )


# As ações só exigem login na view; a permissão própria de cada uma é
# conferida no serializer.
ACOES = [
    "ordens-servico-definir",
    "ordens-servico-redefinir",
    "ordens-servico-iniciar",
    "ordens-servico-pausar",
    "ordens-servico-continuar",
    "ordens-servico-cancelar",
]


class AcessoAcoesTests(OrdemServicoTestCase):
    def test_acoes_e_tecnicos_elegiveis_exigem_autenticacao(self):
        ordem_servico = self.nova_ordem_servico()
        anonimo = self.como(None)

        respostas = [
            (
                "ordens-servico-tecnicos-elegiveis",
                anonimo.get(url("ordens-servico-tecnicos-elegiveis")),
            ),
        ]
        respostas += [
            (
                nome,
                anonimo.post(url(nome, ordem_servico.id), {}, format="json"),
            )
            for nome in ACOES
        ]

        for nome, resposta in respostas:
            with self.subTest(nome):
                self.assertResposta(resposta, 401, {
                    "detail": (
                        "As credenciais de autenticação "
                        "não foram fornecidas."
                    )
                })

    def test_acao_em_ordem_servico_inexistente_devolve_404(self):
        # A OS é buscada antes da permissão própria, como nas ações do
        # orçamento.
        for nome in ACOES:
            for usuario in (
                self.usuario_definicao_ordem_servico,
                self.usuario_sem_permissao,
            ):
                with self.subTest(rota=nome, usuario=usuario.username):
                    self.assertResposta(
                        self.como(usuario).post(
                            url(nome, 999999),
                            {},
                            format="json"
                        ),
                        404,
                        {"detail": "No OrdemServico matches the given query."}
                    )

from colaboradores.models import Colaborador

from .base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    criar_avaliador,
    criar_colaborador,
    criar_colaborador_do_grupo,
    criar_usuario,
    url,
)


MENSAGEM_SEM_PERMISSAO_ESCOLHA = (
    "O usuário não possui permissão para escolher o avaliador do orçamento."
)

MENSAGEM_CARGO = (
    "A avaliação técnica deve ser atribuída a um Técnico ou Gestor."
)


class AvaliadoresElegiveisTests(OrcamentoAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        # Quem escolhe o avaliador, na definição técnica ou na reatribuição,
        # e lê os orçamentos.
        cls.usuario_escolha_definicao = criar_usuario(
            "escolha.definicao@prestserv.test",
            "Escolha na definição",
            ["view_orcamento", "definir_tecnica_orcamento"]
        )
        cls.usuario_escolha_reatribuicao = criar_usuario(
            "escolha.reatribuicao@prestserv.test",
            "Escolha na reatribuição",
            ["view_orcamento", "reatribuir_avaliador_orcamento"]
        )

    def listar_avaliadores(self, usuario=None):
        return self.como(
            usuario or self.usuario_escolha_definicao
        ).get(url("orcamentos-avaliadores-elegiveis"))

    def definir_avaliador(self, colaborador):
        # Num orçamento novo, em definição técnica.
        orcamento_id = self.criar_em_definicao_tecnica()

        return self.como(self.usuario_definicao).post(
            url("orcamentos-concluir-definicao-tecnica", orcamento_id),
            self.dados_definicao(orcamento_id, avaliador=colaborador),
            format="json"
        )

    def reatribuir_avaliador(self, colaborador):
        # Num orçamento novo, em avaliação técnica com outro avaliador: o novo
        # precisa ser diferente do atual, o que é conferido antes da
        # elegibilidade.
        atual = (
            self.colaborador_tecnico
            if colaborador.id == self.colaborador_gestor.id
            else self.colaborador_gestor
        )

        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id, avaliador=atual)

        return self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": colaborador.id,
                "motivo": "Troca de avaliador.",
            },
            format="json"
        )

    def test_campos_e_ordem_por_nome(self):
        bruno = criar_avaliador("Bruno Avaliador")
        daniela = criar_avaliador("Daniela Gestora", cargo="GESTOR")
        # O mesmo nome de uma fixture: o id desempata.
        outro_carlos = criar_avaliador("Carlos Técnico")

        resposta = self.listar_avaliadores()

        self.assertResposta(resposta, 200, [
            {
                "id": self.colaborador_gestor.id,
                "nome": "Ana Gestora",
                "cargo": "GESTOR",
            },
            {
                "id": bruno.id,
                "nome": "Bruno Avaliador",
                "cargo": "TECNICO",
            },
            {
                "id": self.colaborador_tecnico.id,
                "nome": "Carlos Técnico",
                "cargo": "TECNICO",
            },
            {
                "id": outro_carlos.id,
                "nome": "Carlos Técnico",
                "cargo": "TECNICO",
            },
            {
                "id": daniela.id,
                "nome": "Daniela Gestora",
                "cargo": "GESTOR",
            },
        ])

    def test_mesmo_conjunto_que_a_definicao_e_a_reatribuicao_aceitam(self):
        # Um colaborador de cada situação, além das fixtures, com a mensagem
        # que as duas ações dão a cada recusado. A permissão de avaliar
        # também pode vir do grupo de perfil.
        aceitos_pelo_grupo = [
            criar_colaborador_do_grupo("Técnico do Grupo", "TECNICO"),
            criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR"),
        ]
        recusados = [
            (
                criar_avaliador("Inativo", ativo=False),
                "O avaliador está inativo.",
            ),
            (
                criar_avaliador("Sem Acesso", acesso_sistema=False),
                "O avaliador não possui acesso ao sistema.",
            ),
            (
                criar_colaborador("Sem Usuário", "TECNICO"),
                "O avaliador não possui usuário vinculado.",
            ),
            (
                criar_avaliador("Usuário Inativo", usuario_ativo=False),
                "O usuário vinculado ao avaliador está inativo.",
            ),
            (
                criar_avaliador("Atendente", cargo="ATENDENTE"),
                MENSAGEM_CARGO,
            ),
            (
                criar_colaborador_do_grupo(
                    "Atendente do Grupo",
                    "ATENDENTE"
                ),
                MENSAGEM_CARGO,
            ),
            (
                criar_avaliador("Sem Permissão", com_permissao=False),
                "O avaliador não possui permissão para realizar "
                "avaliações de orçamento.",
            ),
        ]
        mensagens = {
            colaborador.id: mensagem
            for colaborador, mensagem in recusados
        }

        aceitos_definicao = set()
        aceitos_reatribuicao = set()

        for colaborador in Colaborador.objects.all():
            with self.subTest(colaborador.nome):
                resposta = self.definir_avaliador(colaborador)

                if resposta.status_code == 200:
                    aceitos_definicao.add(colaborador.id)

                else:
                    self.assertResposta(resposta, 400, {
                        "avaliador_responsavel": [
                            mensagens.get(colaborador.id)
                        ]
                    })

                resposta = self.reatribuir_avaliador(colaborador)

                if resposta.status_code == 200:
                    aceitos_reatribuicao.add(colaborador.id)

                else:
                    self.assertResposta(resposta, 400, {
                        "avaliador_novo": [mensagens.get(colaborador.id)]
                    })

        esperados = {
            self.colaborador_tecnico.id,
            self.colaborador_gestor.id,
            *(colaborador.id for colaborador in aceitos_pelo_grupo),
        }

        self.assertEqual(aceitos_definicao, esperados)
        self.assertEqual(aceitos_reatribuicao, esperados)

        resposta = self.listar_avaliadores()

        self.assertResposta(resposta, 200)
        self.assertEqual(
            {avaliador["id"] for avaliador in resposta.json()},
            esperados
        )

    def test_sem_view_orcamento_e_recusado_com_403(self):
        # A permissão de model vem antes: quem escolhe o avaliador, mas não lê
        # os orçamentos, também é recusado.
        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_definicao,
            self.usuario_reatribuicao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(self.listar_avaliadores(usuario), 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_MODEL
                })

    def test_sem_permissao_de_escolher_o_avaliador_e_recusado_com_403(self):
        # Ler os orçamentos, ou avaliá-los, não dá acesso à lista.
        for usuario in (
            self.usuario_consulta,
            self.usuario_avaliador,
            self.usuario_avaliador_gestor,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(self.listar_avaliadores(usuario), 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_ESCOLHA
                })

    def test_definir_ou_reatribuir_basta(self):
        # O superusuário, sem colaborador, recebe a lista e não aparece nela.
        esperado = [
            {
                "id": self.colaborador_gestor.id,
                "nome": "Ana Gestora",
                "cargo": "GESTOR",
            },
            {
                "id": self.colaborador_tecnico.id,
                "nome": "Carlos Técnico",
                "cargo": "TECNICO",
            },
        ]

        for usuario in (
            self.usuario_escolha_definicao,
            self.usuario_escolha_reatribuicao,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.listar_avaliadores(usuario),
                    200,
                    esperado
                )

    def test_perfis_dos_grupos(self):
        # Com os grupos reais, só o gestor escolhe o avaliador, e ele mesmo
        # aparece na lista.
        tecnico_do_grupo = criar_colaborador_do_grupo(
            "Técnico do Grupo",
            "TECNICO"
        )
        atendente_do_grupo = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )
        gestor_do_grupo = criar_colaborador_do_grupo(
            "Gestor do Grupo",
            "GESTOR"
        )

        for colaborador in (tecnico_do_grupo, atendente_do_grupo):
            with self.subTest(colaborador.nome):
                self.assertResposta(
                    self.listar_avaliadores(colaborador.usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_ESCOLHA}
                )

        resposta = self.listar_avaliadores(gestor_do_grupo.usuario)

        self.assertResposta(resposta, 200)
        self.assertEqual(
            [avaliador["id"] for avaliador in resposta.json()],
            [
                self.colaborador_gestor.id,
                self.colaborador_tecnico.id,
                gestor_do_grupo.id,
                tecnico_do_grupo.id,
            ]
        )

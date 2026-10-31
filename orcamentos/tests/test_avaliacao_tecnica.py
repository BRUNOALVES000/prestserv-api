from datetime import timedelta

from colaboradores.models import Colaborador

from ..models import ItemOrcamento, Orcamento
from .base import (
    CAMPOS_AVALIACAO_TECNICA,
    CAMPOS_ITEM_AVALIACAO_TECNICA,
    MENSAGEM_CLIENTE_INATIVO,
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    Usuario,
    criar_avaliador,
    criar_colaborador_do_grupo,
    hoje,
    permissoes_orcamento,
    url,
)


MENSAGEM_STATUS = "O orçamento não está na etapa de avaliação técnica."

MENSAGEM_SEM_PERMISSAO_AVALIACAO = (
    "O usuário não possui permissão para realizar avaliações de orçamento."
)

MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO = (
    "Somente o avaliador responsável pode concluir esta avaliação técnica."
)

MENSAGEM_NAO_RESPONSAVEL_TELA = (
    "Somente o avaliador responsável pode acessar esta avaliação técnica."
)

ORCAMENTO_NAO_ENCONTRADO = {
    "detail": "No Orcamento matches the given query."
}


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

    def test_quem_nao_e_o_avaliador_responsavel_nao_abre_a_tela(self):
        # Inclusive quem vê todos os orçamentos e o superusuário. O gestor e
        # o atendente veem a avaliação pelo detalhe do orçamento.
        orcamento_id = self.criar_em_avaliacao_tecnica()
        gestor = criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR")
        atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )

        for usuario in (
            gestor.usuario,
            atendente.usuario,
            self.superusuario,
            self.usuario_consulta,
            self.usuario_avaliador_gestor,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.ver(orcamento_id, usuario),
                    403,
                    {"detail": MENSAGEM_NAO_RESPONSAVEL_TELA}
                )

    def test_gestor_avaliador_de_si_mesmo_abre_a_tela(self):
        # Com o grupo real, o gestor escolhe a si mesmo como avaliador.
        gestor = criar_colaborador_do_grupo("Gestor Avaliador", "GESTOR")
        orcamento_id = self.criar_em_definicao_tecnica()
        self.assertResposta(
            self.como(gestor.usuario).post(
                url("orcamentos-concluir-definicao-tecnica", orcamento_id),
                self.dados_definicao(orcamento_id, avaliador=gestor),
                format="json"
            ),
            200
        )

        resposta = self.ver(orcamento_id, gestor.usuario)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["avaliador_responsavel"], gestor.id)
        self.assertEqual(
            resposta.json()["avaliador_responsavel_nome"],
            "Gestor Avaliador"
        )

    def test_avaliador_que_ve_todos_recebe_400_depois_de_concluir(self):
        # A Ana continua vendo o orçamento depois de concluir a avaliação,
        # mas a tela já não abre: o status vem antes do avaliador.
        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(
            orcamento_id,
            avaliador=self.colaborador_gestor
        )
        self.concluir_avaliacao(orcamento_id)

        self.assertResposta(
            self.ver(orcamento_id, self.usuario_avaliador_gestor),
            400,
            {"non_field_errors": [MENSAGEM_STATUS]}
        )

    def test_orcamento_sem_avaliador_e_recusado_sem_erro(self):
        # Pela API, o orçamento em avaliação técnica sempre tem avaliador.
        # Sem ele, ninguém é o avaliador responsável: 403, e não 500.
        orcamento_id = self.criar_em_avaliacao_tecnica()
        Orcamento.objects.filter(pk=orcamento_id).update(
            avaliador_responsavel=None
        )

        self.assertResposta(
            self.ver(orcamento_id, self.usuario_consulta),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL_TELA}
        )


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

    def em_avaliacao_com(self, avaliador):
        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id, avaliador=avaliador)
        return orcamento_id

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

    def test_perfis_dos_grupos_que_nao_avaliam_o_orcamento_recebem_403(self):
        # O atendente não pode avaliar. O gestor pode, mas não é o avaliador
        # deste orçamento. Nada é gravado, nem no histórico.
        atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )
        gestor = criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR")
        registros = self.recarregar(self.orcamento_id).historico.count()

        for usuario, mensagem in (
            (atendente.usuario, MENSAGEM_SEM_PERMISSAO_AVALIACAO),
            (gestor.usuario, MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO),
        ):
            with self.subTest(usuario.username):
                resposta = self.concluir(self.dados, usuario=usuario)

                self.assertResposta(resposta, 403, {"detail": mensagem})
                self.assertNaoAvancou()

        self.assertEqual(
            self.recarregar(self.orcamento_id).historico.count(),
            registros
        )

    def test_status_errado_vem_antes_da_permissao(self):
        atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )

        for situacao, orcamento_id in (
            ("em definição técnica", self.criar_em_definicao_tecnica()),
            ("em precificação", self.criar_em_precificacao()),
        ):
            status_antes = self.recarregar(orcamento_id).status

            for usuario in (self.usuario_sem_permissao, atendente.usuario):
                with self.subTest(situacao, usuario=usuario.username):
                    resposta = self.concluir(
                        self.dados_avaliacao(orcamento_id),
                        usuario=usuario,
                        orcamento_id=orcamento_id
                    )

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_STATUS]
                    })
                    self.assertEqual(
                        self.recarregar(orcamento_id).status,
                        status_antes
                    )

    def test_cliente_inativo_vem_antes_da_permissao(self):
        self.desativar_cliente()

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_avaliador_gestor,
        ):
            with self.subTest(usuario.username):
                resposta = self.concluir(self.dados, usuario=usuario)

                self.assertResposta(resposta, 400, {
                    "cliente": [MENSAGEM_CLIENTE_INATIVO]
                })
                self.assertNaoAvancou()

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        orcamento_id = self.criar_em_precificacao()

        resposta = self.concluir(
            {
                "itens": [
                    {
                        "id": self.item_id(
                            orcamento_id,
                            self.servico_avaliacao
                        ),
                        "parecer_tecnico": "   ",
                    },
                ]
            },
            usuario=self.usuario_sem_permissao,
            orcamento_id=orcamento_id
        )

        self.assertResposta(resposta, 400, {
            "itens": [
                {"parecer_tecnico": ["Este campo não pode estar em branco."]}
            ]
        })
        self.assertEqual(
            self.recarregar(orcamento_id).status,
            "PRECIFICACAO"
        )

    def test_permissao_e_avaliador_responsavel_vem_antes_das_regras_do_corpo(
        self
    ):
        # Com itens que a conclusão recusaria, quem não pode concluir recebe
        # o 403, e não o erro dos itens.
        casos = [
            ("sem os itens por avaliação", {"itens": []}),
            (
                "com um item fixo",
                {
                    "itens": [
                        *self.dados["itens"],
                        {"id": self.item_fixo_id, "parecer_tecnico": "Parecer"},
                    ]
                },
            ),
        ]

        for descricao, dados in casos:
            for usuario, mensagem in (
                (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_AVALIACAO),
                (
                    self.usuario_avaliador_gestor,
                    MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO
                ),
            ):
                with self.subTest(descricao, usuario=usuario.username):
                    resposta = self.concluir(dados, usuario=usuario)

                    self.assertResposta(resposta, 403, {"detail": mensagem})
                    self.assertNaoAvancou()

    def test_permissao_e_avaliador_responsavel_vem_antes_da_elegibilidade(
        self
    ):
        # Com o avaliador inelegível, quem não pode concluir recebe o 403, e
        # não a mensagem da elegibilidade.
        Colaborador.objects.filter(pk=self.colaborador_tecnico.pk).update(
            ativo=False
        )

        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_AVALIACAO),
            (self.usuario_avaliador_gestor, MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO),
        ):
            with self.subTest(usuario.username):
                resposta = self.concluir(self.dados, usuario=usuario)

                self.assertResposta(resposta, 403, {"detail": mensagem})
                self.assertNaoAvancou()

    def test_orcamento_sem_avaliador_e_recusado_sem_erro(self):
        # Pela API, o orçamento em avaliação técnica sempre tem avaliador.
        # Sem ele, ninguém é o avaliador responsável: quem vê o orçamento
        # recebe 403, e não 500, e o Carlos, que deixa de vê-lo, recebe 404.
        Orcamento.objects.filter(pk=self.orcamento_id).update(
            avaliador_responsavel=None
        )

        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_AVALIACAO),
            (self.usuario_avaliador_gestor, MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO),
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.concluir(self.dados, usuario=usuario),
                    403,
                    {"detail": mensagem}
                )

        self.assertResposta(
            self.concluir(self.dados),
            404,
            ORCAMENTO_NAO_ENCONTRADO
        )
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

    def test_avaliador_sem_acesso_ou_com_outro_cargo_e_recusado(self):
        # Como o avaliador inativado, o que perde esses requisitos continua
        # passando pela permissão e pela checagem do avaliador responsável,
        # e é a elegibilidade que o recusa.
        perdas = [
            (
                "sem acesso ao sistema",
                {"acesso_sistema": False},
                "O avaliador não possui acesso ao sistema.",
            ),
            (
                "cargo ATENDENTE",
                {"cargo": "ATENDENTE"},
                "A avaliação técnica deve ser atribuída "
                "a um Técnico ou Gestor.",
            ),
        ]

        for descricao, campos, mensagem in perdas:
            with self.subTest(descricao):
                avaliador = criar_avaliador(f"Avaliador {descricao}")
                orcamento_id = self.em_avaliacao_com(avaliador)
                Colaborador.objects.filter(pk=avaliador.pk).update(**campos)

                resposta = self.concluir(
                    self.dados_avaliacao(orcamento_id),
                    usuario=avaliador.usuario,
                    orcamento_id=orcamento_id
                )

                self.assertResposta(resposta, 400, {
                    "non_field_errors": [mensagem]
                })
                self.assertNaoAvancou(orcamento_id)

    def test_requisitos_barrados_antes_da_elegibilidade(self):
        # Sem usuário vinculado, ninguém é o avaliador responsável: quem vê
        # o orçamento e pode avaliar recebe 403, e o antigo usuário do
        # avaliador, que deixa de vê-lo, recebe 404. Com o usuário inativo ou
        # sem a permissão de avaliar, quem faz a requisição não tem a
        # permissão (403). Fora dos testes, o usuário inativo nem chega
        # aqui: a autenticação recusa a requisição.
        with self.subTest("sem usuário vinculado"):
            avaliador = criar_avaliador("Sem Usuário")
            orcamento_id = self.em_avaliacao_com(avaliador)
            usuario_antigo = avaliador.usuario
            Colaborador.objects.filter(pk=avaliador.pk).update(usuario=None)

            self.assertResposta(
                self.concluir(
                    self.dados_avaliacao(orcamento_id),
                    usuario=self.usuario_avaliador_gestor,
                    orcamento_id=orcamento_id
                ),
                403,
                {"detail": MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO}
            )
            self.assertResposta(
                self.concluir(
                    self.dados_avaliacao(orcamento_id),
                    usuario=usuario_antigo,
                    orcamento_id=orcamento_id
                ),
                404,
                ORCAMENTO_NAO_ENCONTRADO
            )
            self.assertNaoAvancou(orcamento_id)

        with self.subTest("usuário inativo"):
            avaliador = criar_avaliador("Usuário Inativo")
            orcamento_id = self.em_avaliacao_com(avaliador)
            Usuario.objects.filter(pk=avaliador.usuario_id).update(
                is_active=False
            )

            self.assertResposta(
                self.concluir(
                    self.dados_avaliacao(orcamento_id),
                    usuario=Usuario.objects.get(pk=avaliador.usuario_id),
                    orcamento_id=orcamento_id
                ),
                403,
                {"detail": MENSAGEM_SEM_PERMISSAO_AVALIACAO}
            )
            self.assertNaoAvancou(orcamento_id)

        with self.subTest("sem avaliar_orcamento"):
            avaliador = criar_avaliador("Sem Permissão")
            orcamento_id = self.em_avaliacao_com(avaliador)
            Usuario.objects.get(
                pk=avaliador.usuario_id
            ).user_permissions.remove(
                *permissoes_orcamento("avaliar_orcamento")
            )

            self.assertResposta(
                self.concluir(
                    self.dados_avaliacao(orcamento_id),
                    usuario=Usuario.objects.get(pk=avaliador.usuario_id),
                    orcamento_id=orcamento_id
                ),
                403,
                {"detail": MENSAGEM_SEM_PERMISSAO_AVALIACAO}
            )
            self.assertNaoAvancou(orcamento_id)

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

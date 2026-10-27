from datetime import timedelta

from colaboradores.models import Colaborador
from orcamentos.tests.base import Usuario, criar_colaborador, hoje

from ..models import ConclusaoOrdemServico, HistoricoOrdemServico, OrdemServico
from .base import (
    MENSAGEM_SEM_PERMISSAO_EXECUCAO,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_tecnico,
)


MENSAGEM_CARGO = (
    "A ordem de serviço deve ser atribuída a um Técnico ou Gestor."
)

MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO = (
    "Somente o técnico responsável pode preencher a Conclusão desta ordem "
    "de serviço."
)


def tecnicos_inelegiveis():
    """Um colaborador por requisito que falha, com a mensagem esperada."""
    return [
        (
            "inativo",
            criar_tecnico("Inativo", ativo=False),
            "O técnico está inativo.",
        ),
        (
            "sem acesso ao sistema",
            criar_tecnico("Sem Acesso", acesso_sistema=False),
            "O técnico não possui acesso ao sistema.",
        ),
        (
            "sem usuário",
            criar_colaborador("Sem Usuário", "TECNICO"),
            "O técnico não possui usuário vinculado.",
        ),
        (
            "usuário inativo",
            criar_tecnico("Usuário Inativo", usuario_ativo=False),
            "O usuário vinculado ao técnico está inativo.",
        ),
        (
            "cargo ATENDENTE",
            criar_tecnico("Atendente", cargo="ATENDENTE"),
            MENSAGEM_CARGO,
        ),
        (
            "sem executar_ordem_servico",
            criar_tecnico("Sem Permissão", com_permissao=False),
            "O técnico não possui permissão para executar "
            "ordens de serviço.",
        ),
    ]


class ElegibilidadeTecnicoTests(OrdemServicoTestCase):
    def test_tecnico_inelegivel_e_recusado_na_definicao(self):
        ordem_servico = self.nova_ordem_servico()
        antes = self.estado(ordem_servico.id)

        for descricao, tecnico, mensagem in tecnicos_inelegiveis():
            with self.subTest(descricao):
                resposta = self.definir(
                    ordem_servico.id,
                    self.dados_definicao_ordem_servico(tecnico=tecnico)
                )

                self.assertResposta(resposta, 400, {
                    "tecnico_responsavel": [mensagem]
                })
                self.assertNaoMudou(ordem_servico.id, antes)

    def test_tecnico_inelegivel_e_recusado_na_redefinicao(self):
        ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")
        antes = self.estado(ordem_servico.id)

        for descricao, tecnico, mensagem in tecnicos_inelegiveis():
            with self.subTest(descricao):
                resposta = self.redefinir(ordem_servico.id, {
                    "descricao": "Troca de técnico.",
                    "tecnico_responsavel": tecnico.id,
                })

                self.assertResposta(resposta, 400, {
                    "tecnico_responsavel": [mensagem]
                })
                self.assertNaoMudou(ordem_servico.id, antes)

    def test_tecnico_inexistente_recebe_mensagem_propria(self):
        # Sem "Pk inválido", inclusive para 0 e para um id grande demais
        # para o banco.
        em_definicao = self.nova_ordem_servico()
        aguardando = self.ordem_servico_em("AGUARDANDO_EXECUCAO")

        for tecnico_id in (999999, 0, 10 ** 30):
            respostas = [
                (
                    "definição",
                    self.definir(em_definicao.id, {
                        **self.dados_definicao_ordem_servico(),
                        "tecnico_responsavel": tecnico_id,
                    }),
                ),
                (
                    "redefinição",
                    self.redefinir(aguardando.id, {
                        "descricao": "Troca de técnico.",
                        "tecnico_responsavel": tecnico_id,
                    }),
                ),
            ]

            for acao, resposta in respostas:
                with self.subTest(acao, tecnico_id=tecnico_id):
                    self.assertResposta(resposta, 400, {
                        "tecnico_responsavel": [
                            "O técnico informado não foi encontrado."
                        ]
                    })

    def test_gestor_como_executor(self):
        em_definicao = self.nova_ordem_servico()
        aguardando = self.ordem_servico_em("AGUARDANDO_EXECUCAO")

        self.assertResposta(
            self.definir(
                em_definicao.id,
                self.dados_definicao_ordem_servico(tecnico=self.gestor_executor)
            ),
            200
        )
        self.assertResposta(
            self.redefinir(aguardando.id, {
                "descricao": "O gestor vai executar.",
                "tecnico_responsavel": self.gestor_executor.id,
            }),
            200
        )

        for ordem_servico in (em_definicao, aguardando):
            self.assertEqual(
                OrdemServico.objects.get(
                    pk=ordem_servico.pk
                ).tecnico_responsavel,
                self.gestor_executor
            )

    def test_primeiro_requisito_que_falha_define_a_mensagem(self):
        # A ordem é: ativo, acesso ao sistema, usuário vinculado, usuário
        # ativo, cargo e permissão.
        ordem_servico = self.nova_ordem_servico()

        casos = [
            (
                "inativo e sem acesso",
                criar_tecnico("A", ativo=False, acesso_sistema=False),
                "O técnico está inativo.",
            ),
            (
                "sem acesso e ATENDENTE",
                criar_tecnico("B", acesso_sistema=False, cargo="ATENDENTE"),
                "O técnico não possui acesso ao sistema.",
            ),
            (
                "sem usuário e ATENDENTE",
                criar_colaborador("C", "ATENDENTE"),
                "O técnico não possui usuário vinculado.",
            ),
            (
                "usuário inativo e sem permissão",
                criar_tecnico("D", usuario_ativo=False, com_permissao=False),
                "O usuário vinculado ao técnico está inativo.",
            ),
            (
                "ATENDENTE sem permissão",
                criar_tecnico("E", cargo="ATENDENTE", com_permissao=False),
                MENSAGEM_CARGO,
            ),
        ]

        for descricao, tecnico, mensagem in casos:
            with self.subTest(descricao):
                resposta = self.definir(
                    ordem_servico.id,
                    self.dados_definicao_ordem_servico(tecnico=tecnico)
                )

                self.assertResposta(resposta, 400, {
                    "tecnico_responsavel": [mensagem]
                })

    def test_tecnico_atual_que_perdeu_a_elegibilidade_precisa_ser_trocado(
        self
    ):
        # O técnico que fica depois da redefinição precisa estar elegível,
        # mesmo quando não é trocado.
        ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)
        antes = self.estado(ordem_servico.id)

        mudancas = [
            (
                "data",
                {
                    "data_prevista": (
                        hoje() + timedelta(days=5)
                    ).isoformat(),
                },
            ),
            ("prioridade", {"prioridade": "URGENTE"}),
            ("observações", {"observacoes_definicao": "Ligar antes."}),
        ]

        for descricao, mudanca in mudancas:
            with self.subTest(descricao):
                resposta = self.redefinir(ordem_servico.id, {
                    "descricao": "Ajuste da definição.",
                    **mudanca,
                })

                self.assertResposta(resposta, 400, {
                    "tecnico_responsavel": ["O técnico está inativo."]
                })
                self.assertNaoMudou(ordem_servico.id, antes)

        resposta = self.redefinir(ordem_servico.id, {
            "descricao": "Troca do técnico inativado.",
            "tecnico_responsavel": self.gestor_executor.id,
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(
            OrdemServico.objects.get(pk=ordem_servico.pk).tecnico_responsavel,
            self.gestor_executor
        )


class ElegibilidadeExecucaoTests(OrdemServicoTestCase):
    """
    Nas ações do próprio técnico, a elegibilidade dele é conferida de novo,
    depois da permissão e da checagem do técnico responsável.
    """

    def acoes(self):
        # (ação, status em que ela vale, atalho, mensagem do 403 para quem
        # não é o técnico responsável)
        return [
            (
                "iniciar",
                "AGUARDANDO_EXECUCAO",
                self.iniciar,
                "Somente o técnico responsável pode iniciar esta ordem de "
                "serviço.",
            ),
            (
                "pausar",
                "EM_EXECUCAO",
                self.pausar,
                "Somente o técnico responsável pode pausar esta ordem de "
                "serviço.",
            ),
            (
                "continuar",
                "PAUSADA",
                self.continuar,
                "Somente o técnico responsável pode retomar esta ordem de "
                "serviço.",
            ),
            (
                "salvar a Conclusão em execução",
                "EM_EXECUCAO",
                self.salvar_conclusao,
                MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO,
            ),
            (
                "salvar a Conclusão na pausa",
                "PAUSADA",
                self.salvar_conclusao,
                MENSAGEM_NAO_RESPONSAVEL_CONCLUSAO,
            ),
            (
                "concluir",
                "EM_EXECUCAO",
                self.concluir,
                "Somente o técnico responsável pode concluir esta ordem de "
                "serviço.",
            ),
        ]

    def test_tecnico_que_perdeu_a_elegibilidade_recebe_400_nas_acoes_dele(
        self
    ):
        # Os requisitos que o técnico pode perder e continuar passando pela
        # permissão: o colaborador inativo continua com os tokens já
        # emitidos, o acesso ao sistema retirado pelo admin não desativa o
        # usuário, e a troca de cargo mantém o usuário ativo.
        perdas = [
            ("inativo", {"ativo": False}, "O técnico está inativo."),
            (
                "sem acesso ao sistema",
                {"acesso_sistema": False},
                "O técnico não possui acesso ao sistema.",
            ),
            ("cargo ATENDENTE", {"cargo": "ATENDENTE"}, MENSAGEM_CARGO),
        ]

        for acao, status, executar, _ in self.acoes():
            for descricao, campos, mensagem in perdas:
                with self.subTest(acao, perda=descricao):
                    tecnico = criar_tecnico(f"Técnico {acao} {descricao}")
                    ordem_servico = self.ordem_servico_em(
                        status,
                        tecnico=tecnico
                    )
                    Colaborador.objects.filter(pk=tecnico.pk).update(
                        **campos
                    )
                    antes = self.estado(ordem_servico.id)

                    self.assertResposta(
                        executar(ordem_servico.id),
                        400,
                        {"tecnico_responsavel": [mensagem]}
                    )
                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_requisitos_barrados_antes_da_elegibilidade(self):
        # Sem usuário vinculado, ninguém é o técnico responsável: quem vê a
        # OS e pode executar recebe 403, e o antigo usuário do técnico, que
        # deixa de ver a OS, recebe 404. Com o usuário inativo ou sem a
        # permissão de execução, quem faz a requisição não tem a permissão
        # (403). Nos três casos, a recusa vem antes da elegibilidade. Fora
        # dos testes, o usuário inativo nem chega aqui: o login recusa a
        # requisição.
        for acao, status, executar, mensagem in self.acoes():
            with self.subTest(acao, perda="sem usuário vinculado"):
                tecnico = criar_tecnico(f"Sem Usuário {acao}")
                ordem_servico = self.ordem_servico_em(status, tecnico=tecnico)
                usuario_antigo = Usuario.objects.get(pk=tecnico.usuario_id)
                Colaborador.objects.filter(pk=tecnico.pk).update(usuario=None)
                antes = self.estado(ordem_servico.id)

                self.assertResposta(
                    executar(
                        ordem_servico.id,
                        usuario=self.gestor_executor.usuario
                    ),
                    403,
                    {"detail": mensagem}
                )
                self.assertResposta(
                    executar(ordem_servico.id, usuario=usuario_antigo),
                    404,
                    ORDEM_SERVICO_NAO_ENCONTRADA
                )
                self.assertNaoMudou(ordem_servico.id, antes)

            with self.subTest(acao, perda="usuário inativo"):
                tecnico = criar_tecnico(f"Usuário Inativo {acao}")
                ordem_servico = self.ordem_servico_em(status, tecnico=tecnico)
                Usuario.objects.filter(pk=tecnico.usuario_id).update(
                    is_active=False
                )
                antes = self.estado(ordem_servico.id)

                self.assertResposta(
                    executar(ordem_servico.id),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
                )
                self.assertNaoMudou(ordem_servico.id, antes)

            with self.subTest(acao, perda="sem executar_ordem_servico"):
                tecnico = criar_tecnico(f"Sem Permissão {acao}")
                ordem_servico = self.ordem_servico_em(status, tecnico=tecnico)
                Usuario.objects.get(
                    pk=tecnico.usuario_id
                ).user_permissions.clear()
                antes = self.estado(ordem_servico.id)

                self.assertResposta(
                    executar(ordem_servico.id),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
                )
                self.assertNaoMudou(ordem_servico.id, antes)

    def test_gestor_como_executor_nas_acoes_do_tecnico(self):
        ordem_servico = self.ordem_servico_em(
            "AGUARDANDO_EXECUCAO",
            tecnico=self.gestor_executor
        )

        for executar in (
            self.iniciar,
            self.pausar,
            self.continuar,
            self.salvar_conclusao,
            self.concluir,
        ):
            self.assertResposta(executar(ordem_servico.id), 200)

        # O salvamento da Conclusão não grava registro.
        self.assertEqual(
            [
                (registro.acao, registro.usuario)
                for registro in HistoricoOrdemServico.objects.filter(
                    ordem_servico=ordem_servico
                ).order_by("id")
            ],
            [
                ("DEFINICAO", self.usuario_definicao_ordem_servico),
                ("INICIO", self.gestor_executor.usuario),
                ("PAUSA", self.gestor_executor.usuario),
                ("RETOMADA", self.gestor_executor.usuario),
                ("CONCLUSAO", self.gestor_executor.usuario),
            ]
        )
        self.assertEqual(
            ConclusaoOrdemServico.objects.get(
                ordem_servico=ordem_servico
            ).atualizado_por,
            self.gestor_executor.usuario
        )

    def test_na_pausa_a_elegibilidade_vem_antes_da_regra_da_descricao(self):
        ordem_servico = self.ordem_servico_em("EM_EXECUCAO")
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)

        self.assertResposta(
            self.pausar(ordem_servico.id, {"motivo_pausa": "OUTRO"}),
            400,
            {"tecnico_responsavel": ["O técnico está inativo."]}
        )

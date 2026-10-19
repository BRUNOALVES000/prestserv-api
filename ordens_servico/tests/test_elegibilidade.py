from datetime import timedelta

from colaboradores.models import Colaborador
from orcamentos.tests.base import criar_colaborador, hoje

from ..models import OrdemServico
from .base import OrdemServicoTestCase, criar_tecnico


MENSAGEM_CARGO = (
    "A ordem de serviço deve ser atribuída a um Técnico ou Gestor."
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

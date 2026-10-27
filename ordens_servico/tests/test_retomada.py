from datetime import time, timedelta

from colaboradores.models import Colaborador
from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..models import HistoricoOrdemServico, OrdemServico
from .base import (
    MENSAGEM_SEM_PERMISSAO_EXECUCAO,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_tecnico,
)


MENSAGEM_STATUS = (
    "Somente ordens de serviço com status Pausada podem ser retomadas."
)

MENSAGEM_NAO_RESPONSAVEL = (
    "Somente o técnico responsável pode retomar esta ordem de serviço."
)


class ContinuarOrdemServicoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.ordem_servico_em("PAUSADA")

    def test_retoma_sem_alterar_a_data_do_primeiro_inicio(self):
        dia = hoje() + timedelta(days=1)
        inicio = instante_local(dia, time(8, 0))
        retomada = instante_local(dia, time(13, 0))
        ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")

        with relogio_em(inicio):
            self.assertResposta(self.iniciar(ordem_servico.id), 200)

        with relogio_em(instante_local(dia, time(10, 0))):
            self.assertResposta(self.pausar(ordem_servico.id), 200)

        with relogio_em(retomada):
            resposta = self.continuar(ordem_servico.id)

        self.assertResposta(resposta, 200, {
            "id": ordem_servico.id,
            "status": "EM_EXECUCAO",
            "detail": "Ordem de serviço retomada com sucesso.",
        })

        ordem_servico = OrdemServico.objects.get(pk=ordem_servico.pk)
        self.assertEqual(
            (ordem_servico.status, ordem_servico.iniciado_em),
            ("EM_EXECUCAO", inicio)
        )

        registro = HistoricoOrdemServico.objects.get(
            ordem_servico=ordem_servico,
            acao="RETOMADA"
        )
        self.assertEqual(
            (
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
                registro.registrado_em,
                registro.motivo_pausa,
                registro.descricao,
                registro.dados,
            ),
            (
                "PAUSADA",
                "EM_EXECUCAO",
                self.tecnico.usuario,
                retomada,
                "",
                "",
                {},
            )
        )

    def test_status_errado_vem_antes_da_permissao(self):
        for status in (
            "DEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "EM_EXECUCAO",
            "CONCLUIDA",
            "CANCELADA",
        ):
            ordem_servico = self.ordem_servico_em(status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.tecnico.usuario,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.continuar(
                        ordem_servico.id,
                        usuario=usuario
                    )

                    # Sem técnico, em definição ou cancelada antes da
                    # definição, a OS fica fora do que o técnico vê.
                    if (
                        usuario == self.tecnico.usuario
                        and ordem_servico.tecnico_responsavel_id is None
                    ):
                        self.assertResposta(
                            resposta,
                            404,
                            ORDEM_SERVICO_NAO_ENCONTRADA
                        )
                    else:
                        self.assertResposta(
                            resposta,
                            400,
                            {"non_field_errors": [MENSAGEM_STATUS]}
                        )

                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_sem_permissao_e_recusado_com_403(self):
        # Inclusive o gestor que só define as ordens de serviço: depois de
        # pausar, ele não retoma.
        antes = self.estado(self.ordem_servico.id)

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta_ordem_servico,
            self.usuario_definicao_ordem_servico,
            self.usuario_cancelamento_ordem_servico,
            self.usuario_decisao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.continuar(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_com_a_permissao_sem_ser_o_tecnico_responsavel_e_recusado(self):
        # Outro técnico nem vê a OS, que não está com ele, e recebe 404; o
        # 403 fica para quem a vê.
        antes = self.estado(self.ordem_servico.id)

        self.assertResposta(
            self.continuar(
                self.ordem_servico.id,
                usuario=criar_tecnico("Outro Técnico").usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertResposta(
            self.continuar(
                self.ordem_servico.id,
                usuario=self.gestor_executor.usuario
            ),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL}
        )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_depois_da_redefinicao_na_pausa_quem_retoma_e_o_novo_tecnico(
        self
    ):
        self.assertResposta(
            self.redefinir(self.ordem_servico.id, {
                "descricao": "Troca de técnico.",
                "tecnico_responsavel": self.gestor_executor.id,
            }),
            200
        )
        antes = self.estado(self.ordem_servico.id)

        # O técnico anterior deixa de ver a OS.
        self.assertResposta(
            self.continuar(
                self.ordem_servico.id,
                usuario=self.tecnico.usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

        self.assertResposta(self.continuar(self.ordem_servico.id), 200)
        self.assertEqual(
            HistoricoOrdemServico.objects.get(
                ordem_servico=self.ordem_servico,
                acao="RETOMADA"
            ).usuario,
            self.gestor_executor.usuario
        )

    def test_pausa_gestor_nao_responsavel_troca_de_tecnico_e_retomada_pelo_novo(
        self
    ):
        # O técnico fica indisponível em plena execução: um gestor que não é
        # o técnico responsável pausa, troca o técnico, e o novo técnico
        # retoma.
        ordem_servico = self.ordem_servico_em("EM_EXECUCAO")
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)

        self.assertResposta(
            self.pausar(
                ordem_servico.id,
                {
                    "motivo_pausa": "INDISPONIBILIDADE_TECNICO",
                    "descricao": "O técnico sofreu um acidente.",
                },
                usuario=self.usuario_definicao_ordem_servico
            ),
            200
        )
        self.assertResposta(
            self.redefinir(ordem_servico.id, {
                "descricao": "Troca do técnico afastado.",
                "tecnico_responsavel": self.gestor_executor.id,
            }),
            200
        )
        self.assertResposta(self.continuar(ordem_servico.id), 200)

        self.assertEqual(
            [
                (registro["acao"], registro["status_novo"], registro["usuario"])
                for registro in self.historico_ordem_servico(ordem_servico.id)
            ],
            [
                (
                    "DEFINICAO",
                    "AGUARDANDO_EXECUCAO",
                    self.usuario_definicao_ordem_servico.id,
                ),
                ("INICIO", "EM_EXECUCAO", self.tecnico.usuario.id),
                ("PAUSA", "PAUSADA", self.usuario_definicao_ordem_servico.id),
                (
                    "REDEFINICAO",
                    "PAUSADA",
                    self.usuario_definicao_ordem_servico.id,
                ),
                ("RETOMADA", "EM_EXECUCAO", self.gestor_executor.usuario.id),
            ]
        )

    def test_cliente_inativado_depois_da_aprovacao_nao_impede_a_execucao(
        self
    ):
        # A OS não confere o cliente: ela lê o snapshot do orçamento.
        ordem_servico = self.criar_ordem_servico_pela_aprovacao()
        self.assertResposta(self.definir(ordem_servico.id), 200)
        self.desativar_cliente()

        self.assertResposta(self.iniciar(ordem_servico.id), 200)
        self.assertResposta(self.pausar(ordem_servico.id), 200)
        self.assertResposta(self.continuar(ordem_servico.id), 200)

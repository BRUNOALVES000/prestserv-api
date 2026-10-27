from datetime import time, timedelta
from unittest import mock

from django.utils import timezone

from colaboradores.models import Colaborador
from orcamentos.tests.base import hoje, instante_local, relogio_em, url

from ..models import HistoricoOrdemServico, OrdemServico
from .base import (
    MENSAGEM_SEM_PERMISSAO_EXECUCAO,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_tecnico,
)


MENSAGEM_STATUS = (
    "Somente ordens de serviço com status Aguardando execução podem ser "
    "iniciadas."
)

MENSAGEM_NAO_RESPONSAVEL = (
    "Somente o técnico responsável pode iniciar esta ordem de serviço."
)


class IniciarOrdemServicoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")

    def test_inicia_e_registra_no_historico(self):
        instante = instante_local(hoje() + timedelta(days=1), time(8, 0))

        with relogio_em(instante):
            resposta = self.iniciar(self.ordem_servico.id)

        self.assertResposta(resposta, 200, {
            "id": self.ordem_servico.id,
            "status": "EM_EXECUCAO",
            "detail": "Ordem de serviço iniciada com sucesso.",
        })

        ordem_servico = OrdemServico.objects.get(pk=self.ordem_servico.pk)
        self.assertEqual(
            (ordem_servico.status, ordem_servico.iniciado_em),
            ("EM_EXECUCAO", instante)
        )

        registro = HistoricoOrdemServico.objects.get(
            ordem_servico=ordem_servico,
            acao="INICIO"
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
                "AGUARDANDO_EXECUCAO",
                "EM_EXECUCAO",
                self.tecnico.usuario,
                instante,
                "",
                "",
                {},
            )
        )

        detalhe = self.detalhar_ordem_servico(ordem_servico.id)
        self.assertEqual(
            detalhe["iniciado_em"],
            timezone.localtime(instante).isoformat()
        )
        self.assertTrue(detalhe["iniciado_em"].endswith("-03:00"))

    def test_inicia_antes_e_depois_da_data_prevista(self):
        # A data prevista é planejamento: não limita o início.
        data = hoje() + timedelta(days=2)

        for descricao, dia in (
            ("antes", data - timedelta(days=1)),
            ("no dia", data),
            ("depois", data + timedelta(days=3)),
        ):
            with self.subTest(descricao):
                ordem_servico = self.ordem_servico_em(
                    "AGUARDANDO_EXECUCAO",
                    data=data
                )

                with relogio_em(instante_local(dia)):
                    resposta = self.iniciar(ordem_servico.id)

                self.assertResposta(resposta, 200)

    def test_inicio_nao_troca_uma_data_de_inicio_ja_gravada(self):
        # Só o primeiro início grava a data. Pela API, o início acontece
        # uma vez só; a guarda mantém a data que a OS já tiver.
        iniciado_em = instante_local(hoje(), time(7, 0))
        OrdemServico.objects.filter(pk=self.ordem_servico.pk).update(
            iniciado_em=iniciado_em
        )

        with relogio_em(instante_local(hoje() + timedelta(days=1))):
            self.assertResposta(self.iniciar(self.ordem_servico.id), 200)

        self.assertEqual(
            OrdemServico.objects.get(pk=self.ordem_servico.pk).iniciado_em,
            iniciado_em
        )

    def test_status_errado_vem_antes_da_permissao(self):
        for status in (
            "DEFINICAO",
            "EM_EXECUCAO",
            "PAUSADA",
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
                    resposta = self.iniciar(ordem_servico.id, usuario=usuario)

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
        # Inclusive o gestor que só define as ordens de serviço.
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
                    self.iniciar(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_com_a_permissao_sem_ser_o_tecnico_responsavel_e_recusado(self):
        # A permissão de execução sozinha não basta. Outro técnico nem vê a
        # OS, que não está com ele, e recebe 404; o 403 fica para quem a vê.
        antes = self.estado(self.ordem_servico.id)

        self.assertResposta(
            self.iniciar(
                self.ordem_servico.id,
                usuario=criar_tecnico("Outro Técnico").usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertResposta(
            self.iniciar(
                self.ordem_servico.id,
                usuario=self.gestor_executor.usuario
            ),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL}
        )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_depois_da_redefinicao_quem_inicia_e_o_novo_tecnico(self):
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
            self.iniciar(self.ordem_servico.id, usuario=self.tecnico.usuario),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

        self.assertResposta(self.iniciar(self.ordem_servico.id), 200)
        self.assertEqual(
            HistoricoOrdemServico.objects.get(
                ordem_servico=self.ordem_servico,
                acao="INICIO"
            ).usuario,
            self.gestor_executor.usuario
        )

    def test_permissao_e_tecnico_responsavel_vem_antes_da_elegibilidade(self):
        # Com o técnico responsável inelegível, quem não pode iniciar recebe
        # o 403, e não a mensagem da elegibilidade.
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)
        antes = self.estado(self.ordem_servico.id)

        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_EXECUCAO),
            (self.gestor_executor.usuario, MENSAGEM_NAO_RESPONSAVEL),
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.iniciar(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": mensagem}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_ordem_servico_sem_tecnico_e_recusada_sem_erro(self):
        # Pela API, a OS aguardando execução sempre tem técnico. Sem ele,
        # ninguém é o técnico responsável: quem vê a OS e pode executar
        # recebe 403, e não 500. O técnico, que não a vê, recebe 404.
        ordem_servico = self.nova_ordem_servico(
            status="AGUARDANDO_EXECUCAO",
            data_prevista=hoje()
        )

        self.assertResposta(
            self.iniciar(
                ordem_servico.id,
                usuario=self.gestor_executor.usuario
            ),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL}
        )
        self.assertResposta(
            self.iniciar(ordem_servico.id, usuario=self.tecnico.usuario),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

    def test_falha_no_historico_desfaz_o_inicio(self):
        # O registro no histórico é a última escrita; uma falha nele desfaz
        # o status e a data de início.
        antes = self.estado(self.ordem_servico.id)
        api = self.como(self.tecnico.usuario)
        api.raise_request_exception = False

        with (
            mock.patch.object(
                HistoricoOrdemServico.objects,
                "create",
                side_effect=RuntimeError("falha simulada")
            ),
            self.assertLogs("django.request", "ERROR"),
        ):
            resposta = api.post(
                url("ordens-servico-iniciar", self.ordem_servico.id),
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNaoMudou(self.ordem_servico.id, antes)

from datetime import time, timedelta

from django.utils import timezone

from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..enums import AcaoHistoricoOrdemServicoEnum, StatusOrdemServicoEnum
from ..fluxo import registrar_transicao
from ..models import HistoricoOrdemServico
from .base import OrdemServicoTestCase


CAMPOS_HISTORICO = {
    "id",
    "acao",
    "status_anterior",
    "status_novo",
    "usuario",
    "usuario_nome",
    "registrado_em",
    "motivo_pausa",
    "descricao",
    "dados",
}


class LeituraHistoricoOrdemServicoTests(OrdemServicoTestCase):
    def test_campos_e_formato_da_criacao(self):
        instante = instante_local(hoje(), time(9, 30))

        with relogio_em(instante):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao()

        registro, = self.historico_ordem_servico(ordem_servico.id)

        self.assertEqual(set(registro), CAMPOS_HISTORICO)
        self.assertEqual(registro, {
            "id": HistoricoOrdemServico.objects.get(
                ordem_servico=ordem_servico
            ).id,
            "acao": "CRIACAO",
            "status_anterior": "",
            "status_novo": "DEFINICAO",
            "usuario": self.usuario_decisao.id,
            "usuario_nome": "Decisão",
            "registrado_em": timezone.localtime(instante).isoformat(),
            "motivo_pausa": "",
            "descricao": "",
            "dados": {},
        })
        self.assertTrue(registro["registrado_em"].endswith("-03:00"))

    def test_campos_proprios_e_dados_como_gravados(self):
        # Pela função central do fluxo, que grava o histórico de toda
        # mudança de status da OS.
        dia = hoje()
        data_anterior = dia + timedelta(days=1)
        data_nova = dia + timedelta(days=3)

        with relogio_em(instante_local(dia, time(9, 0))):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao()

        passos = [
            (
                time(10, 0),
                StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.DEFINICAO,
                {},
            ),
            (
                time(11, 0),
                StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.REDEFINICAO,
                {
                    "descricao": "Cliente pediu outra data",
                    "dados": {
                        "data_prevista_anterior": data_anterior,
                        "data_prevista_nova": data_nova,
                    },
                },
            ),
            (
                time(12, 0),
                StatusOrdemServicoEnum.EM_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.INICIO,
                {},
            ),
            (
                time(13, 0),
                StatusOrdemServicoEnum.PAUSADA,
                AcaoHistoricoOrdemServicoEnum.PAUSA,
                {
                    "motivo_pausa": "FALTA_MATERIAL",
                    "descricao": "Faltou disjuntor",
                },
            ),
        ]

        for hora, status_novo, acao, campos in passos:
            with relogio_em(instante_local(dia, hora)):
                registrar_transicao(
                    ordem_servico,
                    status_novo,
                    acao,
                    self.usuario_avaliador,
                    **campos
                )

        historico = self.historico_ordem_servico(ordem_servico.id)

        self.assertEqual(
            [
                (
                    registro["acao"],
                    registro["status_anterior"],
                    registro["status_novo"],
                )
                for registro in historico
            ],
            [
                ("CRIACAO", "", "DEFINICAO"),
                ("DEFINICAO", "DEFINICAO", "AGUARDANDO_EXECUCAO"),
                (
                    "REDEFINICAO",
                    "AGUARDANDO_EXECUCAO",
                    "AGUARDANDO_EXECUCAO",
                ),
                ("INICIO", "AGUARDANDO_EXECUCAO", "EM_EXECUCAO"),
                ("PAUSA", "EM_EXECUCAO", "PAUSADA"),
            ]
        )

        redefinicao, pausa = historico[2], historico[4]

        self.assertEqual(
            (
                redefinicao["motivo_pausa"],
                redefinicao["descricao"],
                redefinicao["dados"],
            ),
            (
                "",
                "Cliente pediu outra data",
                {
                    "data_prevista_anterior": data_anterior.isoformat(),
                    "data_prevista_nova": data_nova.isoformat(),
                },
            )
        )
        self.assertEqual(
            (
                pausa["motivo_pausa"],
                pausa["descricao"],
                pausa["dados"],
                pausa["usuario"],
                pausa["usuario_nome"],
            ),
            (
                "FALTA_MATERIAL",
                "Faltou disjuntor",
                {},
                self.usuario_avaliador.id,
                "Carlos Técnico",
            )
        )

    def test_ordem_cronologica_com_id_no_desempate(self):
        dia = hoje()

        with relogio_em(instante_local(dia, time(9, 0))):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao()

            # No mesmo instante da criação.
            registrar_transicao(
                ordem_servico,
                StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.DEFINICAO,
                self.usuario_decisao
            )

        # Gravado por último, mas com um horário anterior ao da criação.
        with relogio_em(instante_local(dia, time(8, 0))):
            registrar_transicao(
                ordem_servico,
                StatusOrdemServicoEnum.EM_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.INICIO,
                self.usuario_avaliador
            )

        historico = self.historico_ordem_servico(ordem_servico.id)

        self.assertEqual(
            [registro["acao"] for registro in historico],
            ["INICIO", "CRIACAO", "DEFINICAO"]
        )
        self.assertEqual(
            historico[1]["registrado_em"],
            historico[2]["registrado_em"]
        )
        self.assertLess(historico[1]["id"], historico[2]["id"])

    def test_nome_do_usuario(self):
        ordem_servico = self.nova_ordem_servico()

        casos = [
            ("nome do colaborador", self.usuario_avaliador, "Carlos Técnico"),
            ("first_name", self.usuario_decisao, "Decisão"),
            ("username", self.superusuario, "admin@prestserv.test"),
        ]

        for _, usuario, _ in casos:
            HistoricoOrdemServico.objects.create(
                ordem_servico=ordem_servico,
                status_novo="DEFINICAO",
                acao="CRIACAO",
                usuario=usuario
            )

        historico = self.historico_ordem_servico(ordem_servico.id)

        self.assertEqual(len(historico), len(casos))

        for (descricao, usuario, nome), registro in zip(casos, historico):
            with self.subTest(descricao):
                self.assertEqual(registro["usuario"], usuario.id)
                self.assertEqual(registro["usuario_nome"], nome)

    def test_so_registros_da_ordem_servico_pedida(self):
        primeira = self.criar_ordem_servico_pela_aprovacao()
        segunda = self.criar_ordem_servico_pela_aprovacao()

        registrar_transicao(
            segunda,
            StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.DEFINICAO,
            self.usuario_decisao
        )

        self.assertEqual(
            [
                registro["acao"]
                for registro in self.historico_ordem_servico(primeira.id)
            ],
            ["CRIACAO"]
        )
        self.assertEqual(
            [
                registro["acao"]
                for registro in self.historico_ordem_servico(segunda.id)
            ],
            ["CRIACAO", "DEFINICAO"]
        )

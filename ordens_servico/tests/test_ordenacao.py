from datetime import time, timedelta

from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..models import HistoricoOrdemServico, OrdemServico
from .base import OrdemServicoTestCase


class OrdemPadraoTests(OrdemServicoTestCase):
    """
    Ordem padrão: as em aberto antes das encerradas. As em aberto seguem
    a ordem de atendimento: urgentes primeiro, depois a data prevista (as
    sem data por último) e a ordem de criação. As encerradas vêm da mais
    recente para a mais antiga, pela data de conclusão ou de
    cancelamento.
    """

    def test_urgentes_primeiro_depois_data_prevista_e_criacao(self):
        dia = hoje()

        # (rótulo, prioridade, dias até a data prevista, hora da criação).
        # Os ids seguem esta lista, mas os horários não, para a ordem por
        # criação não se confundir com a ordem por id.
        casos = [
            ("normal amanhã, 9h", "NORMAL", 1, time(9, 0)),
            ("urgente em 5 dias", "URGENTE", 5, time(10, 0)),
            ("normal sem data", "NORMAL", None, time(8, 0)),
            ("urgente sem data", "URGENTE", None, time(7, 0)),
            ("urgente em 2 dias, 11h", "URGENTE", 2, time(11, 0)),
            ("normal amanhã, 7h", "NORMAL", 1, time(7, 0)),
            ("urgente em 2 dias, 6h", "URGENTE", 2, time(6, 0)),
        ]
        rotulos = {}

        for rotulo, prioridade, dias, hora in casos:
            with relogio_em(instante_local(dia, hora)):
                ordem_servico = self.nova_ordem_servico(
                    prioridade=prioridade,
                    data_prevista=(
                        dia + timedelta(days=dias)
                        if dias is not None
                        else None
                    )
                )

            rotulos[ordem_servico.id] = rotulo

        self.assertEqual(
            [
                rotulos[ordem_servico.id]
                for ordem_servico in OrdemServico.objects.all()
            ],
            [
                "urgente em 2 dias, 6h",
                "urgente em 2 dias, 11h",
                "urgente em 5 dias",
                "urgente sem data",
                "normal amanhã, 7h",
                "normal amanhã, 9h",
                "normal sem data",
            ]
        )

    def test_empate_completo_fica_na_ordem_do_id(self):
        data_prevista = hoje() + timedelta(days=1)

        with relogio_em(instante_local(hoje(), time(9, 0))):
            primeira, segunda = [
                self.nova_ordem_servico(
                    prioridade="URGENTE",
                    data_prevista=data_prevista
                )
                for _ in range(2)
            ]

        self.assertEqual(
            list(OrdemServico.objects.all()),
            [primeira, segunda]
        )
        # Na ordem inversa, o empate também se inverte, sem depender da
        # ordem em que o banco devolve as linhas.
        self.assertEqual(OrdemServico.objects.last(), segunda)

    def test_mesma_ordem_ao_ordenar_o_historico_pela_ordem_servico(self):
        normal = self.nova_ordem_servico()
        urgente = self.nova_ordem_servico(prioridade="URGENTE")

        for ordem_servico in (normal, urgente):
            HistoricoOrdemServico.objects.create(
                ordem_servico=ordem_servico,
                status_novo="DEFINICAO",
                acao="CRIACAO",
                usuario=self.usuario_decisao
            )

        self.assertEqual(
            [
                registro.ordem_servico_id
                for registro in HistoricoOrdemServico.objects.order_by(
                    "ordem_servico"
                )
            ],
            [urgente.id, normal.id]
        )

    def test_em_aberto_antes_das_encerradas(self):
        dia = hoje()
        ontem = dia - timedelta(days=1)

        # (rótulo, campos). Os ids seguem esta lista, mas as datas de
        # encerramento não, para a ordem das encerradas não se confundir
        # com a ordem de criação.
        casos = [
            (
                "cancelada ontem",
                {
                    "status": "CANCELADA",
                    "cancelado_em": instante_local(ontem, time(9, 0)),
                },
            ),
            (
                "concluída hoje, urgente com data",
                {
                    "status": "CONCLUIDA",
                    "prioridade": "URGENTE",
                    "data_prevista": ontem,
                    "concluido_em": instante_local(dia, time(9, 0)),
                },
            ),
            ("em definição, normal sem data", {}),
            (
                "concluída ontem",
                {
                    "status": "CONCLUIDA",
                    "concluido_em": instante_local(ontem, time(15, 0)),
                },
            ),
            ("pausada, urgente", {"status": "PAUSADA", "prioridade": "URGENTE"}),
        ]
        rotulos = {}

        for rotulo, campos in casos:
            ordem_servico = self.nova_ordem_servico(**campos)
            rotulos[ordem_servico.id] = rotulo

        # A encerrada urgente e com data vem depois até da aberta normal
        # sem data.
        self.assertEqual(
            [
                rotulos[ordem_servico.id]
                for ordem_servico in OrdemServico.objects.all()
            ],
            [
                "pausada, urgente",
                "em definição, normal sem data",
                "concluída hoje, urgente com data",
                "concluída ontem",
                "cancelada ontem",
            ]
        )

    def test_empate_no_encerramento_segue_a_ordem_de_atendimento(self):
        instante = instante_local(hoje(), time(18, 0))

        normal = self.nova_ordem_servico(
            status="CONCLUIDA",
            concluido_em=instante
        )
        urgente = self.nova_ordem_servico(
            status="CANCELADA",
            prioridade="URGENTE",
            cancelado_em=instante
        )

        self.assertEqual(
            list(OrdemServico.objects.all()),
            [urgente, normal]
        )

    def test_historico_ordenado_pela_ordem_servico_com_encerradas(self):
        dia = hoje()
        concluida = self.nova_ordem_servico(
            status="CONCLUIDA",
            prioridade="URGENTE",
            concluido_em=instante_local(dia, time(9, 0))
        )
        cancelada = self.nova_ordem_servico(
            status="CANCELADA",
            cancelado_em=instante_local(dia, time(10, 0))
        )
        aberta = self.nova_ordem_servico()

        for ordem_servico in (concluida, cancelada, aberta):
            HistoricoOrdemServico.objects.create(
                ordem_servico=ordem_servico,
                status_novo="DEFINICAO",
                acao="CRIACAO",
                usuario=self.usuario_decisao
            )

        self.assertEqual(
            [
                registro.ordem_servico_id
                for registro in HistoricoOrdemServico.objects.order_by(
                    "ordem_servico"
                )
            ],
            [aberta.id, cancelada.id, concluida.id]
        )

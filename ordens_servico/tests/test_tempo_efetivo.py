from datetime import time, timedelta

from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..models import OrdemServico
from .base import OrdemServicoTestCase


MINUTO = 60

HORA = 60 * MINUTO


class TempoEfetivoTests(OrdemServicoTestCase):
    """
    O tempo efetivo soma, pelo histórico, os períodos em execução. O relógio
    fica congelado em cada ação e na leitura do detalhe, sempre no dia
    seguinte, para as horas não dependerem de quando a suíte roda.
    """

    def setUp(self):
        self.dia = hoje() + timedelta(days=1)

    def relogio(self, hora):
        return relogio_em(instante_local(self.dia, hora))

    def aguardando(self):
        # Definida antes das ações do dia.
        with self.relogio(time(7, 0)):
            return self.ordem_servico_em("AGUARDANDO_EXECUCAO")

    def executar(self, ordem_servico, passos):
        # Cada passo é (hora, atalho da ação, argumentos do atalho).
        for hora, acao, argumentos in passos:
            with self.relogio(hora):
                self.assertResposta(
                    acao(ordem_servico.id, **argumentos),
                    200
                )

    def tempo(self, ordem_servico, hora):
        with self.relogio(hora):
            tempo = self.detalhar_ordem_servico(
                ordem_servico.id
            )["tempo_efetivo_segundos"]

        self.assertIsInstance(tempo, int)

        return tempo

    def test_sem_inicio_e_zero(self):
        em_definicao = self.nova_ordem_servico()
        aguardando = self.aguardando()
        cancelada_antes_do_inicio = self.aguardando()

        self.executar(cancelada_antes_do_inicio, [
            (time(8, 0), self.cancelar, {}),
        ])

        for descricao, ordem_servico in (
            ("em definição", em_definicao),
            ("aguardando execução", aguardando),
            ("cancelada antes de iniciar", cancelada_antes_do_inicio),
        ):
            with self.subTest(descricao):
                self.assertEqual(self.tempo(ordem_servico, time(18, 0)), 0)

    def test_em_execucao_conta_ate_a_leitura(self):
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(8, 0), self.iniciar, {}),
        ])

        self.assertEqual(self.tempo(ordem_servico, time(9, 30)), 90 * MINUTO)
        self.assertEqual(self.tempo(ordem_servico, time(10, 0)), 2 * HORA)

    def test_varias_pausas_inclusive_pelo_gestor_nao_responsavel(self):
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(8, 0), self.iniciar, {}),
            (time(10, 0), self.pausar, {}),
            (time(13, 0), self.continuar, {}),
            (
                time(14, 30),
                self.pausar,
                {
                    "dados": {
                        "motivo_pausa": "INDISPONIBILIDADE_TECNICO",
                        "descricao": "O técnico não atende o telefone.",
                    },
                    "usuario": self.usuario_definicao_ordem_servico,
                },
            ),
        ])

        # Das 8h às 10h e das 13h às 14h30, fixo durante a pausa.
        tempo_ate_a_pausa = 3 * HORA + 30 * MINUTO

        self.assertEqual(
            self.tempo(ordem_servico, time(14, 45)),
            tempo_ate_a_pausa
        )
        self.assertEqual(
            self.tempo(ordem_servico, time(23, 0)),
            tempo_ate_a_pausa
        )

        self.executar(ordem_servico, [
            (time(15, 0), self.continuar, {}),
        ])

        self.assertEqual(
            self.tempo(ordem_servico, time(16, 0)),
            tempo_ate_a_pausa + HORA
        )

    def test_cancelamento_fecha_o_periodo_em_execucao(self):
        em_execucao = self.aguardando()
        pausada = self.aguardando()

        self.executar(em_execucao, [
            (time(8, 0), self.iniciar, {}),
            (time(10, 0), self.cancelar, {}),
        ])
        self.executar(pausada, [
            (time(8, 0), self.iniciar, {}),
            (time(9, 0), self.pausar, {}),
            (time(12, 0), self.cancelar, {}),
        ])

        self.assertEqual(self.tempo(em_execucao, time(18, 0)), 2 * HORA)
        # Na pausa, o cancelamento não soma nada.
        self.assertEqual(self.tempo(pausada, time(18, 0)), 1 * HORA)

    def test_redefinicao_durante_a_pausa_nao_afeta_o_calculo(self):
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(8, 0), self.iniciar, {}),
            (time(9, 0), self.pausar, {}),
            (
                time(10, 0),
                self.redefinir,
                {
                    "dados": {
                        "descricao": "Troca de técnico.",
                        "tecnico_responsavel": self.gestor_executor.id,
                    },
                },
            ),
            # Quem retoma é o novo técnico.
            (time(11, 0), self.continuar, {}),
        ])

        self.assertEqual(self.tempo(ordem_servico, time(12, 0)), 2 * HORA)

    def test_conclusao_fecha_o_periodo_e_o_tempo_fica_fixo(self):
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(8, 0), self.iniciar, {}),
            (time(10, 0), self.pausar, {}),
            (time(13, 0), self.continuar, {}),
            # Salvar a Conclusão não abre nem fecha período.
            (time(13, 30), self.salvar_conclusao, {}),
            (time(14, 30), self.concluir, {}),
        ])

        # Das 8h às 10h e das 13h às 14h30, fixo depois da conclusão.
        tempo_ate_a_conclusao = 3 * HORA + 30 * MINUTO

        self.assertEqual(
            self.tempo(ordem_servico, time(15, 0)),
            tempo_ate_a_conclusao
        )
        self.assertEqual(
            self.tempo(ordem_servico, time(23, 0)),
            tempo_ate_a_conclusao
        )

    def test_segundos_inteiros_truncados(self):
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(8, 0), self.iniciar, {}),
        ])

        self.assertEqual(
            self.tempo(ordem_servico, time(8, 0, 59, 999999)),
            59
        )

    def test_periodo_aberto_nunca_fica_negativo(self):
        # Com o relógio do servidor antes do início, o período aberto conta
        # como zero.
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(8, 0), self.iniciar, {}),
        ])

        self.assertEqual(self.tempo(ordem_servico, time(7, 30)), 0)

    def test_vale_a_ordem_das_acoes_e_nao_a_do_relogio(self):
        # Se o relógio do servidor voltar entre o início e a pausa, a pausa
        # continua fechando o período, que conta como zero, em vez de o
        # início ficar aberto até a leitura.
        ordem_servico = self.aguardando()

        self.executar(ordem_servico, [
            (time(10, 0), self.iniciar, {}),
            (time(9, 59), self.pausar, {}),
        ])

        self.assertEqual(self.tempo(ordem_servico, time(18, 0)), 0)

    def test_com_o_historico_pre_carregado_nao_consulta_o_banco(self):
        concluida = self.aguardando()
        em_execucao = self.aguardando()
        relogio_voltou = self.aguardando()

        self.executar(concluida, [
            (time(8, 0), self.iniciar, {}),
            (time(10, 0), self.pausar, {}),
            (time(13, 0), self.continuar, {}),
            (time(13, 30), self.salvar_conclusao, {}),
            (time(14, 30), self.concluir, {}),
        ])
        self.executar(em_execucao, [
            (time(9, 0), self.iniciar, {}),
        ])
        self.executar(relogio_voltou, [
            (time(10, 0), self.iniciar, {}),
            (time(9, 59), self.pausar, {}),
        ])

        ordens_servico = list(
            OrdemServico.objects
            .filter(pk__in=[concluida.id, em_execucao.id, relogio_voltou.id])
            .prefetch_related("historico")
        )

        with self.relogio(time(12, 0)):
            with self.assertNumQueries(0):
                tempos = {
                    ordem_servico.id: ordem_servico.tempo_efetivo_execucao()
                    for ordem_servico in ordens_servico
                }

        # O mesmo resultado do cálculo sem o histórico pré-carregado.
        self.assertEqual(tempos, {
            concluida.id: timedelta(hours=3, minutes=30),
            em_execucao.id: timedelta(hours=3),
            relogio_voltou.id: timedelta(),
        })

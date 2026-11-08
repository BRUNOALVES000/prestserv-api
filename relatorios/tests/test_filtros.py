from datetime import date, time

from .base import MENSAGEM_DATA_INVALIDA, HOJE, RelatoriosTestCase


ROTA = "relatorios-orcamentos"


class FiltrosDoPeriodoTests(RelatoriosTestCase):
    """Os filtros comuns, pelo relatório de orçamentos."""

    def assertErro(self, parametros, corpo):
        self.assertResposta(
            self.pedir_relatorio(ROTA, **parametros),
            400,
            corpo
        )

    def test_data_em_outro_formato_e_recusada(self):
        self.assertErro(
            {"data_inicio": "01/11/2026", "data_fim": "2026-11-30"},
            {"data_inicio": [MENSAGEM_DATA_INVALIDA]}
        )

    def test_dia_que_nao_existe_e_recusado(self):
        self.assertErro(
            {"data_inicio": "2026-02-01", "data_fim": "2026-02-30"},
            {"data_fim": [MENSAGEM_DATA_INVALIDA]}
        )

    def test_erros_de_campo_vem_todos_juntos(self):
        self.assertErro(
            {
                "data_inicio": "ontem",
                "data_fim": "2026-13-01",
                "status": "CANCELADO",
            },
            {
                "data_inicio": [MENSAGEM_DATA_INVALIDA],
                "data_fim": [MENSAGEM_DATA_INVALIDA],
                "status": ["\"CANCELADO\" não é um escolha válida."],
            }
        )

    def test_so_a_data_inicial_e_recusada(self):
        self.assertErro(
            {"data_inicio": "2026-11-01"},
            {"data_fim": ["Informe também a data final do período."]}
        )

    def test_so_a_data_final_e_recusada(self):
        self.assertErro(
            {"data_fim": "2026-11-30"},
            {"data_inicio": ["Informe também a data inicial do período."]}
        )

    def test_data_inicial_depois_da_final_e_recusada(self):
        self.assertErro(
            {"data_inicio": "2026-11-30", "data_fim": "2026-11-01"},
            {"data_fim": ["A data final não pode ser anterior à data inicial."]}
        )

    def test_erro_do_periodo_so_aparece_com_os_campos_validos(self):
        # A data inválida e a falta da outra: só o erro do campo.
        self.assertErro(
            {"data_inicio": "01/11/2026"},
            {"data_inicio": [MENSAGEM_DATA_INVALIDA]}
        )

    def test_status_fora_da_lista_e_recusado(self):
        self.assertErro(
            {"status": "DEFINICAO_TECNICA"},
            {"status": ["\"DEFINICAO_TECNICA\" não é um escolha válida."]}
        )

    def test_parametro_vazio_vale_como_ausente(self):
        dados = self.relatorio(ROTA, data_inicio="", data_fim="", status="")

        self.assertEqual(
            dados["periodo"],
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
        )
        self.assertEqual(dados["filtros"], {"status": None})

    def test_parametro_desconhecido_e_ignorado(self):
        dados = self.relatorio(ROTA, cliente="3", ordenar="valor")

        self.assertEqual(
            dados["periodo"],
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
        )

    def test_resposta_ecoa_o_periodo_e_os_filtros_aplicados(self):
        dados = self.relatorio(
            ROTA,
            data_inicio="2026-10-01",
            data_fim="2026-10-15",
            status="APROVADO"
        )

        self.assertEqual(
            dados["periodo"],
            {"data_inicio": "2026-10-01", "data_fim": "2026-10-15"}
        )
        self.assertEqual(dados["filtros"], {"status": "APROVADO"})

    def test_periodo_de_um_dia_so_e_aceito(self):
        dados = self.relatorio(
            ROTA,
            data_inicio="2026-11-18",
            data_fim="2026-11-18"
        )

        self.assertEqual(
            dados["periodo"],
            {"data_inicio": "2026-11-18", "data_fim": "2026-11-18"}
        )


class PeriodoPadraoTests(RelatoriosTestCase):
    def test_sem_as_datas_vale_o_mes_atual(self):
        self.assertEqual(
            self.relatorio(ROTA, dia=HOJE)["periodo"],
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
        )

    def test_as_23_30_locais_do_ultimo_dia_do_mes_ainda_vale_esse_mes(self):
        # No UTC, já é 01/12.
        self.assertEqual(
            self.relatorio(
                ROTA,
                dia=date(2026, 11, 30),
                hora=time(23, 30)
            )["periodo"],
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
        )

    def test_em_fevereiro_o_periodo_vai_ate_o_ultimo_dia(self):
        self.assertEqual(
            self.relatorio(ROTA, dia=date(2027, 2, 10))["periodo"],
            {"data_inicio": "2027-02-01", "data_fim": "2027-02-28"}
        )

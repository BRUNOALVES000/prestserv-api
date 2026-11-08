from datetime import date, datetime, timezone as dt_timezone

from django.test import SimpleTestCase

from ..periodo import intervalo, mes_de, ultimos_meses


class PeriodoTests(SimpleTestCase):
    def test_intervalo_de_um_dia_vai_da_meia_noite_local_a_meia_noite_seguinte(
        self
    ):
        # No fuso da API (-03:00), a meia-noite local é 03:00 no UTC.
        inicio, fim = intervalo(date(2026, 10, 31), date(2026, 10, 31))

        self.assertEqual(
            inicio,
            datetime(2026, 10, 31, 3, 0, tzinfo=dt_timezone.utc)
        )
        self.assertEqual(
            fim,
            datetime(2026, 11, 1, 3, 0, tzinfo=dt_timezone.utc)
        )

    def test_intervalo_de_varios_dias_termina_antes_do_dia_seguinte_ao_fim(
        self
    ):
        inicio, fim = intervalo(date(2026, 11, 1), date(2026, 11, 30))

        self.assertEqual(
            inicio,
            datetime(2026, 11, 1, 3, 0, tzinfo=dt_timezone.utc)
        )
        self.assertEqual(
            fim,
            datetime(2026, 12, 1, 3, 0, tzinfo=dt_timezone.utc)
        )

    def test_mes_de_fevereiro(self):
        self.assertEqual(
            mes_de(date(2026, 2, 14)),
            (date(2026, 2, 1), date(2026, 2, 28))
        )
        # Ano bissexto.
        self.assertEqual(
            mes_de(date(2028, 2, 29)),
            (date(2028, 2, 1), date(2028, 2, 29))
        )

    def test_mes_de_dezembro(self):
        self.assertEqual(
            mes_de(date(2026, 12, 31)),
            (date(2026, 12, 1), date(2026, 12, 31))
        )

    def test_ultimos_meses_na_virada_do_ano(self):
        self.assertEqual(
            ultimos_meses(date(2027, 1, 15)),
            [
                (date(2026, 8, 1), date(2026, 8, 31)),
                (date(2026, 9, 1), date(2026, 9, 30)),
                (date(2026, 10, 1), date(2026, 10, 31)),
                (date(2026, 11, 1), date(2026, 11, 30)),
                (date(2026, 12, 1), date(2026, 12, 31)),
                (date(2027, 1, 1), date(2027, 1, 31)),
            ]
        )

    def test_ultimos_meses_com_outra_quantidade(self):
        self.assertEqual(
            ultimos_meses(date(2026, 3, 1), quantidade=2),
            [
                (date(2026, 2, 1), date(2026, 2, 28)),
                (date(2026, 3, 1), date(2026, 3, 31)),
            ]
        )

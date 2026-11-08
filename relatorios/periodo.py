import calendar
from datetime import date, datetime, time, timedelta

from django.utils import timezone


def mes_de(dia):
    """O primeiro e o último dia do mês do dia."""
    ultimo_dia = calendar.monthrange(dia.year, dia.month)[1]

    return (
        dia.replace(day=1),
        dia.replace(day=ultimo_dia),
    )


def inicio_do_dia(dia):
    # A meia-noite do dia no fuso da API, com fuso.
    return timezone.make_aware(
        datetime.combine(dia, time.min)
    )


def intervalo(data_inicio, data_fim):
    """
    O início e o fim, exclusivo, de um período de dias no fuso da API: de
    00:00 da data inicial até antes de 00:00 do dia seguinte à data final.
    Na consulta, campo >= início e campo < fim.
    """
    return (
        inicio_do_dia(data_inicio),
        inicio_do_dia(data_fim + timedelta(days=1)),
    )


def ultimos_meses(hoje, quantidade=6):
    """
    O primeiro e o último dia de cada um dos últimos meses, o atual
    incluído, do mais antigo ao atual.
    """
    meses = []
    ano = hoje.year
    mes = hoje.month

    for _ in range(quantidade):
        meses.append(mes_de(date(ano, mes, 1)))

        mes -= 1

        if mes == 0:
            mes = 12
            ano -= 1

    return list(reversed(meses))

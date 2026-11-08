"""
Consultas compartilhadas pelo Início e pelos relatórios, para a mesma
pergunta ter sempre o mesmo número. Cada função recebe um queryset já
restrito pelo filtro de visibilidade do usuário.
"""

from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Case, CharField, Count, F, Q, Sum, Value, When

from orcamentos.enums import StatusOrcamentoEnum

from .enums import StatusRelatorioOrcamentoEnum
from .periodo import intervalo


APROVADO = StatusOrcamentoEnum.APROVADO.value

REPROVADO = StatusOrcamentoEnum.REPROVADO.value

# Status em que a proposta pode vencer.
STATUS_QUE_VENCEM = (
    StatusOrcamentoEnum.A_ENVIAR.value,
    StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
)


def filtro_vencido(hoje):
    """
    O orçamento vencido: a enviar ou aguardando aprovação, com a validade
    anterior a hoje. No último dia da validade, ainda não está vencido.
    """
    return Q(
        status__in=STATUS_QUE_VENCEM,
        data_validade__lt=hoje,
    )


def anotar_situacao(queryset, hoje):
    """
    Anota a situação de cada orçamento: VENCIDO, se vencido; senão, o
    status. Cada orçamento tem uma situação só.
    """
    if "situacao" in queryset.query.annotations:
        return queryset

    return queryset.annotate(
        situacao=Case(
            When(
                filtro_vencido(hoje),
                then=Value(StatusRelatorioOrcamentoEnum.VENCIDO.value)
            ),
            default=F("status"),
            output_field=CharField(),
        )
    )


def contar_por_situacao(queryset, hoje, situacoes):
    """
    A quantidade de orçamentos em cada situação, na ordem dada, com as
    situações sem orçamento em zero.
    """
    contagens = dict(
        anotar_situacao(queryset, hoje)
        .order_by()
        .values("situacao")
        .annotate(quantidade=Count("id"))
        .values_list("situacao", "quantidade")
    )

    return [
        {
            "status": situacao,
            "quantidade": contagens.get(situacao, 0),
        }
        for situacao in situacoes
    ]


def calcular_taxa(aprovados, reprovados):
    """
    A taxa de aprovação, em porcentagem com 2 casas e arredondamento meio
    para cima, ou None sem nenhuma decisão.
    """
    decididos = aprovados + reprovados

    if decididos == 0:
        return None

    return (
        Decimal(aprovados) * 100 / Decimal(decididos)
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )


def resumir_decisoes(queryset):
    """
    Os aprovados, o valor aprovado, os reprovados e a taxa de aprovação de
    um conjunto já delimitado, pelo status atual.
    """
    dados = queryset.order_by().aggregate(
        aprovados=Count("id", filter=Q(status=APROVADO)),
        valor_aprovado=Sum("valor_total", filter=Q(status=APROVADO)),
        reprovados=Count("id", filter=Q(status=REPROVADO)),
    )

    return {
        "aprovados": dados["aprovados"],
        "valor_aprovado": dados["valor_aprovado"] or Decimal("0.00"),
        "reprovados": dados["reprovados"],
        "taxa_aprovacao": calcular_taxa(
            dados["aprovados"],
            dados["reprovados"]
        ),
    }


def contar_decisoes_por_mes(queryset, meses):
    """
    Os aprovados e os reprovados de cada mês, pela data da decisão, numa
    consulta só. Os meses são pares (primeiro dia, último dia).
    """
    contagens = {}

    for indice, (primeiro_dia, ultimo_dia) in enumerate(meses):
        inicio, fim = intervalo(primeiro_dia, ultimo_dia)

        no_mes = Q(decisao_em__gte=inicio, decisao_em__lt=fim)

        contagens[f"aprovados_{indice}"] = Count(
            "id",
            filter=no_mes & Q(status=APROVADO)
        )
        contagens[f"reprovados_{indice}"] = Count(
            "id",
            filter=no_mes & Q(status=REPROVADO)
        )

    dados = queryset.order_by().aggregate(**contagens)

    return [
        {
            "mes": primeiro_dia.strftime("%Y-%m"),
            "aprovados": dados[f"aprovados_{indice}"],
            "reprovados": dados[f"reprovados_{indice}"],
        }
        for indice, (primeiro_dia, _) in enumerate(meses)
    ]

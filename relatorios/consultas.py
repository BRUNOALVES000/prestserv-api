"""
Consultas compartilhadas pelo Início e pelos relatórios, para a mesma
pergunta ter sempre o mesmo número. Cada função recebe um queryset já
restrito pelo filtro de visibilidade do usuário.
"""

from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Case, CharField, Count, F, Q, Sum, Value, When

from orcamentos.enums import MotivoReprovacaoEnum, StatusOrcamentoEnum
from ordens_servico.enums import StatusOrdemServicoEnum

from .enums import StatusRelatorioOrcamentoEnum
from .periodo import intervalo


APROVADO = StatusOrcamentoEnum.APROVADO.value

REPROVADO = StatusOrcamentoEnum.REPROVADO.value

# Status em que a proposta pode vencer.
STATUS_QUE_VENCEM = (
    StatusOrcamentoEnum.A_ENVIAR.value,
    StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
)

# Status da ordem de serviço em aberto, na ordem do fluxo.
STATUS_OS_EM_ABERTO = (
    StatusOrdemServicoEnum.DEFINICAO.value,
    StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value,
    StatusOrdemServicoEnum.EM_EXECUCAO.value,
    StatusOrdemServicoEnum.PAUSADA.value,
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


def contar_motivos_reprovacao(queryset):
    """
    A quantidade de reprovados por motivo, com todos os motivos, na ordem
    do enum, e os sem reprovação em zero.
    """
    contagens = dict(
        queryset
        .filter(status=REPROVADO)
        .order_by()
        .values("motivo_reprovacao")
        .annotate(quantidade=Count("id"))
        .values_list("motivo_reprovacao", "quantidade")
    )

    return [
        {
            "motivo": motivo.value,
            "quantidade": contagens.get(motivo.value, 0),
        }
        for motivo in MotivoReprovacaoEnum
    ]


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


def filtro_atrasada(hoje):
    """
    A ordem de serviço atrasada: aguardando a execução, com a data prevista
    anterior a hoje. A data prevista é o dia agendado para começar o
    serviço: no próprio dia, ainda não está atrasada, e a OS já iniciada,
    em execução ou pausada, nunca está.
    """
    return Q(
        status=StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value,
        data_prevista__lt=hoje,
    )


def contar_ordens_servico_por_status(queryset, status):
    """
    A quantidade de ordens de serviço em cada status, na ordem dada, com os
    status sem ordem de serviço em zero.
    """
    contagens = dict(
        queryset
        .order_by()
        .values("status")
        .annotate(quantidade=Count("id"))
        .values_list("status", "quantidade")
    )

    return [
        {
            "status": valor,
            "quantidade": contagens.get(valor, 0),
        }
        for valor in status
    ]


def contar_atrasadas(queryset, hoje):
    return queryset.filter(filtro_atrasada(hoje)).count()


def esta_atrasada(ordem_servico, hoje):
    """A mesma regra do filtro_atrasada, para uma OS já carregada."""
    return (
        ordem_servico.status
        == StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value
        and ordem_servico.data_prevista is not None
        and ordem_servico.data_prevista < hoje
    )


def calcular_tempo_efetivo_segundos(ordem_servico):
    """
    O tempo efetivo em segundos inteiros, truncados, como no detalhe da
    OS. Em execução, conta até agora.
    """
    return int(
        ordem_servico.tempo_efetivo_execucao().total_seconds()
    )


def calcular_tempo_efetivo_se_iniciada(ordem_servico):
    """
    O tempo efetivo em segundos, ou None quando a OS nunca entrou em
    execução, para não se confundir com uma execução de zero segundo.
    """
    if ordem_servico.iniciado_em is None:
        return None

    return calcular_tempo_efetivo_segundos(ordem_servico)


def calcular_tempo_medio(ordens_servico):
    """
    A média do tempo efetivo, em segundos inteiros e truncados, das OS
    concluídas, ou None sem nenhuma concluída.
    """
    tempos = [
        calcular_tempo_efetivo_segundos(ordem_servico)
        for ordem_servico in ordens_servico
        if ordem_servico.status == StatusOrdemServicoEnum.CONCLUIDA.value
    ]

    if not tempos:
        return None

    return sum(tempos) // len(tempos)

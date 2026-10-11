from django.db import transaction

from .enums import (
    AcaoHistoricoOrcamentoEnum,
    StatusOrcamentoEnum,
)
from .models import HistoricoOrcamento


# Transições de status permitidas, no formato
# (origem, destino, ação): permissão de referência.
# A criação não tem origem (None). A permissão só documenta quem pode
# fazer cada transição; a checagem continua nos serializers.
TRANSICOES_PERMITIDAS = {
    # Criação: o orçamento nasce em rascunho ou, se já vier completo,
    # avança na mesma requisição.
    (
        None,
        StatusOrcamentoEnum.RASCUNHO,
        AcaoHistoricoOrcamentoEnum.CRIACAO,
    ): "orcamentos.add_orcamento",
    (
        None,
        StatusOrcamentoEnum.DEFINICAO_TECNICA,
        AcaoHistoricoOrcamentoEnum.CRIACAO,
    ): "orcamentos.add_orcamento",
    (
        None,
        StatusOrcamentoEnum.A_ENVIAR,
        AcaoHistoricoOrcamentoEnum.CRIACAO,
    ): "orcamentos.add_orcamento",

    # Edição que completa o rascunho.
    (
        StatusOrcamentoEnum.RASCUNHO,
        StatusOrcamentoEnum.DEFINICAO_TECNICA,
        AcaoHistoricoOrcamentoEnum.AVANCO,
    ): "orcamentos.change_orcamento",
    (
        StatusOrcamentoEnum.RASCUNHO,
        StatusOrcamentoEnum.A_ENVIAR,
        AcaoHistoricoOrcamentoEnum.AVANCO,
    ): "orcamentos.change_orcamento",

    # Definição técnica, reatribuição, avaliação e precificação.
    (
        StatusOrcamentoEnum.DEFINICAO_TECNICA,
        StatusOrcamentoEnum.AVALIACAO_TECNICA,
        AcaoHistoricoOrcamentoEnum.AVANCO,
    ): "orcamentos.definir_tecnica_orcamento",
    (
        StatusOrcamentoEnum.AVALIACAO_TECNICA,
        StatusOrcamentoEnum.AVALIACAO_TECNICA,
        AcaoHistoricoOrcamentoEnum.REATRIBUICAO_AVALIADOR,
    ): "orcamentos.reatribuir_avaliador_orcamento",
    # Além da permissão, só o avaliador responsável conclui.
    (
        StatusOrcamentoEnum.AVALIACAO_TECNICA,
        StatusOrcamentoEnum.PRECIFICACAO,
        AcaoHistoricoOrcamentoEnum.AVANCO,
    ): "orcamentos.avaliar_orcamento",
    (
        StatusOrcamentoEnum.PRECIFICACAO,
        StatusOrcamentoEnum.A_ENVIAR,
        AcaoHistoricoOrcamentoEnum.AVANCO,
    ): "orcamentos.precificar_orcamento",

    # Envio e decisão do cliente.
    (
        StatusOrcamentoEnum.A_ENVIAR,
        StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
        AcaoHistoricoOrcamentoEnum.ENVIO,
    ): "orcamentos.enviar_orcamento",
    (
        StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
        StatusOrcamentoEnum.APROVADO,
        AcaoHistoricoOrcamentoEnum.DECISAO,
    ): "orcamentos.decidir_orcamento",
    (
        StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
        StatusOrcamentoEnum.REPROVADO,
        AcaoHistoricoOrcamentoEnum.DECISAO,
    ): "orcamentos.decidir_orcamento",
}


class TransicaoNaoPermitida(Exception):
    """
    Transição de status fora do mapa.

    Indica erro de programação, não uma recusa de negócio: as validações
    dos serializers precisam barrar a operação antes de chegar aqui.
    """


@transaction.atomic
def registrar_transicao(
    orcamento,
    status_novo,
    acao,
    usuario,
    *,
    campos_alterados=(),
    motivo="",
    dados=None
):
    """
    Aplica o novo status e grava o registro no histórico, numa transação.

    Os campos em ``campos_alterados`` já devem estar preenchidos no
    objeto e são gravados no mesmo save do status. A função não checa
    permissão: só confere se a transição está no mapa.
    """
    if acao is AcaoHistoricoOrcamentoEnum.CRIACAO:
        status_anterior = None

    else:
        status_anterior = StatusOrcamentoEnum(
            orcamento.status
        )

    transicao = (
        status_anterior,
        status_novo,
        acao,
    )

    if transicao not in TRANSICOES_PERMITIDAS:
        origem = (
            status_anterior.value
            if status_anterior is not None
            else "-"
        )

        raise TransicaoNaoPermitida(
            f"Transição não permitida no orçamento #{orcamento.pk}: "
            f"{origem} -> {status_novo.value} ({acao.value})."
        )

    orcamento.status = status_novo.value

    orcamento.save(
        update_fields=[
            "status",
            *campos_alterados,
        ]
    )

    return HistoricoOrcamento.objects.create(
        orcamento=orcamento,
        status_anterior=(
            status_anterior.value
            if status_anterior is not None
            else ""
        ),
        status_novo=status_novo.value,
        acao=acao.value,
        usuario=usuario,
        motivo=motivo,
        dados=dados or {},
    )

from django.db import transaction

from .enums import (
    AcaoHistoricoOrdemServicoEnum,
    StatusOrdemServicoEnum,
)
from .models import (
    ConclusaoOrdemServico,
    HistoricoOrdemServico,
    OrdemServico,
)


# Transições de status permitidas, no formato
# (origem, destino, ação): permissão de referência.
# A criação não tem origem (None). A permissão só documenta quem pode
# fazer cada transição; a checagem fica nos serializers.
TRANSICOES_PERMITIDAS = {
    # Criação: a OS nasce na aprovação do orçamento, normal ou de
    # reprovado, com o usuário que aprovou.
    (
        None,
        StatusOrdemServicoEnum.DEFINICAO,
        AcaoHistoricoOrdemServicoEnum.CRIACAO,
    ): "orcamentos.decidir_orcamento",

    # Definição do técnico responsável, da data prevista e da
    # prioridade. A redefinição mantém o status.
    (
        StatusOrdemServicoEnum.DEFINICAO,
        StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
        AcaoHistoricoOrdemServicoEnum.DEFINICAO,
    ): "ordens_servico.definir_ordem_servico",
    (
        StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
        StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
        AcaoHistoricoOrdemServicoEnum.REDEFINICAO,
    ): "ordens_servico.definir_ordem_servico",
    (
        StatusOrdemServicoEnum.PAUSADA,
        StatusOrdemServicoEnum.PAUSADA,
        AcaoHistoricoOrdemServicoEnum.REDEFINICAO,
    ): "ordens_servico.definir_ordem_servico",

    # Execução. Além da permissão, só o técnico responsável inicia,
    # continua e conclui.
    (
        StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
        StatusOrdemServicoEnum.EM_EXECUCAO,
        AcaoHistoricoOrdemServicoEnum.INICIO,
    ): "ordens_servico.executar_ordem_servico",
    # Na pausa de exceção, quem não é o técnico responsável também pausa,
    # com definir_ordem_servico.
    (
        StatusOrdemServicoEnum.EM_EXECUCAO,
        StatusOrdemServicoEnum.PAUSADA,
        AcaoHistoricoOrdemServicoEnum.PAUSA,
    ): "ordens_servico.executar_ordem_servico",
    (
        StatusOrdemServicoEnum.PAUSADA,
        StatusOrdemServicoEnum.EM_EXECUCAO,
        AcaoHistoricoOrdemServicoEnum.RETOMADA,
    ): "ordens_servico.executar_ordem_servico",
    (
        StatusOrdemServicoEnum.EM_EXECUCAO,
        StatusOrdemServicoEnum.CONCLUIDA,
        AcaoHistoricoOrdemServicoEnum.CONCLUSAO,
    ): "ordens_servico.executar_ordem_servico",

    # Cancelamento, em qualquer status antes da conclusão. O orçamento
    # de origem continua aprovado.
    (
        StatusOrdemServicoEnum.DEFINICAO,
        StatusOrdemServicoEnum.CANCELADA,
        AcaoHistoricoOrdemServicoEnum.CANCELAMENTO,
    ): "ordens_servico.cancelar_ordem_servico",
    (
        StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
        StatusOrdemServicoEnum.CANCELADA,
        AcaoHistoricoOrdemServicoEnum.CANCELAMENTO,
    ): "ordens_servico.cancelar_ordem_servico",
    (
        StatusOrdemServicoEnum.EM_EXECUCAO,
        StatusOrdemServicoEnum.CANCELADA,
        AcaoHistoricoOrdemServicoEnum.CANCELAMENTO,
    ): "ordens_servico.cancelar_ordem_servico",
    (
        StatusOrdemServicoEnum.PAUSADA,
        StatusOrdemServicoEnum.CANCELADA,
        AcaoHistoricoOrdemServicoEnum.CANCELAMENTO,
    ): "ordens_servico.cancelar_ordem_servico",
}


class TransicaoNaoPermitida(Exception):
    """
    Transição de status fora do mapa.

    Indica erro de programação, não uma recusa de negócio: as validações
    dos serializers precisam barrar a operação antes de chegar aqui.
    """


@transaction.atomic
def registrar_transicao(
    ordem_servico,
    status_novo,
    acao,
    usuario,
    *,
    campos_alterados=(),
    motivo_pausa="",
    descricao="",
    dados=None
):
    """
    Aplica o novo status e grava o registro no histórico, numa transação.

    Os campos em ``campos_alterados`` já devem estar preenchidos no
    objeto e são gravados no mesmo save do status. A função não checa
    permissão: só confere se a transição está no mapa.
    """
    if acao is AcaoHistoricoOrdemServicoEnum.CRIACAO:
        status_anterior = None

    else:
        status_anterior = StatusOrdemServicoEnum(
            ordem_servico.status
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
            "Transição não permitida na ordem de serviço "
            f"#{ordem_servico.pk}: "
            f"{origem} -> {status_novo.value} ({acao.value})."
        )

    ordem_servico.status = status_novo.value

    ordem_servico.save(
        update_fields=[
            "status",
            *campos_alterados,
        ]
    )

    return HistoricoOrdemServico.objects.create(
        ordem_servico=ordem_servico,
        status_anterior=(
            status_anterior.value
            if status_anterior is not None
            else ""
        ),
        status_novo=status_novo.value,
        acao=acao.value,
        usuario=usuario,
        motivo_pausa=motivo_pausa,
        descricao=descricao,
        dados=dados or {},
    )


@transaction.atomic
def criar_ordem_servico(orcamento, usuario):
    """
    Cria a ordem de serviço de um orçamento que acabou de ser aprovado:
    a OS em DEFINICAO, a Conclusão vazia e o registro da criação no
    histórico, com o usuário que aprovou.

    Cada orçamento tem uma OS só; uma segunda criação falha no banco.
    """
    ordem_servico = OrdemServico.objects.create(
        orcamento=orcamento
    )

    ConclusaoOrdemServico.objects.create(
        ordem_servico=ordem_servico
    )

    registrar_transicao(
        ordem_servico,
        StatusOrdemServicoEnum.DEFINICAO,
        AcaoHistoricoOrdemServicoEnum.CRIACAO,
        usuario
    )

    return ordem_servico

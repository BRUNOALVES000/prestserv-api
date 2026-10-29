from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from .enums import (
    AcaoHistoricoOrcamentoEnum,
    AvisoReativacaoItemEnum,
    StatusOrcamentoEnum,
    TipoPrecoItemOrcamentoEnum,
)
from .models import HistoricoOrcamento


# Validade da proposta, em dias, contada da data da proposta.
DIAS_VALIDADE_ORCAMENTO = 10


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

    # Reativação de orçamento vencido: mantém o status ou, se algum
    # preço mudar, volta para A_ENVIAR para a proposta ser reenviada.
    # Se a renovação mantém algum preço que não vem do catálogo (item por
    # avaliação ou item com aviso), a confirmação exige também
    # orcamentos.precificar_orcamento.
    (
        StatusOrcamentoEnum.A_ENVIAR,
        StatusOrcamentoEnum.A_ENVIAR,
        AcaoHistoricoOrcamentoEnum.REATIVACAO,
    ): "orcamentos.reativar_orcamento",
    (
        StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
        StatusOrcamentoEnum.A_ENVIAR,
        AcaoHistoricoOrcamentoEnum.REATIVACAO,
    ): "orcamentos.reativar_orcamento",
    (
        StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
        StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
        AcaoHistoricoOrcamentoEnum.REATIVACAO,
    ): "orcamentos.reativar_orcamento",

    # Aprovação de orçamento reprovado, quando o cliente volta atrás. Se
    # a proposta venceu e algum preço mudou, o orçamento volta para
    # A_ENVIAR, como na reativação, para a proposta ser reenviada. Com a
    # proposta vencida, a renovação que mantém algum preço que não vem do
    # catálogo exige também orcamentos.precificar_orcamento.
    (
        StatusOrcamentoEnum.REPROVADO,
        StatusOrcamentoEnum.APROVADO,
        AcaoHistoricoOrcamentoEnum.APROVACAO_APOS_REPROVACAO,
    ): "orcamentos.decidir_orcamento",
    (
        StatusOrcamentoEnum.REPROVADO,
        StatusOrcamentoEnum.A_ENVIAR,
        AcaoHistoricoOrcamentoEnum.REATIVACAO,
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


@transaction.atomic
def registrar_aprovacao(
    orcamento,
    usuario,
    acao,
    *,
    campos_alterados=(),
    motivo="",
    dados=None
):
    """
    Rotina final de toda aprovação: grava a data e o usuário da decisão,
    registra a transição para APROVADO e cria a ordem de serviço do
    orçamento, numa transação. Se a criação da ordem de serviço falhar,
    a aprovação é desfeita.

    A aprovação normal e a aprovação de orçamento reprovado terminam
    aqui, para que o efeito da aprovação fique num lugar só.
    """
    # O import fica dentro da função para evitar import circular com o
    # app de ordens de serviço.
    from ordens_servico.fluxo import criar_ordem_servico

    orcamento.decisao_em = timezone.now()
    orcamento.decisao_registrada_por = usuario

    registro = registrar_transicao(
        orcamento,
        StatusOrcamentoEnum.APROVADO,
        acao,
        usuario,
        campos_alterados=[
            "decisao_em",
            "decisao_registrada_por",
            *campos_alterados,
        ],
        motivo=motivo,
        dados=dados
    )

    criar_ordem_servico(
        orcamento,
        usuario
    )

    return registro


def calcular_reativacao(orcamento, bloquear=False, renovar=True):
    """
    Calcula, sem gravar, os preços, o total e a validade da reativação.

    Os itens FIXO passam para o preço atual do catálogo, exceto quando o
    serviço está inativo, deixou de ser FIXO ou mudou de unidade: nesses
    casos, o item mantém o preço e recebe um aviso. Os itens AVALIACAO
    mantêm o valor da precificação. O tipo considerado é o do item, não
    o do catálogo. Com ``bloquear``, os itens e os serviços ficam
    bloqueados até o fim da transação.

    Sem ``renovar``, a proposta continua como está: o catálogo não é
    consultado, e os preços, o total e a validade não mudam.
    """
    itens = orcamento.itens.select_related("servico")

    if bloquear:
        itens = itens.select_for_update()

    itens_fixos = []
    itens_avaliacao = []
    valor_total_novo = Decimal("0.00")

    for item in itens:
        if item.tipo_preco == TipoPrecoItemOrcamentoEnum.FIXO.value:
            dados_item = _calcular_item_fixo(item, renovar)

            itens_fixos.append(dados_item)
            valor_total_novo += dados_item["subtotal_novo"]

            continue

        itens_avaliacao.append({
            "item": item,
            "id": item.id,
            "servico": item.servico_id,
            "nome_servico": item.nome_servico,
            "descricao_comercial": item.descricao_comercial,
            "unidade_medida": item.unidade_medida,
            "quantidade": item.quantidade,
            "preco_unitario": item.preco_unitario,
            "subtotal": item.subtotal,
        })

        valor_total_novo += item.subtotal

    if renovar:
        data_validade_nova = (
            timezone.localdate()
            + timedelta(days=DIAS_VALIDADE_ORCAMENTO)
        )

    else:
        valor_total_novo = orcamento.valor_total
        data_validade_nova = orcamento.data_validade

    return {
        "renovar": renovar,
        "itens_fixos": itens_fixos,
        "itens_avaliacao": itens_avaliacao,
        "precos_alterados": any(
            dados_item["preco_alterado"]
            for dados_item in itens_fixos
        ),
        "valor_total_atual": orcamento.valor_total,
        "valor_total_novo": valor_total_novo,
        "data_validade_atual": orcamento.data_validade,
        "data_validade_nova": data_validade_nova,
    }


def _calcular_item_fixo(item, renovar=True):
    # Sem renovação, o catálogo não é consultado e o preço fica o mesmo.
    servico = item.servico if renovar else None

    if servico is None:
        aviso = None

    elif not servico.ativo:
        aviso = AvisoReativacaoItemEnum.SERVICO_INATIVO

    elif (
        servico.tipo_preco != TipoPrecoItemOrcamentoEnum.FIXO.value
        or servico.preco is None
        or servico.unidade_medida != item.unidade_medida
    ):
        aviso = AvisoReativacaoItemEnum.SERVICO_INCOMPATIVEL

    else:
        aviso = None

    preco_novo = (
        item.preco_unitario
        if servico is None or aviso is not None
        else servico.preco
    )

    return {
        "item": item,
        "id": item.id,
        "servico": item.servico_id,
        "nome_servico": item.nome_servico,
        "unidade_medida": item.unidade_medida,
        "quantidade": item.quantidade,
        "preco_unitario_atual": item.preco_unitario,
        "preco_unitario_catalogo": (
            servico.preco
            if servico is not None
            else None
        ),
        "preco_unitario_novo": preco_novo,
        "subtotal_atual": item.subtotal,
        "subtotal_novo": _calcular_subtotal(
            item.quantidade,
            preco_novo
        ),
        "preco_alterado": preco_novo != item.preco_unitario,
        "aviso": aviso.value if aviso is not None else None,
    }


def _calcular_subtotal(quantidade, preco_unitario):
    # Mesmo arredondamento de ItemOrcamento.subtotal, para o total
    # continuar igual à soma dos itens.
    return (
        quantidade
        * preco_unitario
    ).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )


def status_apos_reativacao(orcamento, calculo):
    """
    Status depois da reativação: A_ENVIAR se algum preço mudou, porque a
    proposta precisa ser reenviada; senão, o status atual.
    """
    if calculo["precos_alterados"]:
        return StatusOrcamentoEnum.A_ENVIAR

    return StatusOrcamentoEnum(orcamento.status)


def renovacao_mantem_preco_sem_respaldo(calculo):
    """
    Se a renovação calculada mantém algum preço que não vem do catálogo:
    o de um item por avaliação, definido na precificação, ou o de um item
    FIXO mantido com aviso. Confirmar essa renovação vale como aprovação
    desses preços.

    Sem renovação, a proposta continua como está, e nenhum preço é
    confirmado.
    """
    if not calculo["renovar"]:
        return False

    return bool(calculo["itens_avaliacao"]) or any(
        dados_item["aviso"] is not None
        for dados_item in calculo["itens_fixos"]
    )


@transaction.atomic
def aplicar_reativacao(orcamento, calculo, usuario, motivo):
    """
    Grava a reativação calculada por ``calcular_reativacao``.

    Atualiza os preços alterados, regrava o total, a data da proposta
    (``concluido_em``) e a validade e registra a transição no histórico,
    com os valores anteriores e os novos. Se o orçamento volta de
    AGUARDANDO_APROVACAO para A_ENVIAR, os dados do envio anterior são
    limpos; eles continuam no registro do envio, no histórico.

    As validações ficam nos serializers. O cálculo deve ter sido feito
    na mesma transação, com o orçamento bloqueado.
    """
    status_anterior = StatusOrcamentoEnum(orcamento.status)
    status_novo = status_apos_reativacao(orcamento, calculo)

    campos_alterados, dados = _aplicar_valores_reativacao(
        orcamento,
        calculo
    )

    if (
        status_anterior is StatusOrcamentoEnum.AGUARDANDO_APROVACAO
        and status_novo is StatusOrcamentoEnum.A_ENVIAR
    ):
        campos_alterados += _limpar_envio(orcamento)

    return registrar_transicao(
        orcamento,
        status_novo,
        AcaoHistoricoOrcamentoEnum.REATIVACAO,
        usuario,
        campos_alterados=campos_alterados,
        motivo=motivo,
        dados=dados
    )


def _aplicar_valores_reativacao(orcamento, calculo):
    """
    Aplica os preços, o total, a data da proposta e a validade
    calculados.

    Os itens alterados são gravados aqui; os campos do orçamento só são
    preenchidos e ficam para o save da transição. Devolve esses campos e
    os dados do histórico, com os valores anteriores e os novos.
    """
    itens_atualizados = []
    itens_mantidos = []

    for dados_item in calculo["itens_fixos"]:
        item = dados_item["item"]

        if dados_item["preco_alterado"]:
            item.preco_unitario = dados_item["preco_unitario_novo"]

            item.save(
                update_fields=[
                    "preco_unitario",
                ]
            )

            itens_atualizados.append({
                "id": item.id,
                "servico": item.servico_id,
                "nome_servico": item.nome_servico,
                "preco_unitario_anterior": (
                    dados_item["preco_unitario_atual"]
                ),
                "preco_unitario_novo": (
                    dados_item["preco_unitario_novo"]
                ),
            })

        elif dados_item["aviso"] is not None:
            itens_mantidos.append({
                "id": item.id,
                "servico": item.servico_id,
                "nome_servico": item.nome_servico,
                "preco_unitario": item.preco_unitario,
                "aviso": dados_item["aviso"],
            })

    concluido_em_anterior = orcamento.concluido_em
    data_validade_anterior = orcamento.data_validade
    valor_total_anterior = orcamento.valor_total

    agora = timezone.now()

    orcamento.valor_total = calculo["valor_total_novo"]
    orcamento.concluido_em = agora
    orcamento.data_validade = (
        timezone.localdate(agora)
        + timedelta(days=DIAS_VALIDADE_ORCAMENTO)
    )

    campos_alterados = [
        "valor_total",
        "concluido_em",
        "data_validade",
    ]

    dados = {
        "concluido_em_anterior": _data_hora_local(
            concluido_em_anterior
        ),
        "concluido_em_novo": _data_hora_local(agora),
        "data_validade_anterior": data_validade_anterior,
        "data_validade_nova": orcamento.data_validade,
        "valor_total_anterior": valor_total_anterior,
        "valor_total_novo": orcamento.valor_total,
        "itens_atualizados": itens_atualizados,
        "itens_mantidos": itens_mantidos,
    }

    return campos_alterados, dados


def _limpar_envio(orcamento):
    # Os dados do envio continuam no registro do envio, no histórico.
    orcamento.forma_envio = ""
    orcamento.email_envio = ""
    orcamento.enviado_em = None
    orcamento.enviado_por = None

    return [
        "forma_envio",
        "email_envio",
        "enviado_em",
        "enviado_por",
    ]


def proposta_vencida(orcamento):
    """
    Se a data de hoje já passou da validade da proposta, em qualquer
    status. ``Orcamento.esta_vencido`` só considera A_ENVIAR e
    AGUARDANDO_APROVACAO; a aprovação de orçamento reprovado usa esta.
    """
    return timezone.localdate() > orcamento.data_validade


def calcular_aprovacao_de_reprovado(orcamento, bloquear=False):
    """
    Calcula, sem gravar, a aprovação de um orçamento reprovado.

    Com a proposta vencida, é o cálculo da reativação. Dentro da
    validade, a proposta continua valendo: o catálogo não é consultado,
    e os preços, o total e a validade ficam como estão.
    """
    return calcular_reativacao(
        orcamento,
        bloquear=bloquear,
        renovar=proposta_vencida(orcamento)
    )


def status_apos_aprovacao_de_reprovado(calculo):
    """
    Status depois da aprovação de um reprovado: A_ENVIAR se a proposta
    venceu e algum preço mudou, porque ela precisa ser reenviada; senão,
    APROVADO.
    """
    if calculo["precos_alterados"]:
        return StatusOrcamentoEnum.A_ENVIAR

    return StatusOrcamentoEnum.APROVADO


@transaction.atomic
def aplicar_aprovacao_de_reprovado(orcamento, calculo, usuario, motivo):
    """
    Grava a aprovação calculada por ``calcular_aprovacao_de_reprovado``.

    Dentro da validade, só a decisão muda. Com a proposta vencida, os
    preços, o total, a data da proposta e a validade são renovados como
    na reativação. Se algum preço mudou, o orçamento volta para
    A_ENVIAR, para a proposta ser reenviada, e os dados da decisão e do
    envio são limpos; eles continuam nos registros da decisão e do
    envio, no histórico. Senão, o orçamento é aprovado pela mesma rotina
    da aprovação normal.

    As validações ficam nos serializers. O cálculo deve ter sido feito
    na mesma transação, com o orçamento bloqueado.
    """
    if calculo["renovar"]:
        campos_alterados, dados = _aplicar_valores_reativacao(
            orcamento,
            calculo
        )

    else:
        campos_alterados, dados = [], {}

    orcamento.motivo_reprovacao = ""
    orcamento.descricao_motivo_reprovacao = ""

    campos_alterados += [
        "motivo_reprovacao",
        "descricao_motivo_reprovacao",
    ]

    if (
        status_apos_aprovacao_de_reprovado(calculo)
        is StatusOrcamentoEnum.A_ENVIAR
    ):
        orcamento.decisao_em = None
        orcamento.decisao_registrada_por = None

        campos_alterados += [
            "decisao_em",
            "decisao_registrada_por",
            *_limpar_envio(orcamento),
        ]

        return registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.A_ENVIAR,
            AcaoHistoricoOrcamentoEnum.REATIVACAO,
            usuario,
            campos_alterados=campos_alterados,
            motivo=motivo,
            dados=dados
        )

    return registrar_aprovacao(
        orcamento,
        usuario,
        AcaoHistoricoOrcamentoEnum.APROVACAO_APOS_REPROVACAO,
        campos_alterados=campos_alterados,
        motivo=motivo,
        dados=dados
    )


def _data_hora_local(valor):
    # Texto no fuso local, como as datas e horas das respostas da API.
    if valor is None:
        return None

    return timezone.localtime(valor).isoformat()

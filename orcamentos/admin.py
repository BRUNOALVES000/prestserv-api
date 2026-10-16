from django.contrib import admin

from .models import (
    HistoricoOrcamento,
    ItemOrcamento,
    Orcamento,
    ReatribuicaoAvaliadorOrcamento,
)


class ItemOrcamentoInline(
    admin.TabularInline
):
    model = ItemOrcamento

    extra = 0

    can_delete = False

    readonly_fields = (
        "servico",
        "nome_servico",
        "descricao_servico",
        "descricao_comercial",
        "tipo_preco",
        "unidade_medida",
        "quantidade",
        "preco_unitario",
        "parecer_tecnico",
        "descricao_valor_zero",
        "subtotal",
    )

    fields = (
        "servico",
        "nome_servico",
        "tipo_preco",
        "unidade_medida",
        "quantidade",
        "preco_unitario",
        "subtotal",
        "descricao_servico",
        "parecer_tecnico",
        "descricao_comercial",
        "descricao_valor_zero",
    )


@admin.register(Orcamento)
class OrcamentoAdmin(
    admin.ModelAdmin
):
    list_display = (
        "id",
        "cliente",
        "status",
        "valor_total",
        "criado_em",
        "concluido_em",
        "data_validade",
        "esta_vencido",
    )

    list_filter = (
        "status",
        "criado_em",
        "concluido_em",
        "data_validade",
    )

    search_fields = (
        "cliente__nome",
        "cliente_nome",
        "cliente_documento",
    )

    readonly_fields = (
        "status",

        "cliente_nome",
        "cliente_documento",
        "cliente_telefone",
        "cliente_email",

        "cep_execucao",
        "logradouro_execucao",
        "numero_execucao",
        "complemento_execucao",
        "bairro_execucao",
        "cidade_execucao",
        "estado_execucao",

        "avaliacao_realizada_por",
        "avaliacao_concluida_em",

        "valor_total",

        "criado_em",
        "concluido_em",
        "data_validade",

        "forma_envio",
        "enviado_em",
        "enviado_por",
        "email_envio",

        "decisao_em",
        "decisao_registrada_por",
        "motivo_reprovacao",
        "descricao_motivo_reprovacao",

        "esta_vencido",
    )

    inlines = [
        ItemOrcamentoInline
    ]


@admin.register(ReatribuicaoAvaliadorOrcamento)
class ReatribuicaoAvaliadorOrcamentoAdmin(
    admin.ModelAdmin
):
    list_display = (
        "id",
        "orcamento",
        "avaliador_anterior",
        "avaliador_novo",
        "alterado_por",
        "motivo",
        "data_anterior",
        "data_nova",
        "alterado_em",
    )

    list_filter = (
        "alterado_em",
    )

    search_fields = (
        "orcamento__id",
        "avaliador_anterior__nome",
        "avaliador_novo__nome",
    )

    readonly_fields = (
        "orcamento",
        "avaliador_anterior",
        "avaliador_novo",
        "alterado_por",
        "motivo",
        "data_anterior",
        "data_nova",
        "alterado_em",
    )


@admin.register(HistoricoOrcamento)
class HistoricoOrcamentoAdmin(
    admin.ModelAdmin
):
    list_display = (
        "id",
        "orcamento",
        "acao",
        "status_anterior",
        "status_novo",
        "usuario",
        "registrado_em",
    )

    list_filter = (
        "acao",
        "status_novo",
        "registrado_em",
    )

    search_fields = (
        "orcamento__id",
        "usuario__username",
        "usuario__first_name",
    )

    readonly_fields = (
        "orcamento",
        "status_anterior",
        "status_novo",
        "acao",
        "usuario",
        "registrado_em",
        "motivo",
        "dados",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

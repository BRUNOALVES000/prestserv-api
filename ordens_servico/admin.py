from django.contrib import admin

from .models import (
    ConclusaoOrdemServico,
    HistoricoOrdemServico,
    OrdemServico,
)


class ConclusaoOrdemServicoInline(
    admin.StackedInline
):
    model = ConclusaoOrdemServico

    extra = 0

    can_delete = False


@admin.register(OrdemServico)
class OrdemServicoAdmin(
    admin.ModelAdmin
):
    list_display = (
        "id",
        "orcamento",
        "status",
        "prioridade",
        "tecnico_responsavel",
        "data_prevista",
        "criado_em",
    )

    list_filter = (
        "status",
        "prioridade",
        "data_prevista",
        "criado_em",
    )

    search_fields = (
        "orcamento__id",
        "orcamento__cliente_nome",
        "tecnico_responsavel__nome",
    )

    inlines = [
        ConclusaoOrdemServicoInline
    ]

    # A OS só nasce da aprovação do orçamento e só muda pelas ações do
    # fluxo, que gravam o histórico. Também não há exclusão física.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(HistoricoOrdemServico)
class HistoricoOrdemServicoAdmin(
    admin.ModelAdmin
):
    list_display = (
        "id",
        "ordem_servico",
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
        "ordem_servico__id",
        "usuario__username",
        "usuario__first_name",
    )

    readonly_fields = (
        "ordem_servico",
        "status_anterior",
        "status_novo",
        "acao",
        "usuario",
        "registrado_em",
        "motivo_pausa",
        "descricao",
        "dados",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

from django.contrib import admin
from servicos.models import Servico


@admin.register(Servico)
class ServicoAdmin(admin.ModelAdmin):
    list_display = ('nome', 'descricao', 'tipo_preco', 'preco', 'unidade_medida', 'data_cadastro', 'ativo',)

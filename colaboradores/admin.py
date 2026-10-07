from django.contrib import admin
from colaboradores.models import Colaborador, EnderecoColaborador

class EnderecoColaboradorInline(admin.StackedInline):
    model = EnderecoColaborador
    extra = 1
    max_num = 1
    

@admin.register(Colaborador)
class ColaboradorAdmin(admin.ModelAdmin):
    list_display = ('nome', 'documento', 'email', 'telefone', 'cargo', 'data_cadastro', 'ativo',)

    list_filter = ('nome', 'cargo', 'ativo', 'acesso_sistema')

    search_fields = ('nome', 'documento', 'email')

    inlines = [EnderecoColaboradorInline]

from django.urls import path
from . import views


urlpatterns = [
    path('inicio/', views.InicioPainelView.as_view(), name='inicio-painel'),
    path('relatorios/orcamentos/', views.RelatorioOrcamentosView.as_view(), name='relatorios-orcamentos'),
    path('relatorios/orcamentos/pdf/', views.RelatorioOrcamentosPdfView.as_view(), name='relatorios-orcamentos-pdf'),
    path('relatorios/ordens-servico/', views.RelatorioOrdensServicoView.as_view(), name='relatorios-ordens-servico'),
    path('relatorios/ordens-servico/pdf/', views.RelatorioOrdensServicoPdfView.as_view(), name='relatorios-ordens-servico-pdf'),
    path('relatorios/servicos/', views.RelatorioServicosView.as_view(), name='relatorios-servicos'),
    path('relatorios/servicos/pdf/', views.RelatorioServicosPdfView.as_view(), name='relatorios-servicos-pdf'),
]

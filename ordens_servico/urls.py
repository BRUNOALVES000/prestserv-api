from django.urls import path
from . import views


urlpatterns = [
    path('ordens-servico/', views.OrdemServicoListarView.as_view(), name='ordens-servico-listar'),
    path('ordens-servico/tecnicos-elegiveis/', views.OrdemServicoTecnicosElegiveisView.as_view(), name='ordens-servico-tecnicos-elegiveis'),
    path('ordens-servico/<int:pk>/', views.OrdemServicoDetalharView.as_view(), name='ordens-servico-detalhar'),
    path('ordens-servico/<int:pk>/historico/', views.OrdemServicoHistoricoView.as_view(), name='ordens-servico-historico'),
    path('ordens-servico/<int:pk>/definir/', views.OrdemServicoDefinirView.as_view(), name='ordens-servico-definir'),
    path('ordens-servico/<int:pk>/redefinir/', views.OrdemServicoRedefinirView.as_view(), name='ordens-servico-redefinir'),
    path('ordens-servico/<int:pk>/iniciar/', views.OrdemServicoIniciarView.as_view(), name='ordens-servico-iniciar'),
    path('ordens-servico/<int:pk>/pausar/', views.OrdemServicoPausarView.as_view(), name='ordens-servico-pausar'),
    path('ordens-servico/<int:pk>/continuar/', views.OrdemServicoContinuarView.as_view(), name='ordens-servico-continuar'),
    path('ordens-servico/<int:pk>/conclusao/', views.OrdemServicoConclusaoView.as_view(), name='ordens-servico-conclusao'),
    path('ordens-servico/<int:pk>/concluir/', views.OrdemServicoConcluirView.as_view(), name='ordens-servico-concluir'),
    path('ordens-servico/<int:pk>/cancelar/', views.OrdemServicoCancelarView.as_view(), name='ordens-servico-cancelar'),
]

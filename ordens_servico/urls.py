from django.urls import path
from . import views


urlpatterns = [
    path('ordens-servico/', views.OrdemServicoListarView.as_view(), name='ordens-servico-listar'),
    path('ordens-servico/<int:pk>/', views.OrdemServicoDetalharView.as_view(), name='ordens-servico-detalhar'),
    path('ordens-servico/<int:pk>/historico/', views.OrdemServicoHistoricoView.as_view(), name='ordens-servico-historico'),
]

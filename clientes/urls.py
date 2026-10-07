from django.urls import path
from . import views

urlpatterns = [
    path('clientes/', views.ClienteListarCriarView.as_view(), name='clientes-listar-criar'),
    path('clientes/<int:pk>/', views.ClienteDetalharAtualizarView.as_view(), name='clientes-detalhar-atualizar'),
]

from django.urls import path
from . import views

urlpatterns = [
    path('servicos/', views.ServicoListarCriarView.as_view(), name='servicos-listar-criar'),
    path('servicos/<int:pk>/', views.ServicoDetalharAtualizarView.as_view(), name='servicos-detalhar-atualizar'),
]

from django.urls import path
from . import views

urlpatterns = [
    path('colaboradores/', views.ColaboradorListarCriarView.as_view(), name='colaboradores-listar-criar'),
    path('colaboradores/me/', views.ColaboradorMeuPerfilView.as_view(), name='colaboradores-meu-perfil'),
    path('colaboradores/<int:pk>/', views.ColaboradorDetalharAtualizarView.as_view(), name='colaboradores-detalhar-atualizar'),
    path('colaboradores/<int:pk>/reenviar-credenciais/', views.ColaboradorReenviarCredenciaisView.as_view(), name='colaboradores-reenviar-credenciais'),
]

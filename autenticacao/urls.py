from django.urls import path
from rest_framework_simplejwt.views import TokenVerifyView
from .views import GerarTokenView, RedefinirSenhaPendenteView, RenovarTokenView

urlpatterns = [
    path('autenticacao/token/', GerarTokenView.as_view(), name='gerar_token'),
    path('autenticacao/token/refresh/', RenovarTokenView.as_view(), name='renovar_token'),
    path('autenticacao/token/verify/', TokenVerifyView.as_view(), name='verificar_token'),
    path('autenticacao/redefinir-senha-pendente/', RedefinirSenhaPendenteView.as_view(), name='redefinir_senha_pendente'),
]

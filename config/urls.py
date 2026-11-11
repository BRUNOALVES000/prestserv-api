from django.contrib import admin
from django.urls import path, include


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/v1/', include('autenticacao.urls')),
    path('api/v1/', include('clientes.urls')),
    path('api/v1/', include('colaboradores.urls')),
    path('api/v1/', include('servicos.urls')),
    path('api/v1/', include('orcamentos.urls')),
    path('api/v1/', include('ordens_servico.urls')),
    path('api/v1/', include('relatorios.urls')),
]

from django.urls import path
from . import views


urlpatterns = [
    path('inicio/', views.InicioPainelView.as_view(), name='inicio-painel'),
]

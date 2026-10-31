from django.urls import path
from . import views


urlpatterns = [
    path('orcamentos/', views.OrcamentoListarCriarView.as_view(), name='orcamentos-listar-criar'),
    path('orcamentos/avaliadores-elegiveis/', views.OrcamentoAvaliadoresElegiveisView.as_view(), name='orcamentos-avaliadores-elegiveis'),
    path('orcamentos/<int:pk>/', views.OrcamentoDetalharAtualizarRascunhoView.as_view(), name='orcamentos-detalhar-atualizar-rascunho'),
    path('orcamentos/<int:pk>/concluir-definicao-tecnica/', views.OrcamentoConcluirDefinicaoTecnicaView.as_view(), name='orcamentos-concluir-definicao-tecnica'),
    path('orcamentos/<int:pk>/avaliacao-tecnica/', views.OrcamentoAvaliacaoTecnicaView.as_view(), name='orcamentos-avaliacao-tecnica'),
    path('orcamentos/<int:pk>/concluir-avaliacao-tecnica/', views.OrcamentoConcluirAvaliacaoTecnicaView.as_view(), name='orcamentos-concluir-avaliacao-tecnica'),
    path('orcamentos/<int:pk>/reatribuicoes-avaliador/', views.OrcamentoReatribuicoesAvaliadorView.as_view(), name='orcamentos-reatribuicoes-avaliador'),
    path('orcamentos/<int:pk>/reatribuir-avaliador/', views.OrcamentoReatribuirAvaliadorView.as_view(), name='orcamentos-reatribuir-avaliador'),
    path('orcamentos/<int:pk>/concluir-precificacao/', views.OrcamentoConcluirPrecificacaoView.as_view(), name='orcamentos-concluir-precificacao'),
    path('orcamentos/<int:pk>/pdf/', views.OrcamentoPdfView.as_view(), name='orcamentos-pdf'),
    path('orcamentos/<int:pk>/registrar-envio/', views.OrcamentoRegistrarEnvioView.as_view(), name='orcamentos-registrar-envio'),
    path('orcamentos/<int:pk>/aprovar/', views.OrcamentoAprovarView.as_view(), name='orcamentos-aprovar'),
    path('orcamentos/<int:pk>/reprovar/', views.OrcamentoReprovarView.as_view(), name='orcamentos-reprovar'),
    path('orcamentos/<int:pk>/previa-reativacao/', views.OrcamentoPreviaReativacaoView.as_view(), name='orcamentos-previa-reativacao'),
    path('orcamentos/<int:pk>/reativar/', views.OrcamentoReativarView.as_view(), name='orcamentos-reativar'),
    path('orcamentos/<int:pk>/aprovar-reprovado/', views.OrcamentoAprovarReprovadoView.as_view(), name='orcamentos-aprovar-reprovado'),
    path('orcamentos/<int:pk>/historico/', views.OrcamentoHistoricoView.as_view(), name='orcamentos-historico'),
]

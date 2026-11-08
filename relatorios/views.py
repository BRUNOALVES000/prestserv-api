from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from orcamentos.enums import StatusOrcamentoEnum
from orcamentos.models import Orcamento
from orcamentos.visibilidade import filtrar_orcamentos_visiveis

from .consultas import (
    contar_decisoes_por_mes,
    contar_por_situacao,
    resumir_decisoes,
)
from .enums import PainelInicioEnum, StatusRelatorioOrcamentoEnum
from .periodo import intervalo, mes_de, ultimos_meses
from .serializers import (
    InicioGeralLeituraSerializer,
    InicioTecnicoLeituraSerializer,
)


# As etapas do orçamento antes da decisão, na ordem do fluxo. A enviar e
# aguardando aprovação contam só os não vencidos.
ETAPAS_ORCAMENTO = (
    StatusOrcamentoEnum.RASCUNHO.value,
    StatusOrcamentoEnum.DEFINICAO_TECNICA.value,
    StatusOrcamentoEnum.AVALIACAO_TECNICA.value,
    StatusOrcamentoEnum.PRECIFICACAO.value,
    StatusOrcamentoEnum.A_ENVIAR.value,
    StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
)

VENCIDO = StatusRelatorioOrcamentoEnum.VENCIDO.value


def orcamentos_visiveis(usuario):
    return filtrar_orcamentos_visiveis(
        Orcamento.objects.all(),
        usuario
    )


def montar_orcamentos_geral(usuario, hoje):
    orcamentos = orcamentos_visiveis(usuario)

    por_situacao = contar_por_situacao(
        orcamentos,
        hoje,
        (*ETAPAS_ORCAMENTO, VENCIDO)
    )

    # As decisões do mês contam pela data da decisão.
    inicio, fim = intervalo(*mes_de(hoje))

    decididos_no_mes = orcamentos.filter(
        decisao_em__gte=inicio,
        decisao_em__lt=fim,
    )

    return {
        "por_etapa": por_situacao[:-1],
        "vencidos": por_situacao[-1]["quantidade"],
        "decisoes_mes": resumir_decisoes(decididos_no_mes),
        "decisoes_por_mes": contar_decisoes_por_mes(
            orcamentos,
            ultimos_meses(hoje)
        ),
    }


def montar_inicio_geral(usuario, hoje):
    primeiro_dia, ultimo_dia = mes_de(hoje)

    dados = {
        "painel": PainelInicioEnum.GERAL.value,
        "hoje": hoje,
        "mes": {
            "data_inicio": primeiro_dia,
            "data_fim": ultimo_dia,
        },
    }

    if usuario.has_perm("orcamentos.view_orcamento"):
        dados["orcamentos"] = montar_orcamentos_geral(usuario, hoje)

    return dados


def montar_inicio_tecnico(usuario, hoje):
    dados = {
        "painel": PainelInicioEnum.TECNICO.value,
        "hoje": hoje,
    }

    # Sem a permissão de ver todos, a base já traz só as avaliações em que
    # o usuário é o avaliador responsável.
    if usuario.has_perm("orcamentos.view_orcamento"):
        dados["orcamentos"] = {
            "avaliacoes_pendentes": (
                orcamentos_visiveis(usuario)
                .filter(status=StatusOrcamentoEnum.AVALIACAO_TECNICA.value)
                .count()
            ),
        }

    return dados


class InicioPainelView(
    APIView
):
    # Todo usuário logado tem um Início: o conteúdo segue as permissões.
    permission_classes = (
        IsAuthenticated,
    )

    def get(
        self,
        request
    ):
        hoje = timezone.localdate()

        # O painel segue a permissão de ver todos os orçamentos, e não o
        # cargo.
        if request.user.has_perm("orcamentos.ver_todos_orcamentos"):
            serializer = InicioGeralLeituraSerializer(
                montar_inicio_geral(request.user, hoje),
                context={"request": request}
            )

        else:
            serializer = InicioTecnicoLeituraSerializer(
                montar_inicio_tecnico(request.user, hoje),
                context={"request": request}
            )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

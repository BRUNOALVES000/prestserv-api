from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from orcamentos.enums import StatusOrcamentoEnum
from orcamentos.models import Orcamento
from orcamentos.visibilidade import filtrar_orcamentos_visiveis
from ordens_servico.models import OrdemServico
from ordens_servico.visibilidade import filtrar_ordens_servico_visiveis

from .consultas import (
    STATUS_OS_EM_ABERTO,
    anotar_situacao,
    contar_atrasadas,
    contar_decisoes_por_mes,
    contar_motivos_reprovacao,
    contar_ordens_servico_por_status,
    contar_por_situacao,
    filtro_atrasada,
    resumir_decisoes,
)
from .enums import (
    ModoRelatorioEnum,
    PainelInicioEnum,
    StatusRelatorioOrcamentoEnum,
    TipoItemAtencaoEnum,
)
from .periodo import intervalo, mes_de, ultimos_meses
from .permissoes import PermissaoVerRelatorios
from .serializers import (
    FiltroRelatorioOrcamentosSerializer,
    InicioGeralLeituraSerializer,
    InicioTecnicoLeituraSerializer,
    RelatorioOrcamentosAnaliticoLeituraSerializer,
    RelatorioOrcamentosSinteticoLeituraSerializer,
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

# O técnico não vê as ordens de serviço em definição.
STATUS_OS_EM_ABERTO_TECNICO = STATUS_OS_EM_ABERTO[1:]

# Quantidade máxima de itens na lista dos que precisam de atenção.
LIMITE_ATENCAO = 5

# No empate dos dias, a ordem de serviço vem antes do orçamento.
ORDEM_DO_TIPO_NA_ATENCAO = {
    TipoItemAtencaoEnum.ORDEM_SERVICO.value: 0,
    TipoItemAtencaoEnum.ORCAMENTO.value: 1,
}


def orcamentos_visiveis(usuario):
    return filtrar_orcamentos_visiveis(
        Orcamento.objects.all(),
        usuario
    )


def ordens_servico_visiveis(usuario):
    return filtrar_ordens_servico_visiveis(
        OrdemServico.objects.all(),
        usuario
    )


def montar_ordens_servico(usuario, hoje, status_em_aberto):
    ordens_servico = ordens_servico_visiveis(usuario)

    return {
        "em_aberto_por_status": contar_ordens_servico_por_status(
            ordens_servico,
            status_em_aberto
        ),
        "atrasadas": contar_atrasadas(ordens_servico, hoje),
    }


def itens_atencao_orcamentos(usuario, hoje):
    # Os aguardando aprovação, vencidos ou não, pela data local do envio:
    # os que esperam há mais tempo primeiro.
    orcamentos = (
        orcamentos_visiveis(usuario)
        .filter(
            status=StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
            enviado_em__isnull=False,
        )
        .annotate(data_envio=TruncDate("enviado_em"))
        .order_by("data_envio", "id")
        [:LIMITE_ATENCAO]
    )

    return [
        {
            "tipo": TipoItemAtencaoEnum.ORCAMENTO.value,
            "id": orcamento.id,
            "cliente_nome": orcamento.cliente_nome,
            "data_referencia": orcamento.data_envio,
            "dias": (hoje - orcamento.data_envio).days,
        }
        for orcamento in orcamentos
    ]


def itens_atencao_ordens_servico(usuario, hoje):
    # As atrasadas, pela data prevista: as de maior atraso primeiro.
    ordens_servico = (
        ordens_servico_visiveis(usuario)
        .filter(filtro_atrasada(hoje))
        .select_related("orcamento")
        .order_by("data_prevista", "id")
        [:LIMITE_ATENCAO]
    )

    return [
        {
            "tipo": TipoItemAtencaoEnum.ORDEM_SERVICO.value,
            "id": ordem_servico.id,
            "cliente_nome": ordem_servico.orcamento.cliente_nome,
            "data_referencia": ordem_servico.data_prevista,
            "dias": (hoje - ordem_servico.data_prevista).days,
        }
        for ordem_servico in ordens_servico
    ]


def montar_atencao(usuario, hoje):
    """
    Até 5 itens, entre os orçamentos aguardando aprovação há mais tempo e
    as ordens de serviço atrasadas, cada tipo só para quem pode vê-lo. A
    ordem é pelos dias, do maior para o menor; no empate, a ordem de
    serviço vem antes do orçamento, e depois vale o id.
    """
    itens = []

    if usuario.has_perm("orcamentos.view_orcamento"):
        itens += itens_atencao_orcamentos(usuario, hoje)

    if usuario.has_perm("ordens_servico.view_ordemservico"):
        itens += itens_atencao_ordens_servico(usuario, hoje)

    itens.sort(
        key=lambda item: (
            -item["dias"],
            ORDEM_DO_TIPO_NA_ATENCAO[item["tipo"]],
            item["id"],
        )
    )

    return itens[:LIMITE_ATENCAO]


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

    if usuario.has_perm("ordens_servico.view_ordemservico"):
        dados["ordens_servico"] = montar_ordens_servico(
            usuario,
            hoje,
            STATUS_OS_EM_ABERTO
        )

    dados["atencao"] = montar_atencao(usuario, hoje)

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

    # A base também traz só as ordens de serviço dele, fora da definição.
    if usuario.has_perm("ordens_servico.view_ordemservico"):
        dados["ordens_servico"] = montar_ordens_servico(
            usuario,
            hoje,
            STATUS_OS_EM_ABERTO_TECNICO
        )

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


# Relatórios

def ler_filtros(request, classe_serializer):
    """Os filtros validados dos parâmetros da URL, ou o 400."""
    serializer = classe_serializer(
        data=request.query_params
    )
    serializer.is_valid(
        raise_exception=True
    )

    return serializer.validated_data


def eco_do_periodo(filtros):
    return {
        "data_inicio": filtros["data_inicio"],
        "data_fim": filtros["data_fim"],
    }


def orcamentos_do_relatorio(usuario, filtros, hoje):
    """
    Os orçamentos visíveis com a data da proposta no período, anotados com
    a situação de hoje e restritos à situação do filtro.
    """
    inicio, fim = intervalo(filtros["data_inicio"], filtros["data_fim"])

    orcamentos = anotar_situacao(
        orcamentos_visiveis(usuario).filter(
            concluido_em__gte=inicio,
            concluido_em__lt=fim,
        ),
        hoje
    )

    if filtros.get("status"):
        orcamentos = orcamentos.filter(situacao=filtros["status"])

    return orcamentos


def montar_relatorio_orcamentos(usuario, filtros, hoje):
    orcamentos = orcamentos_do_relatorio(usuario, filtros, hoje)

    dados = {
        "modo": filtros["modo"],
        "periodo": eco_do_periodo(filtros),
        "filtros": {
            "status": filtros.get("status"),
        },
    }

    if filtros["modo"] == ModoRelatorioEnum.ANALITICO.value:
        dados["orcamentos"] = [
            {
                "id": orcamento.id,
                "cliente_nome": orcamento.cliente_nome,
                "concluido_em": orcamento.concluido_em,
                "status": orcamento.status,
                "esta_vencido": orcamento.situacao == VENCIDO,
                "valor_total": orcamento.valor_total,
                "decisao_em": orcamento.decisao_em,
                "motivo_reprovacao": orcamento.motivo_reprovacao,
                "descricao_motivo_reprovacao": (
                    orcamento.descricao_motivo_reprovacao
                ),
            }
            for orcamento in orcamentos.order_by("concluido_em", "id")
        ]

        return dados

    decisoes = resumir_decisoes(orcamentos)

    return {
        **dados,
        "quantidade": orcamentos.count(),
        "por_status": contar_por_situacao(
            orcamentos,
            hoje,
            tuple(item.value for item in StatusRelatorioOrcamentoEnum)
        ),
        "valor_aprovado": decisoes["valor_aprovado"],
        "taxa_aprovacao": decisoes["taxa_aprovacao"],
        "motivos_reprovacao": contar_motivos_reprovacao(orcamentos),
    }


class RelatorioOrcamentosView(
    APIView
):
    # A permissão vem antes da validação dos filtros.
    permission_classes = (
        IsAuthenticated,
        PermissaoVerRelatorios,
    )

    def get(
        self,
        request
    ):
        filtros = ler_filtros(
            request,
            FiltroRelatorioOrcamentosSerializer
        )

        classe_serializer = (
            RelatorioOrcamentosAnaliticoLeituraSerializer
            if filtros["modo"] == ModoRelatorioEnum.ANALITICO.value
            else RelatorioOrcamentosSinteticoLeituraSerializer
        )

        serializer = classe_serializer(
            montar_relatorio_orcamentos(
                request.user,
                filtros,
                timezone.localdate()
            ),
            context={"request": request}
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

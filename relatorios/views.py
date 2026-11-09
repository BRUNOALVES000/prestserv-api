from collections import defaultdict
from decimal import Decimal

from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from colaboradores.models import Colaborador
from orcamentos.enums import StatusOrcamentoEnum
from orcamentos.models import ItemOrcamento, Orcamento
from orcamentos.visibilidade import filtrar_orcamentos_visiveis
from ordens_servico.enums import StatusOrdemServicoEnum
from ordens_servico.models import OrdemServico
from ordens_servico.visibilidade import filtrar_ordens_servico_visiveis

from .consultas import (
    STATUS_OS_EM_ABERTO,
    anotar_situacao,
    calcular_tempo_efetivo_se_iniciada,
    calcular_tempo_medio,
    contar_atrasadas,
    contar_decisoes_por_mes,
    contar_motivos_reprovacao,
    contar_ordens_servico_por_status,
    contar_por_situacao,
    esta_atrasada,
    filtro_atrasada,
    resumir_decisoes,
)
from .enums import (
    ModoRelatorioEnum,
    PainelInicioEnum,
    StatusRelatorioOrcamentoEnum,
    TipoItemAtencaoEnum,
)
from .pdfs import (
    gerar_pdf_relatorio_orcamentos,
    gerar_pdf_relatorio_ordens_servico,
    gerar_pdf_relatorio_servicos,
)
from .periodo import intervalo, mes_de, ultimos_meses
from .permissoes import PermissaoVerRelatorios
from .serializers import (
    FiltroRelatorioOrcamentosSerializer,
    FiltroRelatorioOrdensServicoSerializer,
    FiltroRelatorioServicosSerializer,
    InicioGeralLeituraSerializer,
    InicioTecnicoLeituraSerializer,
    RelatorioOrcamentosAnaliticoLeituraSerializer,
    RelatorioOrcamentosSinteticoLeituraSerializer,
    RelatorioOrdensServicoAnaliticoLeituraSerializer,
    RelatorioOrdensServicoSinteticoLeituraSerializer,
    RelatorioServicosAnaliticoLeituraSerializer,
    RelatorioServicosSinteticoLeituraSerializer,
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

OS_CONCLUIDA = StatusOrdemServicoEnum.CONCLUIDA.value

OS_CANCELADA = StatusOrdemServicoEnum.CANCELADA.value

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


class RelatorioBaseView(
    APIView
):
    """
    A leitura comum dos relatórios: os filtros, o dicionário do relatório e
    a resposta no formato do modo. A rota de dados e a do PDF usam a mesma
    leitura, para os números serem os mesmos.
    """

    # A permissão vem antes da validação dos filtros.
    permission_classes = (
        IsAuthenticated,
        PermissaoVerRelatorios,
    )

    classe_filtro = None

    serializer_sintetico = None

    serializer_analitico = None

    def montar(self, usuario, filtros):
        raise NotImplementedError

    def ler_relatorio(
        self,
        request
    ):
        """
        Os filtros validados e os dados do relatório, já sem as chaves de
        valor para quem não pode vê-las.
        """
        filtros = ler_filtros(
            request,
            self.classe_filtro
        )

        classe_serializer = (
            self.serializer_analitico
            if filtros["modo"] == ModoRelatorioEnum.ANALITICO.value
            else self.serializer_sintetico
        )

        serializer = classe_serializer(
            self.montar(
                request.user,
                filtros
            ),
            context={"request": request}
        )

        return filtros, serializer.data

    def get(
        self,
        request
    ):
        _, dados = self.ler_relatorio(
            request
        )

        return Response(
            dados,
            status=status.HTTP_200_OK
        )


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
    RelatorioBaseView
):
    classe_filtro = FiltroRelatorioOrcamentosSerializer

    serializer_sintetico = RelatorioOrcamentosSinteticoLeituraSerializer

    serializer_analitico = RelatorioOrcamentosAnaliticoLeituraSerializer

    def montar(self, usuario, filtros):
        return montar_relatorio_orcamentos(
            usuario,
            filtros,
            timezone.localdate()
        )


def ordens_servico_do_relatorio(usuario, filtros):
    """
    As ordens de serviço visíveis criadas no período, restritas ao técnico
    responsável atual e ao status dos filtros, com o histórico já carregado
    para o tempo efetivo.
    """
    inicio, fim = intervalo(filtros["data_inicio"], filtros["data_fim"])

    ordens_servico = (
        ordens_servico_visiveis(usuario)
        .filter(
            criado_em__gte=inicio,
            criado_em__lt=fim,
        )
        .select_related(
            "tecnico_responsavel",
            "orcamento",
        )
        .prefetch_related(
            "historico"
        )
    )

    if filtros.get("tecnico") is not None:
        ordens_servico = ordens_servico.filter(
            tecnico_responsavel_id=filtros["tecnico"]
        )

    if filtros.get("status"):
        ordens_servico = ordens_servico.filter(status=filtros["status"])

    return ordens_servico.order_by("criado_em", "id")


def contar_grupo_ordens_servico(ordens_servico, hoje):
    """
    As contagens de um grupo de ordens de serviço. As em aberto incluem as
    atrasadas, então concluídas, em aberto e canceladas somam o grupo.
    """
    def contar(condicao):
        return sum(
            1
            for ordem_servico in ordens_servico
            if condicao(ordem_servico)
        )

    return {
        "concluidas": contar(
            lambda ordem_servico: ordem_servico.status == OS_CONCLUIDA
        ),
        "em_aberto": contar(
            lambda ordem_servico: (
                ordem_servico.status in STATUS_OS_EM_ABERTO
            )
        ),
        "atrasadas": contar(
            lambda ordem_servico: esta_atrasada(ordem_servico, hoje)
        ),
        "canceladas": contar(
            lambda ordem_servico: ordem_servico.status == OS_CANCELADA
        ),
        "tempo_efetivo_medio_segundos": calcular_tempo_medio(
            ordens_servico
        ),
    }


def montar_linhas_por_tecnico(ordens_servico, hoje):
    """
    Uma linha por técnico responsável atual, na ordem do nome e depois do
    id, com a linha sem técnico, das OS ainda em definição, por último.
    """
    por_tecnico = defaultdict(list)

    for ordem_servico in ordens_servico:
        por_tecnico[ordem_servico.tecnico_responsavel_id].append(
            ordem_servico
        )

    tecnicos = (
        Colaborador.objects
        .filter(pk__in=[pk for pk in por_tecnico if pk is not None])
        .order_by("nome", "id")
    )

    linhas = [
        {
            "tecnico_responsavel": tecnico.id,
            "tecnico_responsavel_nome": tecnico.nome,
            **contar_grupo_ordens_servico(por_tecnico[tecnico.id], hoje),
        }
        for tecnico in tecnicos
    ]

    if None in por_tecnico:
        linhas.append({
            "tecnico_responsavel": None,
            "tecnico_responsavel_nome": None,
            **contar_grupo_ordens_servico(por_tecnico[None], hoje),
        })

    return linhas


def montar_relatorio_ordens_servico(usuario, filtros, hoje):
    ordens_servico = list(ordens_servico_do_relatorio(usuario, filtros))

    dados = {
        "modo": filtros["modo"],
        "periodo": eco_do_periodo(filtros),
        "filtros": {
            "tecnico": filtros.get("tecnico"),
            "status": filtros.get("status"),
        },
    }

    if filtros["modo"] == ModoRelatorioEnum.ANALITICO.value:
        dados["ordens_servico"] = [
            {
                "id": ordem_servico.id,
                "orcamento": ordem_servico.orcamento_id,
                "cliente_nome": ordem_servico.orcamento.cliente_nome,
                "tecnico_responsavel": ordem_servico.tecnico_responsavel_id,
                "tecnico_responsavel_nome": (
                    ordem_servico.tecnico_responsavel.nome
                    if ordem_servico.tecnico_responsavel
                    else None
                ),
                "status": ordem_servico.status,
                "criado_em": ordem_servico.criado_em,
                "data_prevista": ordem_servico.data_prevista,
                "concluido_em": ordem_servico.concluido_em,
                "tempo_efetivo_segundos": calcular_tempo_efetivo_se_iniciada(
                    ordem_servico
                ),
                "atrasada": esta_atrasada(ordem_servico, hoje),
            }
            for ordem_servico in ordens_servico
        ]

        return dados

    return {
        **dados,
        "tecnicos": montar_linhas_por_tecnico(ordens_servico, hoje),
        "totais": contar_grupo_ordens_servico(ordens_servico, hoje),
    }


class RelatorioOrdensServicoView(
    RelatorioBaseView
):
    classe_filtro = FiltroRelatorioOrdensServicoSerializer

    serializer_sintetico = RelatorioOrdensServicoSinteticoLeituraSerializer

    serializer_analitico = RelatorioOrdensServicoAnaliticoLeituraSerializer

    def montar(self, usuario, filtros):
        return montar_relatorio_ordens_servico(
            usuario,
            filtros,
            timezone.localdate()
        )


def itens_do_relatorio_servicos(usuario, filtros):
    """
    Os itens dos orçamentos visíveis aprovados no período, pela data da
    aprovação, restritos ao serviço do filtro.
    """
    inicio, fim = intervalo(filtros["data_inicio"], filtros["data_fim"])

    aprovados = orcamentos_visiveis(usuario).filter(
        status=StatusOrcamentoEnum.APROVADO.value,
        decisao_em__gte=inicio,
        decisao_em__lt=fim,
    )

    itens = (
        ItemOrcamento.objects
        .filter(orcamento__in=aprovados)
        .select_related(
            "servico",
            "orcamento",
        )
    )

    if filtros.get("servico") is not None:
        itens = itens.filter(servico_id=filtros["servico"])

    return itens


def valor_do_item(item):
    # O subtotal, com o arredondamento do item. Sem preço, conta zero.
    return item.subtotal or Decimal("0.00")


def montar_relatorio_servicos(usuario, filtros):
    itens = list(itens_do_relatorio_servicos(usuario, filtros))

    dados = {
        "modo": filtros["modo"],
        "periodo": eco_do_periodo(filtros),
        "filtros": {
            "servico": filtros.get("servico"),
        },
    }

    if filtros["modo"] == ModoRelatorioEnum.ANALITICO.value:
        # O nome é o atual do catálogo, para a linha bater com o ranking.
        itens.sort(
            key=lambda item: (
                item.servico.nome,
                item.orcamento.decisao_em,
                item.orcamento_id,
            )
        )

        dados["itens"] = [
            {
                "servico": item.servico_id,
                "servico_nome": item.servico.nome,
                "orcamento": item.orcamento_id,
                "cliente_nome": item.orcamento.cliente_nome,
                "decisao_em": item.orcamento.decisao_em,
                "quantidade": item.quantidade,
                "unidade_medida": item.unidade_medida,
                "valor": item.subtotal,
            }
            for item in itens
        ]

        return dados

    # A soma é feita sobre os subtotais, como no total do orçamento.
    por_servico = {}

    for item in itens:
        linha = por_servico.setdefault(item.servico_id, {
            "servico": item.servico_id,
            "servico_nome": item.servico.nome,
            "quantidade_itens": 0,
            "valor_total": Decimal("0.00"),
        })

        linha["quantidade_itens"] += 1
        linha["valor_total"] += valor_do_item(item)

    # A quantidade de itens decide; o valor não entra na ordem.
    servicos = sorted(
        por_servico.values(),
        key=lambda linha: (
            -linha["quantidade_itens"],
            linha["servico_nome"],
            linha["servico"],
        )
    )

    return {
        **dados,
        "servicos": servicos,
        "totais": {
            "quantidade_itens": len(itens),
            "valor_total": sum(
                (valor_do_item(item) for item in itens),
                Decimal("0.00")
            ),
        },
    }


class RelatorioServicosView(
    RelatorioBaseView
):
    classe_filtro = FiltroRelatorioServicosSerializer

    serializer_sintetico = RelatorioServicosSinteticoLeituraSerializer

    serializer_analitico = RelatorioServicosAnaliticoLeituraSerializer

    def montar(self, usuario, filtros):
        return montar_relatorio_servicos(
            usuario,
            filtros
        )


# PDF dos relatórios: a mesma permissão, os mesmos filtros e os mesmos erros
# da rota de dados, mais o download.

def responder_pdf(request, pdf, relatorio, filtros):
    download = (
        request.query_params
        .get(
            "download",
            ""
        )
        .lower()
        in {
            "1",
            "true",
            "sim",
        }
    )

    tipo_disposicao = (
        "attachment"
        if download
        else "inline"
    )

    nome_arquivo = (
        f"relatorio_{relatorio}_"
        f"{filtros['modo'].lower()}_"
        f"{filtros['data_inicio'].isoformat()}_"
        f"{filtros['data_fim'].isoformat()}.pdf"
    )

    response = HttpResponse(
        pdf,
        content_type="application/pdf"
    )

    response[
        "Content-Disposition"
    ] = (
        f'{tipo_disposicao}; '
        f'filename="{nome_arquivo}"'
    )

    return response


class RelatorioOrcamentosPdfView(
    RelatorioOrcamentosView
):
    def get(
        self,
        request
    ):
        filtros, dados = self.ler_relatorio(
            request
        )

        return responder_pdf(
            request,
            gerar_pdf_relatorio_orcamentos(dados),
            "orcamentos",
            filtros
        )


class RelatorioOrdensServicoPdfView(
    RelatorioOrdensServicoView
):
    def get(
        self,
        request
    ):
        filtros, dados = self.ler_relatorio(
            request
        )

        return responder_pdf(
            request,
            gerar_pdf_relatorio_ordens_servico(dados),
            "ordens_servico",
            filtros
        )


class RelatorioServicosPdfView(
    RelatorioServicosView
):
    def get(
        self,
        request
    ):
        filtros, dados = self.ler_relatorio(
            request
        )

        return responder_pdf(
            request,
            gerar_pdf_relatorio_servicos(dados),
            "servicos",
            filtros
        )

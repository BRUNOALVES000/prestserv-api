from django.utils import timezone
from rest_framework import serializers

from colaboradores.models import Colaborador
from ordens_servico.enums import StatusOrdemServicoEnum
from servicos.models import Servico
from uteis.serializadores import CamposRestritosMixin

from .enums import ModoRelatorioEnum, StatusRelatorioOrcamentoEnum
from .periodo import mes_de


PERMISSAO_VALORES = "orcamentos.ver_valores_orcamento"

MENSAGEM_DATA_INVALIDA = "Informe uma data válida, no formato AAAA-MM-DD."

MENSAGEM_TECNICO_NAO_ENCONTRADO = "Técnico não encontrado."

MENSAGEM_SERVICO_NAO_ENCONTRADO = "Serviço não encontrado."


# Entrada: os filtros, lidos dos parâmetros da URL. Um parâmetro vazio vale
# como ausente, e um parâmetro desconhecido é ignorado.

class FiltroRelatorioSerializer(serializers.Serializer):
    modo = serializers.ChoiceField(
        choices=[
            (item.value, item.value)
            for item in ModoRelatorioEnum
        ],
        required=False,
        default=ModoRelatorioEnum.SINTETICO.value
    )
    data_inicio = serializers.DateField(
        required=False,
        error_messages={"invalid": MENSAGEM_DATA_INVALIDA}
    )
    data_fim = serializers.DateField(
        required=False,
        error_messages={"invalid": MENSAGEM_DATA_INVALIDA}
    )

    def validate(self, dados):
        data_inicio = dados.get("data_inicio")
        data_fim = dados.get("data_fim")

        # As duas datas ou nenhuma. Sem nenhuma, vale o mês atual, no fuso
        # da API.
        if data_inicio is None and data_fim is None:
            (
                dados["data_inicio"],
                dados["data_fim"],
            ) = mes_de(timezone.localdate())

            return dados

        if data_fim is None:
            raise serializers.ValidationError({
                "data_fim": ["Informe também a data final do período."]
            })

        if data_inicio is None:
            raise serializers.ValidationError({
                "data_inicio": ["Informe também a data inicial do período."]
            })

        if data_fim < data_inicio:
            raise serializers.ValidationError({
                "data_fim": [
                    "A data final não pode ser anterior à data inicial."
                ]
            })

        return dados


class FiltroRelatorioOrcamentosSerializer(FiltroRelatorioSerializer):
    # A situação do orçamento: VENCIDO não é um status do model.
    status = serializers.ChoiceField(
        choices=[
            (item.value, item.value)
            for item in StatusRelatorioOrcamentoEnum
        ],
        required=False
    )


class FiltroRelatorioOrdensServicoSerializer(FiltroRelatorioSerializer):
    # O técnico responsável atual da OS: qualquer colaborador, inclusive
    # inativo.
    tecnico = serializers.IntegerField(
        required=False,
        error_messages={
            "invalid": MENSAGEM_TECNICO_NAO_ENCONTRADO,
            "max_string_length": MENSAGEM_TECNICO_NAO_ENCONTRADO,
        }
    )
    status = serializers.ChoiceField(
        choices=[
            (item.value, item.value)
            for item in StatusOrdemServicoEnum
        ],
        required=False
    )

    def validate_tecnico(self, valor):
        if not Colaborador.objects.filter(pk=valor).exists():
            raise serializers.ValidationError(
                MENSAGEM_TECNICO_NAO_ENCONTRADO
            )

        return valor


class FiltroRelatorioServicosSerializer(FiltroRelatorioSerializer):
    # Qualquer serviço do catálogo, inclusive inativo.
    servico = serializers.IntegerField(
        required=False,
        error_messages={
            "invalid": MENSAGEM_SERVICO_NAO_ENCONTRADO,
            "max_string_length": MENSAGEM_SERVICO_NAO_ENCONTRADO,
        }
    )

    def validate_servico(self, valor):
        if not Servico.objects.filter(pk=valor).exists():
            raise serializers.ValidationError(
                MENSAGEM_SERVICO_NAO_ENCONTRADO
            )

        return valor


# Saída: partes comuns

class PeriodoLeituraSerializer(serializers.Serializer):
    data_inicio = serializers.DateField()
    data_fim = serializers.DateField()


class ContagemStatusLeituraSerializer(serializers.Serializer):
    status = serializers.CharField()
    quantidade = serializers.IntegerField()


# Saída: Início

class DecisoesMesLeituraSerializer(
    CamposRestritosMixin,
    serializers.Serializer
):
    permissao_campos_restritos = PERMISSAO_VALORES

    campos_restritos = (
        "valor_aprovado",
    )

    aprovados = serializers.IntegerField()
    valor_aprovado = serializers.DecimalField(
        max_digits=14,
        decimal_places=2
    )
    reprovados = serializers.IntegerField()
    taxa_aprovacao = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        allow_null=True
    )


class DecisoesPorMesLeituraSerializer(serializers.Serializer):
    mes = serializers.CharField()
    aprovados = serializers.IntegerField()
    reprovados = serializers.IntegerField()


class InicioOrcamentosGeralLeituraSerializer(serializers.Serializer):
    por_etapa = ContagemStatusLeituraSerializer(many=True)
    vencidos = serializers.IntegerField()
    decisoes_mes = DecisoesMesLeituraSerializer()
    decisoes_por_mes = DecisoesPorMesLeituraSerializer(many=True)


class InicioOrdensServicoLeituraSerializer(serializers.Serializer):
    em_aberto_por_status = ContagemStatusLeituraSerializer(many=True)
    atrasadas = serializers.IntegerField()


class ItemAtencaoLeituraSerializer(serializers.Serializer):
    tipo = serializers.CharField()
    id = serializers.IntegerField()
    cliente_nome = serializers.CharField()
    data_referencia = serializers.DateField()
    dias = serializers.IntegerField()


class InicioGeralLeituraSerializer(serializers.Serializer):
    # Os blocos só vêm para quem tem a permissão de ver o módulo: sem a
    # chave nos dados, o campo não sai na resposta.
    painel = serializers.CharField()
    hoje = serializers.DateField()
    mes = PeriodoLeituraSerializer()
    orcamentos = InicioOrcamentosGeralLeituraSerializer(required=False)
    ordens_servico = InicioOrdensServicoLeituraSerializer(required=False)
    atencao = ItemAtencaoLeituraSerializer(many=True)


class InicioOrcamentosTecnicoLeituraSerializer(serializers.Serializer):
    avaliacoes_pendentes = serializers.IntegerField()


class InicioTecnicoLeituraSerializer(serializers.Serializer):
    painel = serializers.CharField()
    hoje = serializers.DateField()
    orcamentos = InicioOrcamentosTecnicoLeituraSerializer(required=False)
    ordens_servico = InicioOrdensServicoLeituraSerializer(required=False)


# Saída: relatório de orçamentos

class FiltrosOrcamentosLeituraSerializer(serializers.Serializer):
    status = serializers.CharField(allow_null=True)


class ContagemMotivoLeituraSerializer(serializers.Serializer):
    motivo = serializers.CharField()
    quantidade = serializers.IntegerField()


class RelatorioOrcamentosSinteticoLeituraSerializer(
    CamposRestritosMixin,
    serializers.Serializer
):
    permissao_campos_restritos = PERMISSAO_VALORES

    campos_restritos = (
        "valor_aprovado",
    )

    modo = serializers.CharField()
    periodo = PeriodoLeituraSerializer()
    filtros = FiltrosOrcamentosLeituraSerializer()
    quantidade = serializers.IntegerField()
    por_status = ContagemStatusLeituraSerializer(many=True)
    valor_aprovado = serializers.DecimalField(
        max_digits=14,
        decimal_places=2
    )
    taxa_aprovacao = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        allow_null=True
    )
    motivos_reprovacao = ContagemMotivoLeituraSerializer(many=True)


class LinhaOrcamentoLeituraSerializer(
    CamposRestritosMixin,
    serializers.Serializer
):
    permissao_campos_restritos = PERMISSAO_VALORES

    campos_restritos = (
        "valor_total",
    )

    id = serializers.IntegerField()
    cliente_nome = serializers.CharField()
    concluido_em = serializers.DateTimeField()
    status = serializers.CharField()
    esta_vencido = serializers.BooleanField()
    valor_total = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        allow_null=True
    )
    decisao_em = serializers.DateTimeField(allow_null=True)
    motivo_reprovacao = serializers.CharField(allow_blank=True)
    descricao_motivo_reprovacao = serializers.CharField(allow_blank=True)


class RelatorioOrcamentosAnaliticoLeituraSerializer(serializers.Serializer):
    modo = serializers.CharField()
    periodo = PeriodoLeituraSerializer()
    filtros = FiltrosOrcamentosLeituraSerializer()
    orcamentos = LinhaOrcamentoLeituraSerializer(many=True)


# Saída: relatório de ordens de serviço por técnico, sem valores, como toda
# rota da ordem de serviço

class FiltrosOrdensServicoLeituraSerializer(serializers.Serializer):
    tecnico = serializers.IntegerField(allow_null=True)
    status = serializers.CharField(allow_null=True)


class TotaisOrdensServicoLeituraSerializer(serializers.Serializer):
    concluidas = serializers.IntegerField()
    em_aberto = serializers.IntegerField()
    atrasadas = serializers.IntegerField()
    canceladas = serializers.IntegerField()
    tempo_efetivo_medio_segundos = serializers.IntegerField(allow_null=True)


class LinhaTecnicoLeituraSerializer(serializers.Serializer):
    tecnico_responsavel = serializers.IntegerField(allow_null=True)
    tecnico_responsavel_nome = serializers.CharField(allow_null=True)
    concluidas = serializers.IntegerField()
    em_aberto = serializers.IntegerField()
    atrasadas = serializers.IntegerField()
    canceladas = serializers.IntegerField()
    tempo_efetivo_medio_segundos = serializers.IntegerField(allow_null=True)


class RelatorioOrdensServicoSinteticoLeituraSerializer(
    serializers.Serializer
):
    modo = serializers.CharField()
    periodo = PeriodoLeituraSerializer()
    filtros = FiltrosOrdensServicoLeituraSerializer()
    tecnicos = LinhaTecnicoLeituraSerializer(many=True)
    totais = TotaisOrdensServicoLeituraSerializer()


class LinhaOrdemServicoLeituraSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    orcamento = serializers.IntegerField()
    cliente_nome = serializers.CharField()
    tecnico_responsavel = serializers.IntegerField(allow_null=True)
    tecnico_responsavel_nome = serializers.CharField(allow_null=True)
    status = serializers.CharField()
    criado_em = serializers.DateTimeField()
    data_prevista = serializers.DateField(allow_null=True)
    concluido_em = serializers.DateTimeField(allow_null=True)
    tempo_efetivo_segundos = serializers.IntegerField(allow_null=True)
    atrasada = serializers.BooleanField()


class RelatorioOrdensServicoAnaliticoLeituraSerializer(
    serializers.Serializer
):
    modo = serializers.CharField()
    periodo = PeriodoLeituraSerializer()
    filtros = FiltrosOrdensServicoLeituraSerializer()
    ordens_servico = LinhaOrdemServicoLeituraSerializer(many=True)


# Saída: relatório de serviços mais orçados

class FiltrosServicosLeituraSerializer(serializers.Serializer):
    servico = serializers.IntegerField(allow_null=True)


class TotaisServicosLeituraSerializer(
    CamposRestritosMixin,
    serializers.Serializer
):
    permissao_campos_restritos = PERMISSAO_VALORES

    campos_restritos = (
        "valor_total",
    )

    quantidade_itens = serializers.IntegerField()
    valor_total = serializers.DecimalField(
        max_digits=14,
        decimal_places=2
    )


class LinhaServicoLeituraSerializer(
    CamposRestritosMixin,
    serializers.Serializer
):
    permissao_campos_restritos = PERMISSAO_VALORES

    campos_restritos = (
        "valor_total",
    )

    servico = serializers.IntegerField()
    servico_nome = serializers.CharField()
    quantidade_itens = serializers.IntegerField()
    valor_total = serializers.DecimalField(
        max_digits=14,
        decimal_places=2
    )


class RelatorioServicosSinteticoLeituraSerializer(serializers.Serializer):
    modo = serializers.CharField()
    periodo = PeriodoLeituraSerializer()
    filtros = FiltrosServicosLeituraSerializer()
    servicos = LinhaServicoLeituraSerializer(many=True)
    totais = TotaisServicosLeituraSerializer()


class LinhaItemServicoLeituraSerializer(
    CamposRestritosMixin,
    serializers.Serializer
):
    permissao_campos_restritos = PERMISSAO_VALORES

    campos_restritos = (
        "valor",
    )

    servico = serializers.IntegerField()
    servico_nome = serializers.CharField()
    orcamento = serializers.IntegerField()
    cliente_nome = serializers.CharField()
    decisao_em = serializers.DateTimeField()
    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        allow_null=True
    )
    unidade_medida = serializers.CharField(allow_null=True)
    valor = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        allow_null=True
    )


class RelatorioServicosAnaliticoLeituraSerializer(serializers.Serializer):
    modo = serializers.CharField()
    periodo = PeriodoLeituraSerializer()
    filtros = FiltrosServicosLeituraSerializer()
    itens = LinhaItemServicoLeituraSerializer(many=True)

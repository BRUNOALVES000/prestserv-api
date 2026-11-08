from rest_framework import serializers

from uteis.serializadores import CamposRestritosMixin


PERMISSAO_VALORES = "orcamentos.ver_valores_orcamento"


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

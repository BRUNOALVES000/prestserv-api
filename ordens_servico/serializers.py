from rest_framework import serializers

from orcamentos.models import ItemOrcamento
from orcamentos.serializers import NomeUsuarioMixin

from .models import HistoricoOrdemServico, OrdemServico


class NomeTecnicoResponsavelMixin:
    def get_tecnico_responsavel_nome(self, obj):
        if obj.tecnico_responsavel is None:
            return None

        return obj.tecnico_responsavel.nome


class ItemOrcamentoOrdemServicoLeituraSerializer(
    serializers.ModelSerializer
):
    """
    Item do orçamento de origem, como a ordem de serviço o mostra: sem
    preço unitário, sem subtotal e sem a justificativa do valor zero.
    """

    class Meta:
        model = ItemOrcamento

        fields = [
            "id",
            "servico",
            "nome_servico",
            "descricao_servico",
            "descricao_comercial",
            "tipo_preco",
            "unidade_medida",
            "quantidade",
            "parecer_tecnico",
        ]

        read_only_fields = fields


class OrdemServicoListaSerializer(
    NomeTecnicoResponsavelMixin,
    serializers.ModelSerializer
):
    cliente_nome = serializers.CharField(
        source="orcamento.cliente_nome",
        read_only=True
    )

    tecnico_responsavel_nome = serializers.SerializerMethodField()

    class Meta:
        model = OrdemServico

        fields = [
            "id",
            "orcamento",
            "cliente_nome",
            "status",
            "prioridade",
            "tecnico_responsavel",
            "tecnico_responsavel_nome",
            "data_prevista",
            "criado_em",
            "concluido_em",
            "cancelado_em",
        ]

        read_only_fields = fields


class OrdemServicoDetalheSerializer(
    NomeTecnicoResponsavelMixin,
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    # O cliente, o endereço e os itens vêm do orçamento de origem, que
    # não muda depois de aprovado. Nenhum preço é mostrado.
    cliente_nome = serializers.CharField(
        source="orcamento.cliente_nome",
        read_only=True
    )

    cliente_telefone = serializers.CharField(
        source="orcamento.cliente_telefone",
        read_only=True
    )

    cep_execucao = serializers.CharField(
        source="orcamento.cep_execucao",
        read_only=True
    )

    logradouro_execucao = serializers.CharField(
        source="orcamento.logradouro_execucao",
        read_only=True
    )

    numero_execucao = serializers.CharField(
        source="orcamento.numero_execucao",
        read_only=True
    )

    complemento_execucao = serializers.CharField(
        source="orcamento.complemento_execucao",
        read_only=True
    )

    bairro_execucao = serializers.CharField(
        source="orcamento.bairro_execucao",
        read_only=True
    )

    cidade_execucao = serializers.CharField(
        source="orcamento.cidade_execucao",
        read_only=True
    )

    estado_execucao = serializers.CharField(
        source="orcamento.estado_execucao",
        read_only=True
    )

    itens = ItemOrcamentoOrdemServicoLeituraSerializer(
        source="orcamento.itens",
        many=True,
        read_only=True
    )

    tecnico_responsavel_nome = serializers.SerializerMethodField()

    cancelado_por_nome = serializers.SerializerMethodField()

    class Meta:
        model = OrdemServico

        fields = [
            "id",
            "orcamento",
            "status",
            "prioridade",
            "criado_em",

            "cliente_nome",
            "cliente_telefone",

            "cep_execucao",
            "logradouro_execucao",
            "numero_execucao",
            "complemento_execucao",
            "bairro_execucao",
            "cidade_execucao",
            "estado_execucao",

            "itens",

            "tecnico_responsavel",
            "tecnico_responsavel_nome",
            "data_prevista",
            "observacoes_definicao",
            "definido_em",

            "iniciado_em",
            "concluido_em",

            "cancelado_em",
            "cancelado_por",
            "cancelado_por_nome",
            "motivo_cancelamento",
        ]

        read_only_fields = fields

    def get_cancelado_por_nome(self, obj):
        return self._obter_nome_usuario(obj.cancelado_por)


class HistoricoOrdemServicoLeituraSerializer(
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    usuario_nome = serializers.SerializerMethodField()

    class Meta:
        model = HistoricoOrdemServico

        fields = [
            "id",
            "acao",
            "status_anterior",
            "status_novo",
            "usuario",
            "usuario_nome",
            "registrado_em",
            "motivo_pausa",
            "descricao",
            "dados",
        ]

        read_only_fields = fields

    def get_usuario_nome(self, obj):
        return self._obter_nome_usuario(obj.usuario)

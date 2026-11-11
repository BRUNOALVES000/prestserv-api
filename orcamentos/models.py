from django.conf import settings
from django.db import models
from django.utils import timezone

from clientes.models import Cliente, EnderecoCliente
from colaboradores.models import Colaborador
from servicos.models import Servico
from uteis.enums import UfEnum
from uteis.modelos import HistoricoBase

from .enums import (
    AcaoHistoricoOrcamentoEnum,
    FormaEnvioOrcamentoEnum,
    MotivoRascunhoEnum,
    MotivoReprovacaoEnum,
    StatusOrcamentoEnum,
    TipoPrecoItemOrcamentoEnum,
    UnidadeMedidaEnum,
)

from decimal import Decimal, ROUND_HALF_UP


class Orcamento(models.Model):
    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="orcamentos",
        blank=True,
        null=True
    )

    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orcamentos_criados"
    )

    status = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in StatusOrcamentoEnum
        ],
        default=StatusOrcamentoEnum.RASCUNHO.value
    )

    motivo_rascunho = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in MotivoRascunhoEnum
        ],
        blank=True
    )

    descricao_motivo_rascunho = models.TextField(
        max_length=500,
        blank=True
    )

    observacoes = models.TextField(
        max_length=1000,
        blank=True
    )

    # Snapshot do cliente
    cliente_nome = models.CharField(
        max_length=200,
        blank=True
    )

    cliente_documento = models.CharField(
        max_length=20,
        blank=True
    )

    cliente_telefone = models.CharField(
        max_length=20,
        blank=True
    )

    cliente_email = models.EmailField(
        max_length=200,
        blank=True
    )

    # Referência do endereço de execução
    endereco_cliente = models.ForeignKey(
        EnderecoCliente,
        on_delete=models.SET_NULL,
        related_name="orcamentos",
        blank=True,
        null=True
    )

    # Snapshot do endereço de execução
    cep_execucao = models.CharField(
        max_length=8,
        blank=True
    )

    logradouro_execucao = models.CharField(
        max_length=200,
        blank=True
    )

    numero_execucao = models.CharField(
        max_length=10,
        blank=True
    )

    complemento_execucao = models.CharField(
        max_length=200,
        blank=True
    )

    bairro_execucao = models.CharField(
        max_length=100,
        blank=True
    )

    cidade_execucao = models.CharField(
        max_length=100,
        blank=True
    )

    estado_execucao = models.CharField(
        max_length=2,
        choices=[
            (item.value, item.value)
            for item in UfEnum
        ],
        blank=True
    )

    # Avaliação técnica
    avaliador_responsavel = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        related_name="orcamentos_para_avaliacao",
        blank=True,
        null=True
    )

    data_avaliacao = models.DateField(
        blank=True,
        null=True
    )

    avaliacao_realizada_por = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        related_name="avaliacoes_orcamentos_realizadas",
        blank=True,
        null=True
    )

    avaliacao_concluida_em = models.DateTimeField(
        blank=True,
        null=True
    )

    # Financeiro
    valor_total = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        blank=True,
        null=True
    )

    # Datas
    criado_em = models.DateTimeField(
        auto_now_add=True
    )

    concluido_em = models.DateTimeField(
        blank=True,
        null=True
    )

    data_validade = models.DateField(
        blank=True,
        null=True
    )

    # Envio
    forma_envio = models.CharField(
        max_length=20,
        choices=[
            (item.value, item.value)
            for item in FormaEnvioOrcamentoEnum
        ],
        blank=True
    )

    enviado_em = models.DateTimeField(
        blank=True,
        null=True
    )

    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orcamentos_enviados",
        blank=True,
        null=True
    )

    email_envio = models.EmailField(
        max_length=200,
        blank=True
    )

    # Decisão do cliente
    decisao_em = models.DateTimeField(
        blank=True,
        null=True
    )

    decisao_registrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="decisoes_orcamentos_registradas",
        blank=True,
        null=True
    )

    motivo_reprovacao = models.CharField(
        max_length=20,
        choices=[
            (item.value, item.value)
            for item in MotivoReprovacaoEnum
        ],
        blank=True
    )

    descricao_motivo_reprovacao = models.TextField(
        max_length=500,
        blank=True
    )

    class Meta:
        ordering = [
            "-criado_em"
        ]

        permissions = [
            (
                "definir_tecnica_orcamento",
                "Pode realizar definição técnica do orçamento"
            ),
            (
                "avaliar_orcamento",
                "Pode realizar avaliação técnica do orçamento"
            ),
            (
                "precificar_orcamento",
                "Pode precificar orçamento"
            ),
            (
                "reatribuir_avaliador_orcamento",
                "Pode reatribuir avaliador do orçamento"
            ),
            (
                "enviar_orcamento",
                "Pode enviar orçamento"
            ),
            (
                "decidir_orcamento",
                "Pode registrar decisão do orçamento"
            ),
            (
                "reativar_orcamento",
                "Pode reativar orçamento vencido"
            ),
            (
                "ver_todos_orcamentos",
                "Pode ver todos os orçamentos"
            ),
            (
                "ver_valores_orcamento",
                "Pode ver os valores do orçamento"
            ),
        ]

    def __str__(self):
        return f"Orçamento #{self.pk}"

    @property
    def esta_vencido(self):
        return (
            self.status
            in {
                StatusOrcamentoEnum.A_ENVIAR.value,
                StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
            }
            and self.data_validade is not None
            and timezone.localdate() > self.data_validade
        )


class ItemOrcamento(models.Model):
    orcamento = models.ForeignKey(
        Orcamento,
        on_delete=models.CASCADE,
        related_name="itens"
    )

    servico = models.ForeignKey(
        Servico,
        on_delete=models.PROTECT,
        related_name="itens_orcamento"
    )

    # Snapshot do serviço
    nome_servico = models.CharField(
        max_length=200
    )

    descricao_servico = models.TextField(
        max_length=500,
        blank=True
    )

    tipo_preco = models.CharField(
        max_length=20,
        choices=[
            (item.value, item.value)
            for item in TipoPrecoItemOrcamentoEnum
        ]
    )

    # Composição comercial
    descricao_comercial = models.TextField(
        max_length=500,
        blank=True
    )

    # Composição financeira
    unidade_medida = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in UnidadeMedidaEnum
        ],
        blank=True,
        null=True
    )

    quantidade = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        blank=True,
        null=True
    )

    preco_unitario = models.DecimalField(
        max_digits=9,
        decimal_places=2,
        blank=True,
        null=True
    )

    # Avaliação técnica
    parecer_tecnico = models.TextField(
        max_length=2000,
        blank=True
    )

    descricao_valor_zero = models.TextField(
        max_length=500,
        blank=True
    )

    class Meta:
        ordering = [
            "id"
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "orcamento",
                    "servico"
                ],
                name="orcamento_servico_unico"
            )
        ]

    def __str__(self):
        return (
            f"{self.nome_servico} "
            f"- Orçamento #{self.orcamento_id}"
        )

    @property
    def subtotal(self):
        if (
            self.quantidade is None
            or self.preco_unitario is None
        ):
            return None

        return (
            self.quantidade
            * self.preco_unitario
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )


class ReatribuicaoAvaliadorOrcamento(models.Model):
    orcamento = models.ForeignKey(
        Orcamento,
        on_delete=models.CASCADE,
        related_name="reatribuicoes_avaliador"
    )

    avaliador_anterior = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        related_name="reatribuicoes_como_avaliador_anterior"
    )

    avaliador_novo = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        related_name="reatribuicoes_como_avaliador_novo"
    )

    alterado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="reatribuicoes_avaliador_realizadas"
    )

    motivo = models.TextField(
        max_length=500
    )

    data_anterior = models.DateField(
        blank=True,
        null=True
    )

    data_nova = models.DateField(
        blank=True,
        null=True
    )

    alterado_em = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        ordering = [
            "-alterado_em"
        ]

    def __str__(self):
        return (
            f"Reatribuição do avaliador "
            f"- Orçamento #{self.orcamento_id}"
        )


class HistoricoOrcamento(HistoricoBase):
    orcamento = models.ForeignKey(
        Orcamento,
        on_delete=models.CASCADE,
        related_name="historico"
    )

    # Vazio na criação, que não tem status anterior.
    status_anterior = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in StatusOrcamentoEnum
        ],
        blank=True
    )

    status_novo = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in StatusOrcamentoEnum
        ]
    )

    acao = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in AcaoHistoricoOrcamentoEnum
        ]
    )

    # Redeclarado para manter o nome reverso de antes da classe base.
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="historicos_orcamento"
    )

    motivo = models.TextField(
        max_length=500,
        blank=True
    )

    def __str__(self):
        return (
            f"{self.acao} "
            f"- Orçamento #{self.orcamento_id}"
        )

from datetime import timedelta
from operator import attrgetter

from django.conf import settings
from django.db import models
from django.db.models.lookups import Exact, In
from django.utils import timezone

from colaboradores.models import Colaborador
from uteis.modelos import HistoricoBase

from .enums import (
    AcaoHistoricoOrdemServicoEnum,
    MotivoPausaEnum,
    PrioridadeOrdemServicoEnum,
    StatusOrdemServicoEnum,
)


class OrdemServico(models.Model):
    # Referência em texto, para o app de orçamentos poder importar este
    # app sem import circular.
    orcamento = models.OneToOneField(
        "orcamentos.Orcamento",
        on_delete=models.PROTECT,
        related_name="ordem_servico"
    )

    status = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in StatusOrdemServicoEnum
        ],
        default=StatusOrdemServicoEnum.DEFINICAO.value
    )

    prioridade = models.CharField(
        max_length=20,
        choices=[
            (item.value, item.value)
            for item in PrioridadeOrdemServicoEnum
        ],
        default=PrioridadeOrdemServicoEnum.NORMAL.value
    )

    # Definição
    tecnico_responsavel = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        related_name="ordens_servico_para_execucao",
        blank=True,
        null=True
    )

    data_prevista = models.DateField(
        blank=True,
        null=True
    )

    observacoes_definicao = models.TextField(
        max_length=1000,
        blank=True
    )

    # Datas
    criado_em = models.DateTimeField(
        auto_now_add=True
    )

    definido_em = models.DateTimeField(
        blank=True,
        null=True
    )

    # Primeiro início da execução.
    iniciado_em = models.DateTimeField(
        blank=True,
        null=True
    )

    concluido_em = models.DateTimeField(
        blank=True,
        null=True
    )

    # Cancelamento
    cancelado_em = models.DateTimeField(
        blank=True,
        null=True
    )

    cancelado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ordens_servico_canceladas",
        blank=True,
        null=True
    )

    motivo_cancelamento = models.TextField(
        max_length=500,
        blank=True
    )

    class Meta:
        # As OS em aberto vêm antes das encerradas (concluídas e
        # canceladas). As em aberto seguem a ordem de atendimento:
        # urgentes primeiro, depois a data prevista (as sem data por
        # último) e a ordem de criação. As encerradas vêm da mais recente
        # para a mais antiga, pela data de conclusão ou de cancelamento;
        # num empate dessa data, valem os critérios das em aberto.
        # A prioridade tem um peso explícito, para não depender da ordem
        # alfabética dos valores. As condições são expressões, e não
        # filtros por palavra-chave, para a ordem valer também quando
        # outro model é ordenado pela OS.
        ordering = [
            # Em aberto antes das encerradas.
            models.Case(
                models.When(
                    In(
                        models.F("status"),
                        [
                            StatusOrdemServicoEnum.CONCLUIDA.value,
                            StatusOrdemServicoEnum.CANCELADA.value,
                        ]
                    ),
                    then=models.Value(1)
                ),
                default=models.Value(0)
            ).asc(),
            # Data de encerramento, vazia nas em aberto.
            models.Case(
                models.When(
                    Exact(
                        models.F("status"),
                        StatusOrdemServicoEnum.CONCLUIDA.value
                    ),
                    then=models.F("concluido_em")
                ),
                models.When(
                    Exact(
                        models.F("status"),
                        StatusOrdemServicoEnum.CANCELADA.value
                    ),
                    then=models.F("cancelado_em")
                )
            ).desc(nulls_last=True),
            # Ordem de atendimento.
            models.Case(
                models.When(
                    Exact(
                        models.F("prioridade"),
                        PrioridadeOrdemServicoEnum.URGENTE.value
                    ),
                    then=models.Value(0)
                ),
                default=models.Value(1)
            ).asc(),
            models.F("data_prevista").asc(nulls_last=True),
            "criado_em",
            "id"
        ]

        permissions = [
            (
                "definir_ordem_servico",
                "Pode definir ordem de serviço"
            ),
            (
                "executar_ordem_servico",
                "Pode executar ordem de serviço"
            ),
            (
                "cancelar_ordem_servico",
                "Pode cancelar ordem de serviço"
            ),
            (
                "ver_todas_ordens_servico",
                "Pode ver todas as ordens de serviço"
            ),
        ]

    def __str__(self):
        return f"Ordem de serviço #{self.pk}"

    def tempo_efetivo_execucao(self):
        """
        Tempo em execução, pelo histórico: a soma dos períodos que começam
        num início ou numa retomada e terminam no registro seguinte de
        pausa, conclusão ou cancelamento. O período ainda aberto, com a OS
        em execução, conta até agora.
        """
        abrem_periodo = {
            AcaoHistoricoOrdemServicoEnum.INICIO.value,
            AcaoHistoricoOrdemServicoEnum.RETOMADA.value,
        }

        fecham_periodo = {
            AcaoHistoricoOrdemServicoEnum.PAUSA.value,
            AcaoHistoricoOrdemServicoEnum.CONCLUSAO.value,
            AcaoHistoricoOrdemServicoEnum.CANCELAMENTO.value,
        }

        total = timedelta()
        inicio_periodo = None

        # Na ordem de gravação, que é a ordem das ações, para o cálculo não
        # depender do relógio do servidor. Um período nunca soma menos que
        # zero. A ordem é feita aqui, e não no banco, para usar o histórico
        # já carregado, quando houver, sem uma consulta por OS.
        for registro in sorted(self.historico.all(), key=attrgetter("id")):
            if registro.acao in abrem_periodo:
                inicio_periodo = registro.registrado_em

            elif (
                registro.acao in fecham_periodo
                and inicio_periodo is not None
            ):
                total += max(
                    registro.registrado_em - inicio_periodo,
                    timedelta()
                )
                inicio_periodo = None

        if inicio_periodo is not None:
            total += max(
                timezone.now() - inicio_periodo,
                timedelta()
            )

        return total


class HistoricoOrdemServico(HistoricoBase):
    ordem_servico = models.ForeignKey(
        OrdemServico,
        on_delete=models.CASCADE,
        related_name="historico"
    )

    # Vazio na criação, que não tem status anterior.
    status_anterior = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in StatusOrdemServicoEnum
        ],
        blank=True
    )

    status_novo = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in StatusOrdemServicoEnum
        ]
    )

    acao = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in AcaoHistoricoOrdemServicoEnum
        ]
    )

    # Só na pausa.
    motivo_pausa = models.CharField(
        max_length=30,
        choices=[
            (item.value, item.value)
            for item in MotivoPausaEnum
        ],
        blank=True
    )

    # Motivo da redefinição, da pausa ou do cancelamento.
    descricao = models.TextField(
        max_length=500,
        blank=True
    )

    def __str__(self):
        return (
            f"{self.acao} "
            f"- Ordem de serviço #{self.ordem_servico_id}"
        )


class ConclusaoOrdemServico(models.Model):
    """
    Relatório do serviço: a descrição da solução e as observações do
    técnico responsável.
    """

    ordem_servico = models.OneToOneField(
        OrdemServico,
        on_delete=models.CASCADE,
        related_name="conclusao"
    )

    descricao_solucao = models.TextField(
        max_length=2000,
        blank=True
    )

    observacoes = models.TextField(
        max_length=1000,
        blank=True
    )

    # Nulos até o primeiro salvamento da Conclusão.
    atualizado_em = models.DateTimeField(
        blank=True,
        null=True
    )

    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="conclusoes_ordens_servico_atualizadas",
        blank=True,
        null=True
    )

    def __str__(self):
        return (
            f"Conclusão "
            f"- Ordem de serviço #{self.ordem_servico_id}"
        )

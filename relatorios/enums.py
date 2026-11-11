from enum import Enum


class ModoRelatorioEnum(Enum):
    SINTETICO = "SINTETICO"
    ANALITICO = "ANALITICO"


# Situação do orçamento nos números: VENCIDO no lugar do status, quando a
# proposta a enviar ou aguardando aprovação passou da validade.
class StatusRelatorioOrcamentoEnum(Enum):
    A_ENVIAR = "A_ENVIAR"
    AGUARDANDO_APROVACAO = "AGUARDANDO_APROVACAO"
    VENCIDO = "VENCIDO"
    APROVADO = "APROVADO"
    REPROVADO = "REPROVADO"


class PainelInicioEnum(Enum):
    GERAL = "GERAL"
    TECNICO = "TECNICO"


class TipoItemAtencaoEnum(Enum):
    ORCAMENTO = "ORCAMENTO"
    ORDEM_SERVICO = "ORDEM_SERVICO"

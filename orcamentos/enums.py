from enum import Enum

class StatusOrcamentoEnum(Enum):
    RASCUNHO = "RASCUNHO"
    DEFINICAO_TECNICA = "DEFINICAO_TECNICA"
    AVALIACAO_TECNICA = "AVALIACAO_TECNICA"
    PRECIFICACAO = "PRECIFICACAO"
    A_ENVIAR = "A_ENVIAR"
    AGUARDANDO_APROVACAO = "AGUARDANDO_APROVACAO"
    APROVADO = "APROVADO"
    REPROVADO = "REPROVADO"


class MotivoRascunhoEnum(Enum):
    AGUARDANDO_INFORMACOES = "AGUARDANDO_INFORMACOES"
    PESQUISA = "PESQUISA"
    ANALISE = "ANALISE"
    MONTAGEM_PROPOSTA = "MONTAGEM_PROPOSTA"
    OUTRO = "OUTRO"


class MotivoReprovacaoEnum(Enum):
    PRECO = "PRECO"
    PRAZO = "PRAZO"
    CONCORRENTE = "CONCORRENTE"
    DESISTENCIA = "DESISTENCIA"
    OUTRO = "OUTRO"


class TipoPrecoItemOrcamentoEnum(Enum):
    FIXO = "FIXO"
    AVALIACAO = "AVALIACAO"


class UnidadeMedidaEnum(Enum):
    UNIDADE = "UNIDADE"
    METRO = "METRO"
    METRO_QUADRADO = "METRO_QUADRADO"
    QUILOMETRO = "QUILOMETRO"
    HORA = "HORA"
    DIA = "DIA"
    SERVICO_COMPLETO = "SERVICO_COMPLETO"


class FormaEnvioOrcamentoEnum(Enum):
    EMAIL = "EMAIL"
    MANUAL = "MANUAL"


class AcaoHistoricoOrcamentoEnum(Enum):
    CRIACAO = "CRIACAO"
    AVANCO = "AVANCO"
    REATRIBUICAO_AVALIADOR = "REATRIBUICAO_AVALIADOR"
    ENVIO = "ENVIO"
    DECISAO = "DECISAO"
    REATIVACAO = "REATIVACAO"

    # Reservada para a aprovação de orçamento reprovado; ainda não há
    # transição que a use.
    APROVACAO_APOS_REPROVACAO = "APROVACAO_APOS_REPROVACAO"


# Motivo pelo qual um item FIXO mantém o preço na reativação.
class AvisoReativacaoItemEnum(Enum):
    SERVICO_INATIVO = "SERVICO_INATIVO"
    SERVICO_INCOMPATIVEL = "SERVICO_INCOMPATIVEL"

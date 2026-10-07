from enum import Enum


class TipoPrecoServicoEnum(Enum):
    FIXO = "FIXO"
    AVALIACAO = "AVALIACAO"


class UnidadeMedidaServicoEnum(Enum):
    UNIDADE = "UNIDADE"
    METRO = "METRO"
    METRO_QUADRADO = "METRO_QUADRADO"
    QUILOMETRO = "QUILOMETRO"
    HORA = "HORA"
    DIA = "DIA"

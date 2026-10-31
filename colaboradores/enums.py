from enum import Enum

class CargoAcessoEnum(Enum):
    ATENDENTE = "ATENDENTE"
    GESTOR = "GESTOR"
    TECNICO = "TECNICO"

# Grupo de perfil de cada cargo com acesso ao sistema, com os mesmos nomes do
# CargoAcessoEnum.
class GrupoPerfilEnum(Enum):
    ATENDENTE = "Atendente"
    GESTOR = "Gestor"
    TECNICO = "Técnico"

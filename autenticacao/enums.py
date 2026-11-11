from enum import Enum

# Motivo pelo qual o usuário de um colaborador deixa de entrar no sistema,
# com a mensagem mostrada a ele. O código da recusa é o nome em minúsculas.
class MotivoBloqueioEnum(Enum):
    USUARIO_INATIVO = "Este usuário foi desativado no sistema."
    USUARIO_SEM_ACESSO = "Este usuário não possui acesso ao sistema."


# Situação do usuário que o login devolve quando ele precisa agir antes de
# entrar no sistema.
class StatusUsuarioEnum(Enum):
    ALTERAR_SENHA_PENDENTE = "ALTERAR_SENHA_PENDENTE"

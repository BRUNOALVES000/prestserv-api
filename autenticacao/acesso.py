from rest_framework_simplejwt.exceptions import AuthenticationFailed

from autenticacao.enums import MotivoBloqueioEnum


def obter_motivo_bloqueio(usuario):
    """
    Devolve o motivo pelo qual o usuário não pode entrar no sistema, ou None
    se ele puder.

    O bloqueio vem do colaborador vinculado: inativo ou sem acesso ao
    sistema, nessa ordem. O usuário sem colaborador, como o superusuário,
    não é bloqueado. O usuário desativado já é recusado antes, pelo login e
    pelo SimpleJWT.
    """
    if not hasattr(usuario, "colaborador"):
        return None

    colaborador = usuario.colaborador

    if not colaborador.ativo:
        return MotivoBloqueioEnum.USUARIO_INATIVO

    if not colaborador.acesso_sistema:
        return MotivoBloqueioEnum.USUARIO_SEM_ACESSO

    return None


def recusar_token_bloqueado(usuario):
    """
    Recusa com 401 o token do usuário bloqueado, na requisição e na
    renovação, mesmo que o token tenha sido emitido antes do bloqueio. A
    resposta traz a mensagem e o código do motivo.
    """
    motivo = obter_motivo_bloqueio(usuario)

    if motivo is not None:
        raise AuthenticationFailed(
            motivo.value,
            code=motivo.name.lower()
        )


def montar_dados_usuario(usuario):
    """
    Monta os dados do usuário devolvidos no login e no meu perfil, com a
    lista ordenada das permissões dele, diretas e de grupo. O superusuário
    recebe todas as permissões cadastradas. O cargo serve só para exibição:
    o que o usuário pode fazer vem da lista.
    """
    colaborador = (
        usuario.colaborador
        if hasattr(usuario, "colaborador")
        else None
    )

    return {
        "id": usuario.id,
        "nome": (
            usuario.first_name
            or usuario.username
        ),
        "email": usuario.email,
        "colaborador_id": (
            colaborador.id
            if colaborador
            else None
        ),
        "colaborador_cargo": (
            colaborador.cargo
            if colaborador
            else None
        ),
        "permissoes": sorted(usuario.get_all_permissions()),
    }

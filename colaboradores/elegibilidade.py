from colaboradores.enums import CargoAcessoEnum


# Cargos que podem assumir a avaliação técnica do orçamento e a execução
# da ordem de serviço.
CARGOS_ELEGIVEIS = frozenset({
    CargoAcessoEnum.TECNICO.value,
    CargoAcessoEnum.GESTOR.value,
})


def obter_mensagem_inelegibilidade(
    colaborador,
    papel,
    permissao,
    mensagem_cargo,
    mensagem_permissao
):
    """
    Confere se o colaborador pode assumir um papel no fluxo, como o de
    avaliador do orçamento, e devolve a mensagem do primeiro requisito que
    ele não cumpre, ou None se ele for elegível.

    A ordem das checagens é fixa: ativo, acesso ao sistema, usuário
    vinculado, usuário ativo, cargo e, por último, a permissão do papel.
    """
    if not colaborador.ativo:
        return f"O {papel} está inativo."

    if not colaborador.acesso_sistema:
        return f"O {papel} não possui acesso ao sistema."

    if colaborador.usuario is None:
        return f"O {papel} não possui usuário vinculado."

    if not colaborador.usuario.is_active:
        return f"O usuário vinculado ao {papel} está inativo."

    if colaborador.cargo not in CARGOS_ELEGIVEIS:
        return mensagem_cargo

    if not colaborador.usuario.has_perm(permissao):
        return mensagem_permissao

    return None

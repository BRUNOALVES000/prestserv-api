from .enums import StatusOrdemServicoEnum


def filtrar_ordens_servico_visiveis(queryset, usuario):
    """
    Restringe o queryset às ordens de serviço que o usuário pode ver.

    Quem pode ver todas as ordens de serviço, como o gestor e o atendente,
    recebe o queryset inteiro. Os demais, como o técnico, veem só as ordens
    de serviço em que são o técnico responsável atual, fora da definição,
    inclusive as concluídas e as canceladas: substituídos numa redefinição,
    deixam de vê-las. A comparação é pelo usuário, e não pelo colaborador,
    então o usuário sem colaborador não vê nenhuma.
    """
    if usuario.has_perm("ordens_servico.ver_todas_ordens_servico"):
        return queryset

    return queryset.filter(
        tecnico_responsavel__usuario=usuario,
    ).exclude(
        status=StatusOrdemServicoEnum.DEFINICAO.value,
    )


class VisibilidadeOrdemServicoMixin:
    """
    Dá à view o queryset só com as ordens de serviço que o usuário da
    requisição pode ver: fora dele, a busca pelo id responde 404, antes das
    validações da ação. Vem antes da classe da view na herança, para valer
    também nas views genéricas. O atributo queryset continua na view, porque
    o PermissaoPadraoGlobal lê o model dele.
    """

    def get_queryset(self):
        return filtrar_ordens_servico_visiveis(
            self.queryset.all(),
            self.request.user
        )

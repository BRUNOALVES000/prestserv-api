from .enums import StatusOrcamentoEnum


def filtrar_orcamentos_visiveis(queryset, usuario):
    """
    Restringe o queryset aos orçamentos que o usuário pode ver.

    Quem pode ver todos os orçamentos, como o gestor e o atendente, recebe o
    queryset inteiro. Os demais, como o técnico, veem só os orçamentos em
    avaliação técnica em que são o avaliador responsável: substituídos numa
    reatribuição, ou depois de concluída a avaliação, deixam de vê-los. A
    comparação é pelo usuário, e não pelo colaborador, então o usuário sem
    colaborador não vê nenhum.
    """
    if usuario.has_perm("orcamentos.ver_todos_orcamentos"):
        return queryset

    return queryset.filter(
        status=StatusOrcamentoEnum.AVALIACAO_TECNICA.value,
        avaliador_responsavel__usuario=usuario,
    )


class VisibilidadeOrcamentoMixin:
    """
    Dá à view o queryset só com os orçamentos que o usuário da requisição
    pode ver: fora dele, a busca pelo id responde 404, antes das validações
    da ação. Vem antes da classe da view na herança, para valer também nas
    views genéricas. O atributo queryset continua na view, porque o
    PermissaoPadraoGlobal lê o model dele.
    """

    def get_queryset(self):
        return filtrar_orcamentos_visiveis(
            self.queryset.all(),
            self.request.user
        )

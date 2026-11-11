from rest_framework import permissions


class PermissaoVerRelatorios(permissions.BasePermission):
    """
    Só quem tem a permissão de ver os relatórios gerenciais passa, como o
    gestor. Fica antes da validação dos filtros, que só vale para quem pode
    ver o relatório.
    """

    message = "O usuário não possui permissão para ver os relatórios."

    def has_permission(self, request, view):
        return request.user.has_perm("relatorios.ver_relatorios")

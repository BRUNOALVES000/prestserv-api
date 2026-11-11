from django.db import models


class Relatorio(models.Model):
    """
    Sem tabela: guarda só a permissão de ver os relatórios gerenciais.
    Os relatórios leem os orçamentos e as ordens de serviço.
    """

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("ver_relatorios", "Pode ver os relatórios gerenciais"),
        ]

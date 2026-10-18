from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class HistoricoBase(models.Model):
    """
    Campos comuns aos históricos de status: quem registrou, quando e os
    dados extras da ação, em ordem cronológica.

    Cada histórico declara a ligação com o próprio objeto, os status, a
    ação (com os valores do seu módulo) e os campos que só ele tem.
    """

    # Um nome reverso por app. O histórico que já tinha outro nome
    # redeclara o campo.
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="historicos_%(app_label)s"
    )

    registrado_em = models.DateTimeField(
        auto_now_add=True
    )

    dados = models.JSONField(
        default=dict,
        blank=True,
        encoder=DjangoJSONEncoder
    )

    class Meta:
        abstract = True

        ordering = [
            "registrado_em",
            "id"
        ]

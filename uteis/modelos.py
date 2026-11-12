from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from .enums import UfEnum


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


class PessoaBase(models.Model):
    """
    Campos comuns às pessoas do cadastro, o cliente e o colaborador.

    A API não apaga o cadastro: a inativação é lógica, pelo campo ativo.

    O documento é o CPF ou o CNPJ. O colaborador o redeclara com 11
    caracteres, porque nele o documento é só o CPF.
    """

    nome = models.CharField(
        max_length=200
    )

    documento = models.CharField(
        max_length=20,
        unique=True
    )

    email = models.EmailField(
        max_length=200,
        blank=True,
        null=True
    )

    telefone = models.CharField(
        max_length=20
    )

    data_cadastro = models.DateTimeField(
        auto_now_add=True
    )

    ativo = models.BooleanField(
        default=True
    )

    class Meta:
        abstract = True

        ordering = ["id"]

    def __str__(self):
        return self.nome


class EnderecoBase(models.Model):
    """
    Campos comuns aos endereços do cliente e do colaborador, com o
    complemento opcional.

    Cada endereço declara a ligação com a própria pessoa. A ordem pelo
    id fica só no endereço do cliente, porque o colaborador tem um
    endereço só.
    """

    cep = models.CharField(
        max_length=8
    )

    logradouro = models.CharField(
        max_length=200
    )

    numero = models.CharField(
        max_length=10
    )

    complemento = models.CharField(
        max_length=200,
        blank=True,
        null=True
    )

    bairro = models.CharField(
        max_length=100
    )

    cidade = models.CharField(
        max_length=100
    )

    estado = models.CharField(
        max_length=2,
        choices=[
            (item.value, item.value)
            for item in UfEnum
        ]
    )

    class Meta:
        abstract = True

    def __str__(self):
        return f"{self.logradouro}, {self.numero} - {self.cidade}/{self.estado}"

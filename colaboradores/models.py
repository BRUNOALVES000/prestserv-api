from django.conf import settings
from django.db import models

from uteis.modelos import PessoaBase

class Colaborador(PessoaBase):
    '''
    CARGO_ACESSO = [
        ("ATENDENTE", "Atendente"),
        ("GESTOR", "Gestor"),
        ("TECNICO", "Técnico"),
    ]
    '''
    # Redeclarado com 11 caracteres, porque o colaborador tem só CPF.
    documento = models.CharField(max_length=11, unique=True)

    acesso_sistema = models.BooleanField(default=False)
    alterar_senha_pendente = models.BooleanField(default=False)
    cargo = models.CharField(max_length=100)

    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="colaborador",
        blank=True,
        null=True,
    )

class EnderecoColaborador(models.Model):
    colaborador = models.OneToOneField(
        Colaborador,
        on_delete=models.CASCADE,
        related_name="endereco",
    )

    cep = models.CharField(max_length=8)
    logradouro = models.CharField(max_length=200)
    numero = models.CharField(max_length=10)
    complemento = models.CharField(max_length=200, blank=True, null=True)
    bairro = models.CharField(max_length=100)
    cidade = models.CharField(max_length=100)
    estado = models.CharField(max_length=2)

    def __str__(self):
        return f"{self.logradouro}, {self.numero} - {self.cidade}/{self.estado}"

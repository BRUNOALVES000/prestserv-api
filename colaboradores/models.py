from django.conf import settings
from django.db import models

from uteis.modelos import EnderecoBase, PessoaBase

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

class EnderecoColaborador(EnderecoBase):
    colaborador = models.OneToOneField(
        Colaborador,
        on_delete=models.CASCADE,
        related_name="endereco",
    )

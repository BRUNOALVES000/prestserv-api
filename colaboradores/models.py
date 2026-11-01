from django.conf import settings
from django.db import models

class Colaborador(models.Model):
    '''
    CARGO_ACESSO = [
        ("ATENDENTE", "Atendente"),
        ("GESTOR", "Gestor"),
        ("TECNICO", "Técnico"),
    ]
    '''
    nome = models.CharField(max_length=200)
    documento = models.CharField(max_length=11, unique=True)
    telefone = models.CharField(max_length=20)
    email = models.EmailField(max_length=200, blank=True, null=True)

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

    data_cadastro = models.DateTimeField(auto_now_add=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.nome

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

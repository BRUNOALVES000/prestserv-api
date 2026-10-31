from django.db import models
from .enums import TipoPrecoServicoEnum, UnidadeMedidaServicoEnum


class Servico(models.Model): 
    nome = models.CharField(max_length=200)
    descricao = models.TextField(max_length=500, blank=True)
    tipo_preco = models.CharField(
        max_length=20,
        choices=[
            (
                item.value,
                item.value
            )
            for item in TipoPrecoServicoEnum
        ],
        default=TipoPrecoServicoEnum.FIXO.value
    )
    preco = models.DecimalField(max_digits=9, decimal_places=2, blank=True, null=True)
    unidade_medida = models.CharField(
        max_length=30,
        choices=[
            (
                item.value,
                item.value
            )
            for item in UnidadeMedidaServicoEnum
        ],
        blank=True,
        null=True
    )
    ativo = models.BooleanField(default=True)
    data_cadastro = models.DateTimeField(auto_now_add=True)


    class Meta:
        ordering = ["nome"]
        verbose_name = "Serviço"
        verbose_name_plural = "Serviços"
        permissions = [
            ("ver_precos_servico", "Pode ver os preços do catálogo de serviços"),
        ]


    def __str__(self):
        return self.nome

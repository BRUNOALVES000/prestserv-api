from django.db import models

from uteis.modelos import EnderecoBase, PessoaBase

from .enums import TipoEnderecoEnum


class Cliente(PessoaBase):
    """
    Os campos vêm da PessoaBase. Os endereços, um ou mais, ficam no
    EnderecoCliente, pela relação enderecos.
    """

    
class EnderecoCliente(EnderecoBase):
    tipo = models.CharField(
        max_length=3,
        choices=[
            (item.value, item.value)
            for item in TipoEnderecoEnum
        ],
        default=TipoEnderecoEnum.RESIDENCIAL.value
    )
    cliente = models.ForeignKey(
        'Cliente',
        on_delete=models.CASCADE,
        related_name='enderecos',
        null=False, blank=False
    )

    class Meta:
        ordering = ['id']

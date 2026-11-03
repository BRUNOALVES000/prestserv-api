from django.db import models

from uteis.modelos import EnderecoBase, PessoaBase


class Cliente(PessoaBase):
    """
    Os campos vêm da PessoaBase. Os endereços, um ou mais, ficam no
    EnderecoCliente, pela relação enderecos.
    """

    
class EnderecoCliente(EnderecoBase):
    TIPO_ENDERECO = [('RES', 'Residencial'), ('COM', 'Comercial')]
    tipo = models.CharField(max_length=3, choices=TIPO_ENDERECO, default='RES')
    cliente = models.ForeignKey(
        'Cliente',
        on_delete=models.CASCADE,
        related_name='enderecos',
        null=False, blank=False
    )

    class Meta:
        ordering = ['id']

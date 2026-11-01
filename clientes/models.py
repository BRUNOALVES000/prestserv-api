from django.db import models


class Cliente(models.Model):
    nome = models.CharField(max_length=200)
    documento = models.CharField(max_length=20, unique=True, blank=False, null=False)
    email = models.EmailField(max_length=200, blank=True, null=True)
    telefone = models.CharField(max_length=20)
    data_cadastro = models.DateTimeField(auto_now_add=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ['id']
    
    def __str__(self):
        return self.nome

    
class EnderecoCliente(models.Model):
    TIPO_ENDERECO = [('RES', 'Residencial'), ('COM', 'Comercial')]
    tipo = models.CharField(max_length=3, choices=TIPO_ENDERECO, default='RES')
    logradouro = models.CharField(max_length=200)
    numero = models.CharField(max_length=10)
    complemento= models.CharField(max_length=200)
    bairro = models.CharField(max_length=100)
    cidade = models.CharField(max_length=100)
    estado = models.CharField(max_length=2)
    cep = models.CharField(max_length=8)
    cliente = models.ForeignKey(
        'Cliente',
        on_delete=models.CASCADE,
        related_name='enderecos',
        null=False, blank=False
    )

    class Meta:
        ordering = ['id']
        
    def __str__(self):
        return f"{self.logradouro}, {self.numero} - {self.cidade}/{self.estado}"
    

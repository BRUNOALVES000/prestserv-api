from rest_framework import serializers
from .models import Cliente, EnderecoCliente
from uteis.serializadores import UfField
from uteis.validacao import (
    criar_com_documento_unico,
    validacao_cep,
    validacao_documento_cadastro,
    validacao_telefone,
)

MENSAGEM_DOCUMENTO_ALTERADO = (
    "O documento (CPF/CNPJ) não pode ser alterado após o cadastro."
)
MENSAGEM_DOCUMENTO_DUPLICADO = (
    "Este número de documento (CPF/CNPJ) já está cadastrado"
)

def _endereco_preenchido(endereco_dados):
    # O complemento é opcional. Os demais valores enviados não podem vir
    # vazios.
    return all(
        valor
        for campo, valor in endereco_dados.items()
        if campo != "complemento"
    )

class EnderecoClienteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    # A entrada aceita a máscara; o validate_cep grava só os 8 dígitos.
    cep = serializers.CharField(max_length=10)
    estado = UfField()
    
    class Meta:
        model = EnderecoCliente
        # A lista explícita mantém a ordem das chaves, com o cep declarado.
        fields = (
            "id",
            "tipo",
            "logradouro",
            "numero",
            "complemento",
            "bairro",
            "cidade",
            "estado",
            "cep",
            "cliente",
        )
        read_only_fields = ('cliente',)

    def validate_cep(self, valor):
        return validacao_cep(valor)


class ClienteSerializer(serializers.ModelSerializer):
    enderecos = EnderecoClienteSerializer(many=True)
    documento = serializers.CharField(max_length=20)
    
    class Meta:
        model = Cliente
        fields = '__all__'
        '''
        extra_kwargs = {
            'documento': {
                'error_messages': {
                    'unique': 'Este número de documento (CPF/CNPJ) já está cadastrado'
                }
            }
        }
        '''

    def validate_documento(self, valor):
        return validacao_documento_cadastro(
            valor,
            Cliente.objects.all(),
            self.instance,
            MENSAGEM_DOCUMENTO_ALTERADO,
            MENSAGEM_DOCUMENTO_DUPLICADO,
        )

    def validate_telefone(self, valor):
        return validacao_telefone(valor)

    def create(self, dados_validados):
        enderecos_dados = dados_validados.pop('enderecos', [])
        
        #cliente = Cliente.objects.create(**dados_validados)
        # --Permite criação de cliente sem endereço--
        #if not enderecos_dados:
        #    return cliente
        
        # Cliente deve possuir pelo menos 1 endereço
        if not enderecos_dados:
            raise serializers.ValidationError({
                "enderecos": "O cliente deve possuir pelo menos um endereço."
            })

        cliente = criar_com_documento_unico(
            Cliente,
            dados_validados,
            MENSAGEM_DOCUMENTO_DUPLICADO
        )
    
        for endereco_dados in enderecos_dados:
            if not _endereco_preenchido(endereco_dados):
                raise serializers.ValidationError({
                    "enderecos": "Todos os campos do endereço são obrigatórios."
                })
            EnderecoCliente.objects.create(cliente=cliente, **endereco_dados)
            
        return cliente

    def update(self, instancia, dados_validados):
        enderecos_dados = dados_validados.pop('enderecos', None)

        dados_validados.pop('documento', None)

        #print("\n\n===> ENDEREÇOS RECEBIDOS NO UPDATE:")
        #print(enderecos_dados)
        
        for chave, valor in dados_validados.items():
            setattr(instancia, chave, valor)
        instancia.save()
        
        if enderecos_dados is None:
            return instancia
        
        if len(enderecos_dados) == 0:
            raise serializers.ValidationError({
                "enderecos": "O cliente deve possuir pelo menos um endereço."
            })
        
        enderecos_existentes = {
            endereco.id: endereco for endereco in instancia.enderecos.all()
        }

        ids_mantidos = set()

        for endereco_dados in enderecos_dados:
            endereco_id = endereco_dados.get('id')

            if endereco_id and endereco_id in enderecos_existentes:
                endereco_instancia = enderecos_existentes[endereco_id]
                for chave, valor in endereco_dados.items():
                    if chave != "id":
                        setattr(endereco_instancia, chave, valor)
                endereco_instancia.save()
                ids_mantidos.add(endereco_instancia.id)

            else:
                if not _endereco_preenchido(endereco_dados):
                    raise serializers.ValidationError({
                        "enderecos": "Todos os campos do endereço são obrigatórios." 
                    })
                novo_endereco = EnderecoCliente.objects.create(cliente=instancia, **endereco_dados)
                ids_mantidos.add(novo_endereco.id)

        instancia.enderecos.exclude(id__in=ids_mantidos).delete()
        
        return instancia

class ClienteListaSerializer(serializers.ModelSerializer):
    
    class Meta:
        model = Cliente
        fields = ('id', 'nome','telefone', 'ativo')

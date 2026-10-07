from rest_framework import serializers
from rest_framework.validators import UniqueValidator
from .models import Cliente, EnderecoCliente
from uteis.validacao import validacao_cpf_cnpj

class EnderecoClienteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)
    
    class Meta:
        model = EnderecoCliente
        fields = '__all__'
        read_only_fields = ('cliente',)


class ClienteSerializer(serializers.ModelSerializer):
    enderecos = EnderecoClienteSerializer(many=True)
    documento = serializers.CharField(
        validators=[
            validacao_cpf_cnpj,
            UniqueValidator(
                queryset=Cliente.objects.all(),
                message='Este número de documento (CPF/CNPJ) já está cadastrado'
            )
        ]
    )
    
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
        if self.instance and self.instance.documento != valor:
            raise serializers.ValidationError("O documento (CPF/CNPJ) não pode ser alterado após o cadastro.")
        return valor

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

        cliente = Cliente.objects.create(**dados_validados)
    
        for endereco_dados in enderecos_dados:
            if not all(endereco_dados.values()):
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
                if not all(endereco_dados.values()):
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

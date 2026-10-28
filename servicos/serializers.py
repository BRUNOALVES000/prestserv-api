from rest_framework import serializers
from uteis.serializadores import CamposRestritosMixin
from .enums import TipoPrecoServicoEnum
from .models import Servico

# Sem esta permissão, o preço do serviço não vem na resposta.
PERMISSAO_VER_PRECOS = "servicos.ver_precos_servico"


class ServicoListaSerializer(
    CamposRestritosMixin,
    serializers.ModelSerializer
):
    '''
    tipo_preco_display = serializers.CharField(
        source="get_tipo_preco_display",
        read_only=True
    )

    unidade_medida_display = serializers.CharField(
        source="get_unidade_medida_display",
        read_only=True
    )
    '''

    permissao_campos_restritos = PERMISSAO_VER_PRECOS

    campos_restritos = ("preco",)

    class Meta:
        model = Servico

        fields = (
            "id",
            "nome",
            "descricao",
            "tipo_preco",
            #"tipo_preco_display",
            "preco",
            "unidade_medida",
            #"unidade_medida_display",
            "ativo",
        )

class ServicoSerializer(
    CamposRestritosMixin,
    serializers.ModelSerializer
):
    '''
    tipo_preco_display = serializers.CharField(
        source="get_tipo_preco_display",
        read_only=True
    )

    unidade_medida_display = serializers.CharField(
        source="get_unidade_medida_display",
        read_only=True
    )
    '''

    # Vale também nas respostas do cadastro e da edição.
    permissao_campos_restritos = PERMISSAO_VER_PRECOS

    campos_restritos = ("preco",)

    class Meta:
        model = Servico

        fields = (
            "id",
            "nome",
            "descricao",
            "tipo_preco",
            #"tipo_preco_display",
            "preco",
            "unidade_medida",
            #"unidade_medida_display",
            "ativo",
            "data_cadastro",
        )
        read_only_fields = (
            "id",
            "data_cadastro",
        )

    def validate(self, dados):
        if "tipo_preco" in dados:
            tipo_preco = dados["tipo_preco"]
        elif self.instance:
            tipo_preco = self.instance.tipo_preco
        else:
            tipo_preco = TipoPrecoServicoEnum.FIXO.value

        if "nome" in dados:
            nome = str(dados["nome"] or "").strip()

            if not nome:
                raise serializers.ValidationError({
                    "nome": "O nome do serviço é obrigatório."
                })

            dados["nome"] = nome

        if "descricao" in dados:
            descricao = str(dados["descricao"] or "").strip()
            dados["descricao"] = descricao

        if tipo_preco == TipoPrecoServicoEnum.AVALIACAO.value:
            dados["preco"] = None
            dados["unidade_medida"] = None

        elif tipo_preco == TipoPrecoServicoEnum.FIXO.value:
            if "preco" in dados:
                preco = dados["preco"]
            elif self.instance:
                preco = self.instance.preco
            else:
                preco = None

            if "unidade_medida" in dados:
                unidade_medida = dados["unidade_medida"]
            elif self.instance:
                unidade_medida = self.instance.unidade_medida
            else:
                unidade_medida = None

            if preco is None:
                raise serializers.ValidationError({
                    "preco": "Preço obrigatório para serviço com preço fixo."
                })

            if preco <= 0:
                raise serializers.ValidationError({
                    "preco": "Preço deve ser maior que zero."
                })

            if not unidade_medida:
                raise serializers.ValidationError({
                    "unidade_medida": "Unidade de medida obrigatória para serviço com preço fixo."
                })

        else:
            raise serializers.ValidationError({
                "tipo_preco": "Tipo de preço inválido."
            })

        return dados

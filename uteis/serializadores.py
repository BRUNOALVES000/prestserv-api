from rest_framework import serializers

from .enums import UfEnum


class CamposRestritosMixin:
    """
    Tira da resposta os campos restritos quando o usuário da requisição não
    tem a permissão que os libera. As chaves não vêm na resposta, em vez de
    virem como nulo, que se confundiria com um valor ainda não preenchido.
    Sem requisição no contexto, os campos também ficam de fora.

    O serializer declara a permissão, no formato app_label.codename, e os
    campos, e põe o mixin antes da classe do serializer na herança. Nos
    serializers aninhados, vale a requisição do serializer principal. Só a
    resposta muda: a entrada continua aceitando os mesmos campos.
    """

    permissao_campos_restritos = None

    campos_restritos = ()

    def to_representation(self, instancia):
        dados = super().to_representation(instancia)

        if not self._pode_ver_campos_restritos():
            for campo in self.campos_restritos:
                dados.pop(campo, None)

        return dados

    def _pode_ver_campos_restritos(self):
        request = self.context.get("request")

        if request is None:
            return False

        return request.user.has_perm(
            self.permissao_campos_restritos
        )


class UfField(serializers.ChoiceField):
    """
    UF do endereço, só com as siglas do UfEnum, em maiúsculas.

    Como o campo de texto, tira os espaços das pontas e recusa o valor vazio
    com a mensagem de campo em branco. Os demais valores fora da lista
    recebem a mensagem padrão da escolha inválida.
    """

    default_error_messages = {
        "blank": serializers.CharField.default_error_messages["blank"],
    }

    def __init__(self, **kwargs):
        kwargs.setdefault(
            "choices",
            [(item.value, item.value) for item in UfEnum]
        )
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if isinstance(data, str):
            data = data.strip()

            if not data:
                self.fail("blank")

        return super().to_internal_value(data)

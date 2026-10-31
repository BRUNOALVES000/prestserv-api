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

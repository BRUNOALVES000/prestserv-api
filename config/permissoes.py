from rest_framework import permissions

class PermissaoPadraoGlobal(permissions.BasePermission):
    
    def has_permission(self, request, view):
        
        #f'{app_name}.{action.name}_{model.name}'
        codigo_permissao = self.__obter_codigo_permissao(
            request=request,
            view=view,
        )
        if not codigo_permissao:
            return False
        return request.user.has_perm(codigo_permissao)
    
    def __obter_codigo_permissao(self, request, view):
        try:
            modelo = view.queryset.model._meta.model_name # Cliente
            app = view.queryset.model._meta.app_label # clientes
            metodo = request.method
            # A view pode fixar a ação, quando o método HTTP não diz qual é.
            acao = (
                getattr(view, "acao_permissao", None)
                or self.__obter_sufixo_acao(metodo)
            )
            return f'{app}.{acao}_{modelo}'
        except AttributeError:
            return None   
        
    def __obter_sufixo_acao(self, metodo):
        mapa_acao =  {
            'GET': 'view',
            'POST': 'add',
            'PUT': 'change',
            'PATCH': 'change',
            'OPTIONS': 'view',
            'HEAD': 'view',
        }
        return mapa_acao.get(metodo, '')

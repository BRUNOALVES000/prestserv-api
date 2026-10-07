from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from config.permissoes import PermissaoPadraoGlobal
from clientes.models import Cliente
from clientes.serializers import ClienteSerializer, ClienteListaSerializer


class ClienteListarCriarView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Cliente.objects.all()
    
    def get_serializer_class(self):
        if self.request.method == 'GET':
            return ClienteListaSerializer
        return ClienteSerializer
    
    
class ClienteDetalharAtualizarView(generics.RetrieveUpdateAPIView):
    http_method_names = ['get', 'patch']
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Cliente.objects.all()
    serializer_class = ClienteSerializer

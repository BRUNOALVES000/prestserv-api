from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from config.permissoes import PermissaoPadraoGlobal
from servicos.models import Servico
from servicos.serializers import ServicoSerializer, ServicoListaSerializer


class ServicoListarCriarView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Servico.objects.all()
    
    def get_serializer_class(self):
        if self.request.method == 'GET':
            return ServicoListaSerializer
        return ServicoSerializer
    
    
class ServicoDetalharAtualizarView(generics.RetrieveUpdateAPIView):
    http_method_names = ['get', 'patch']
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Servico.objects.all()
    serializer_class = ServicoSerializer

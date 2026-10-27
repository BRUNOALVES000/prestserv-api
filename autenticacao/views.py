from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from .serializers import GerarTokenSerializer, RedefinirSenhaPendenteSerializer, RenovarTokenSerializer


class GerarTokenView(TokenObtainPairView):
    serializer_class = GerarTokenSerializer


class RenovarTokenView(TokenRefreshView):
    serializer_class = RenovarTokenSerializer


class RedefinirSenhaPendenteView(APIView):
    # Rota pública: como nas rotas de token, o cabeçalho de autenticação não
    # é lido, e um token antigo ou recusado não impede a troca da senha.
    authentication_classes = ()
    permission_classes = (AllowAny,)

    def post(self, request):
        serializer = RedefinirSenhaPendenteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        serializer.save()

        return Response(
            {
                "detail": "Senha redefinida com sucesso. Faça login novamente."
            },
            status=status.HTTP_200_OK
        )

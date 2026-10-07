from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView
from .serializers import GerarTokenSerializer, RedefinirSenhaPendenteSerializer


class GerarTokenView(TokenObtainPairView):
    serializer_class = GerarTokenSerializer


class RedefinirSenhaPendenteView(APIView):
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

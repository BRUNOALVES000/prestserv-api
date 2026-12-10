from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView
from rest_framework.response import Response
from autenticacao.acesso import montar_dados_usuario
from config.permissoes import PermissaoPadraoGlobal
from colaboradores.models import Colaborador
from colaboradores.emails import enviar_credenciais_colaborador
from colaboradores.serializers import ColaboradorSerializer, ColaboradorListaSerializer, ColaboradorReenviarCredenciaisSerializer


class ColaboradorListarCriarView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset= Colaborador.objects.select_related("usuario", "endereco").all()

    def get_serializer_class(self):
        if self.request.method == "GET":
            return ColaboradorListaSerializer
        return ColaboradorSerializer

    def perform_create(self, serializer):
        colaborador = serializer.save()

        if colaborador.acesso_sistema and colaborador.usuario:
            enviar_credenciais_colaborador(
                colaborador,
                serializer.senha_provisoria
            )


class ColaboradorDetalharAtualizarView(generics.RetrieveUpdateAPIView):
    http_method_names = ["get", "patch"]
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Colaborador.objects.select_related("usuario", "endereco").all()
    serializer_class = ColaboradorSerializer

    def perform_update(self, serializer):
        acesso_anterior = serializer.instance.acesso_sistema

        colaborador = serializer.save()

        if not acesso_anterior and colaborador.acesso_sistema and colaborador.usuario:
            enviar_credenciais_colaborador(
                colaborador,
                serializer.senha_provisoria
            )


class ColaboradorReenviarCredenciaisView(APIView):
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Colaborador.objects.select_related("usuario", "endereco").all()
    # O reenvio redefine a senha do colaborador: é uma alteração, e não um
    # cadastro, então o PermissaoPadraoGlobal exige change_colaborador, e não
    # o add_colaborador de um POST comum. Vale para todos os métodos da rota.
    acao_permissao = "change"

    def post(self, request, pk):
        colaborador = get_object_or_404(Colaborador, pk=pk)
        #colaborador = get_object_or_404(self.queryset, pk=pk) # Aprobeitar o queryset

        serializer = ColaboradorReenviarCredenciaisSerializer(
            data={},
            context={"colaborador": colaborador}
        )

        serializer.is_valid(raise_exception=True)

        email_enviado = serializer.save()

        if not email_enviado:
            return Response(
                {"detail": "Credenciais redefinidas, mas houve uma falha no envio do e-mail."},
                status=status.HTTP_200_OK
            )

        return Response(
            {"detail": "Credenciais redefinidas e reenviadas com sucesso."},
            status=status.HTTP_200_OK
        )


class ColaboradorMeuPerfilView(APIView):
    # Os dados do próprio usuário logado, somente leitura: basta estar
    # autenticado, e o usuário sem colaborador recebe o colaborador nulo.
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        usuario = request.user

        dados = montar_dados_usuario(usuario)

        dados["colaborador"] = (
            ColaboradorSerializer(usuario.colaborador).data
            if hasattr(usuario, "colaborador")
            else None
        )

        return Response(dados, status=status.HTTP_200_OK)

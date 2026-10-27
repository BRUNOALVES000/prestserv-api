from django.db import transaction
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from rest_framework import exceptions, serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from autenticacao.acesso import obter_motivo_bloqueio, recusar_token_bloqueado

User = get_user_model()

class GerarTokenSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        dados = super().validate(attrs)

        usuario = self.user

        colaborador = (
            usuario.colaborador
            if hasattr(usuario, "colaborador")
            else None
        )

        if colaborador:
            motivo_bloqueio = obter_motivo_bloqueio(usuario)

            if motivo_bloqueio is not None:
                raise serializers.ValidationError(
                    {"detail": motivo_bloqueio.value},
                    code=motivo_bloqueio.name.lower()
                )

            if colaborador.alterar_senha_pendente:
                raise serializers.ValidationError(
                    {
                        "detail": "Alteração de senha obrigatória.",
                        "status_usuario": "ALTERAR_SENHA_PENDENTE",
                        "username": usuario.username,
                    },
                    code="alterar_senha_pendente"
                )

        dados["usuario"] = {
            "id": usuario.id,
            "nome": (
                usuario.first_name
                or usuario.username
            ),
            "email": usuario.email,
            "colaborador_id": (
                colaborador.id
                if colaborador
                else None
            ),
            "colaborador_cargo": (
                colaborador.cargo
                if colaborador
                else None
            ),
        }

        return dados


class RenovarTokenSerializer(TokenRefreshSerializer):
    """
    Renova o token de acesso como o serializer do SimpleJWT e recusa também
    o refresh do usuário cujo colaborador está inativo ou sem acesso ao
    sistema. O usuário apagado recebe a mesma resposta do usuário
    desativado, em vez de um erro 500.
    """

    def validate(self, attrs):
        refresh = self.token_class(attrs["refresh"])

        usuario = User.objects.filter(**{
            api_settings.USER_ID_FIELD: refresh.payload.get(
                api_settings.USER_ID_CLAIM
            )
        }).first()

        if not api_settings.USER_AUTHENTICATION_RULE(usuario):
            raise exceptions.AuthenticationFailed(
                self.error_messages["no_active_account"],
                "no_active_account"
            )

        recusar_token_bloqueado(usuario)

        return super().validate(attrs)


class RedefinirSenhaPendenteSerializer(serializers.Serializer):
    username = serializers.CharField()
    senha_atual = serializers.CharField(write_only=True)
    nova_senha = serializers.CharField(write_only=True)
    confirmar_nova_senha = serializers.CharField(write_only=True)

    def validate(self, dados):
        username = dados.get("username")
        senha_atual = dados.get("senha_atual")
        nova_senha = dados.get("nova_senha")
        confirmar_nova_senha = dados.get("confirmar_nova_senha")

        try:
            usuario = User.objects.get(username=username)
        except User.DoesNotExist:
            raise serializers.ValidationError(
                {"detail": "Credenciais inválidas."},
                code="credenciais_invalidas"
            )

        if not usuario.check_password(senha_atual):
            raise serializers.ValidationError(
                {"detail": "Credenciais inválidas."},
                code="credenciais_invalidas"
            )

        if not hasattr(usuario, "colaborador"):
            raise serializers.ValidationError(
                {"detail": "Usuário sem colaborador vinculado."},
                code="usuario_sem_colaborador"
            )

        if not usuario.colaborador.alterar_senha_pendente:
            raise serializers.ValidationError(
                {"detail": "Este usuário não possui alteração de senha pendente."},
                code="sem_pendencia"
            )

        if nova_senha != confirmar_nova_senha:
            raise serializers.ValidationError(
                {"confirmar_nova_senha": "As senhas não conferem."},
                code="senhas_nao_conferem"
            )

        if senha_atual == nova_senha:
            raise serializers.ValidationError(
                {"nova_senha": "A nova senha deve ser diferente da senha atual."},
                code="senhas_igual_atual"
            )

        try:
            validate_password(nova_senha, user=usuario)
        except ValidationError as erro:
            raise serializers.ValidationError({
                "nova_senha": list(erro.messages)
            })

        dados["usuario"] = usuario
        return dados

    @transaction.atomic
    def save(self):
        usuario = self.validated_data["usuario"]
        nova_senha = self.validated_data["nova_senha"]

        usuario.set_password(nova_senha)
        usuario.save()

        colaborador = usuario.colaborador
        colaborador.alterar_senha_pendente = False
        colaborador.save()

        return usuario

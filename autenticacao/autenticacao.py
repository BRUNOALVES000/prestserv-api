from rest_framework_simplejwt.authentication import JWTAuthentication

from autenticacao.acesso import recusar_token_bloqueado


class AutenticacaoJWT(JWTAuthentication):
    """
    Autenticação JWT de toda requisição. Mantém as recusas do SimpleJWT
    (usuário apagado ou desativado) e recusa também o token do usuário cujo
    colaborador está inativo ou sem acesso ao sistema.
    """

    def get_user(self, validated_token):
        usuario = super().get_user(validated_token)

        recusar_token_bloqueado(usuario)

        return usuario

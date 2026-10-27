from datetime import timedelta
from itertools import count

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from colaboradores.models import Colaborador
from orcamentos.tests.base import criar_colaborador, criar_usuario


Usuario = get_user_model()

_sequencia = count(1)

RECUSA_COLABORADOR_INATIVO = {
    "detail": "Este usuário foi desativado no sistema.",
    "code": "usuario_inativo",
}

RECUSA_COLABORADOR_SEM_ACESSO = {
    "detail": "Este usuário não possui acesso ao sistema.",
    "code": "usuario_sem_acesso",
}

# Respostas do próprio SimpleJWT, que continuam valendo. A da renovação vem
# sem o código.
RECUSA_USUARIO_DESATIVADO = {
    "detail": "Usuário está inativo",
    "code": "user_inactive",
}

RECUSA_USUARIO_NAO_ENCONTRADO = {
    "detail": "Usuário não encontrado",
    "code": "user_not_found",
}

RECUSA_RENOVACAO_SEM_CONTA_ATIVA = {
    "detail": "Nenhuma conta ativa encontrada para o token fornecido.",
}


# Com o hasher padrão, cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class BloqueioTokensTests(APITestCase):
    """
    Os tokens do colaborador inativo ou sem acesso ao sistema são recusados
    em toda requisição e na renovação, mesmo emitidos antes do bloqueio.

    Os testes usam tokens de verdade, porque o force_authenticate pula a
    autenticação. Os tokens são emitidos antes do bloqueio, como no uso
    real.
    """

    @classmethod
    def setUpTestData(cls):
        cls.permissao_ver_clientes = Permission.objects.get(
            content_type__app_label="clientes",
            codename="view_cliente",
        )

    def criar_usuario_colaborador(self, ver_clientes=True, **dados_colaborador):
        numero = next(_sequencia)

        usuario = criar_usuario(
            f"token{numero}@prestserv.test",
            f"Colaborador {numero}"
        )

        if ver_clientes:
            usuario.user_permissions.add(self.permissao_ver_clientes)

        colaborador = criar_colaborador(
            f"Colaborador {numero}",
            "TECNICO",
            usuario=usuario,
            **dados_colaborador
        )

        return usuario, colaborador

    def emitir_tokens(self, usuario):
        refresh = RefreshToken.for_user(usuario)

        return str(refresh.access_token), str(refresh)

    def requisitar(self, access):
        # Uma rota comum da API, que também exige uma permissão de model.
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

        return api.get(reverse("clientes-listar-criar"))

    def renovar(self, refresh):
        return APIClient().post(
            reverse("renovar_token"),
            {"refresh": refresh},
            format="json"
        )

    def alterar_colaborador(self, colaborador, **campos):
        # Direto no banco, como pelo Django admin: o usuário continua ativo.
        Colaborador.objects.filter(pk=colaborador.pk).update(**campos)

    def assertResposta(self, resposta, status_esperado, corpo=None):
        self.assertEqual(
            resposta.status_code,
            status_esperado,
            resposta.content.decode("utf-8", "replace")
        )

        if corpo is not None:
            self.assertEqual(resposta.json(), corpo)

    def assertAceito(self, access, refresh):
        self.assertResposta(self.requisitar(access), 200)

        renovacao = self.renovar(refresh)
        self.assertResposta(renovacao, 200)

        self.assertResposta(self.requisitar(renovacao.json()["access"]), 200)

    def assertRecusado(self, access, refresh, corpo):
        self.assertResposta(self.requisitar(access), 401, corpo)
        self.assertResposta(self.renovar(refresh), 401, corpo)

    def test_colaborador_ativo_com_acesso_e_aceito(self):
        usuario, _ = self.criar_usuario_colaborador()

        access, refresh = self.emitir_tokens(usuario)

        self.assertAceito(access, refresh)

    def test_colaborador_inativo_tem_os_tokens_recusados(self):
        usuario, colaborador = self.criar_usuario_colaborador()
        access, refresh = self.emitir_tokens(usuario)

        self.alterar_colaborador(colaborador, ativo=False)

        self.assertRecusado(access, refresh, RECUSA_COLABORADOR_INATIVO)

    def test_colaborador_sem_acesso_pelo_admin_tem_os_tokens_recusados(self):
        usuario, colaborador = self.criar_usuario_colaborador()
        access, refresh = self.emitir_tokens(usuario)

        self.alterar_colaborador(colaborador, acesso_sistema=False)

        self.assertTrue(Usuario.objects.get(pk=usuario.pk).is_active)
        self.assertRecusado(access, refresh, RECUSA_COLABORADOR_SEM_ACESSO)

    def test_colaborador_inativo_e_sem_acesso_recebe_a_recusa_do_inativo(self):
        usuario, colaborador = self.criar_usuario_colaborador()
        access, refresh = self.emitir_tokens(usuario)

        self.alterar_colaborador(
            colaborador,
            ativo=False,
            acesso_sistema=False
        )

        self.assertRecusado(access, refresh, RECUSA_COLABORADOR_INATIVO)

    def test_recusa_vem_antes_da_permissao_da_rota(self):
        usuario, colaborador = self.criar_usuario_colaborador(
            ver_clientes=False
        )
        access, _ = self.emitir_tokens(usuario)

        # Sem view_cliente, o colaborador ativo recebe o 403 da rota.
        self.assertResposta(self.requisitar(access), 403)

        self.alterar_colaborador(colaborador, ativo=False)

        self.assertResposta(
            self.requisitar(access),
            401,
            RECUSA_COLABORADOR_INATIVO
        )

    def test_acesso_retirado_pela_api_mantem_as_respostas_do_simplejwt(self):
        usuario, colaborador = self.criar_usuario_colaborador()
        access, refresh = self.emitir_tokens(usuario)

        usuario_cadastro = criar_usuario("cadastro.token@prestserv.test")
        usuario_cadastro.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="colaboradores",
                codename="change_colaborador",
            )
        )

        api = APIClient()
        api.force_authenticate(user=usuario_cadastro)

        # A retirada do acesso vem com um cargo livre e desativa o usuário.
        resposta = api.patch(
            reverse("colaboradores-detalhar-atualizar", args=[colaborador.id]),
            {"acesso_sistema": False, "cargo": "Auxiliar administrativo"},
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertFalse(Usuario.objects.get(pk=usuario.pk).is_active)

        self.assertResposta(
            self.requisitar(access),
            401,
            RECUSA_USUARIO_DESATIVADO
        )
        self.assertResposta(
            self.renovar(refresh),
            401,
            RECUSA_RENOVACAO_SEM_CONTA_ATIVA
        )

    def test_reativacao_volta_a_aceitar_os_mesmos_tokens(self):
        usuario, colaborador = self.criar_usuario_colaborador()
        access, refresh = self.emitir_tokens(usuario)

        self.alterar_colaborador(colaborador, ativo=False)

        self.assertResposta(
            self.requisitar(access),
            401,
            RECUSA_COLABORADOR_INATIVO
        )

        self.alterar_colaborador(colaborador, ativo=True)

        self.assertAceito(access, refresh)

    def test_superusuario_e_usuario_sem_colaborador_sao_aceitos(self):
        superusuario = Usuario.objects.create_superuser(
            username="super.token@prestserv.test",
            email="super.token@prestserv.test",
            password=None,
        )

        usuario_sem_colaborador = criar_usuario(
            "sem.colaborador.token@prestserv.test"
        )
        usuario_sem_colaborador.user_permissions.add(
            self.permissao_ver_clientes
        )

        for usuario in (superusuario, usuario_sem_colaborador):
            with self.subTest(usuario.username):
                access, refresh = self.emitir_tokens(usuario)

                self.assertAceito(access, refresh)

    def test_superusuario_vinculado_a_colaborador_inativo_e_recusado(self):
        # A recusa segue o colaborador, como no login.
        superusuario = Usuario.objects.create_superuser(
            username="super.inativo.token@prestserv.test",
            email="super.inativo.token@prestserv.test",
            password=None,
        )
        criar_colaborador(
            "Superusuário Inativo",
            "GESTOR",
            usuario=superusuario,
            ativo=False
        )

        access, refresh = self.emitir_tokens(superusuario)

        self.assertRecusado(access, refresh, RECUSA_COLABORADOR_INATIVO)

    def test_usuario_apagado_e_recusado_sem_erro_500(self):
        usuario, _ = self.criar_usuario_colaborador()
        access, refresh = self.emitir_tokens(usuario)

        usuario.delete()

        self.assertResposta(
            self.requisitar(access),
            401,
            RECUSA_USUARIO_NAO_ENCONTRADO
        )
        self.assertResposta(
            self.renovar(refresh),
            401,
            RECUSA_RENOVACAO_SEM_CONTA_ATIVA
        )

    def test_troca_da_senha_pendente_ignora_o_token_do_cabecalho(self):
        usuario, colaborador = self.criar_usuario_colaborador()
        usuario.set_password("Senha-provisoria-1")
        usuario.save()

        self.alterar_colaborador(colaborador, alterar_senha_pendente=True)

        # Um token vencido, como o que fica guardado no navegador.
        token_vencido = AccessToken.for_user(usuario)
        token_vencido.set_exp(lifetime=-timedelta(minutes=1))

        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token_vencido}")

        resposta = api.post(
            reverse("redefinir_senha_pendente"),
            {
                "username": usuario.username,
                "senha_atual": "Senha-provisoria-1",
                "nova_senha": "Quadro-Eletrico-2026",
                "confirmar_nova_senha": "Quadro-Eletrico-2026",
            },
            format="json"
        )

        self.assertResposta(
            resposta,
            200,
            {"detail": "Senha redefinida com sucesso. Faça login novamente."}
        )
        self.assertFalse(
            Colaborador.objects.get(pk=colaborador.pk).alterar_senha_pendente
        )

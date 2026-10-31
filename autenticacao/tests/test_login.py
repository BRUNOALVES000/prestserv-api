from itertools import count

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from colaboradores.models import Colaborador
from orcamentos.tests.base import criar_colaborador, criar_usuario


Usuario = get_user_model()

_sequencia = count(1)

SENHA = "Quadro-Eletrico-2026"

RECUSA_COLABORADOR_INATIVO = {
    "detail": ["Este usuário foi desativado no sistema."],
}

RECUSA_COLABORADOR_SEM_ACESSO = {
    "detail": ["Este usuário não possui acesso ao sistema."],
}

RECUSA_CREDENCIAIS = {"detail": "Usuário e/ou senha incorreto(s)"}


# Com o hasher padrão, cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class LoginTests(APITestCase):
    """O login pela rota de token, com usuário e senha."""

    def criar_usuario_com_senha(self, nome="Colaborador"):
        numero = next(_sequencia)

        # Sem as permissões de ver todos das fixtures: o login devolve só as
        # que o teste der.
        usuario = criar_usuario(
            f"login{numero}@prestserv.test",
            f"{nome} {numero}",
            ver_todos=False
        )
        usuario.set_password(SENHA)
        usuario.save()

        return usuario

    def criar_colaborador_com_senha(self, cargo="TECNICO", **dados):
        usuario = self.criar_usuario_com_senha()

        colaborador = criar_colaborador(
            usuario.first_name,
            cargo,
            usuario=usuario,
            **dados
        )

        return usuario, colaborador

    def marcar_senha_pendente(self, colaborador):
        Colaborador.objects.filter(pk=colaborador.pk).update(
            alterar_senha_pendente=True
        )

    def entrar(self, usuario, senha=SENHA):
        return APIClient().post(
            reverse("gerar_token"),
            {"username": usuario.username, "password": senha},
            format="json"
        )

    def assertResposta(self, resposta, status_esperado, corpo=None):
        self.assertEqual(
            resposta.status_code,
            status_esperado,
            resposta.content.decode("utf-8", "replace")
        )

        if corpo is not None:
            self.assertEqual(resposta.json(), corpo)

    def test_devolve_os_dados_do_usuario_com_as_permissoes_ordenadas(self):
        usuario, colaborador = self.criar_colaborador_com_senha()
        Group.objects.get(name="Técnico").user_set.add(usuario)
        usuario.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="clientes",
                codename="view_cliente",
            )
        )

        resposta = self.entrar(usuario)

        self.assertResposta(resposta, 200)
        self.assertEqual(
            set(resposta.json()),
            {"refresh", "access", "usuario"}
        )

        # As cinco do grupo Técnico e a avulsa, em ordem alfabética.
        self.assertEqual(
            resposta.json()["usuario"],
            {
                "id": usuario.id,
                "nome": usuario.first_name,
                "email": usuario.email,
                "colaborador_id": colaborador.id,
                "colaborador_cargo": "TECNICO",
                "permissoes": [
                    "clientes.view_cliente",
                    "orcamentos.avaliar_orcamento",
                    "orcamentos.view_orcamento",
                    "ordens_servico.executar_ordem_servico",
                    "ordens_servico.view_ordemservico",
                    "servicos.view_servico",
                ],
            }
        )

    def test_superusuario_recebe_todas_as_permissoes_sem_colaborador(self):
        superusuario = Usuario.objects.create_superuser(
            username="super.login@prestserv.test",
            email="super.login@prestserv.test",
            password=SENHA,
        )

        resposta = self.entrar(superusuario)

        self.assertResposta(resposta, 200)

        # Todas as permissões cadastradas, inclusive as do próprio Django.
        todas = sorted(
            f"{app_label}.{codename}"
            for app_label, codename in Permission.objects.values_list(
                "content_type__app_label",
                "codename"
            )
        )

        self.assertIn("admin.add_logentry", todas)
        self.assertEqual(
            resposta.json()["usuario"],
            {
                "id": superusuario.id,
                "nome": superusuario.username,
                "email": superusuario.email,
                "colaborador_id": None,
                "colaborador_cargo": None,
                "permissoes": todas,
            }
        )

    def test_colaborador_inativo_e_recusado(self):
        usuario, _ = self.criar_colaborador_com_senha(ativo=False)

        self.assertResposta(
            self.entrar(usuario),
            400,
            RECUSA_COLABORADOR_INATIVO
        )

    def test_colaborador_sem_acesso_e_recusado(self):
        # Só acontece com o acesso retirado pelo Django admin: pela API, a
        # retirada desativa o usuário, e o login cai na recusa das
        # credenciais.
        usuario, _ = self.criar_colaborador_com_senha(
            cargo="Eletricista",
            acesso_sistema=False
        )

        self.assertResposta(
            self.entrar(usuario),
            400,
            RECUSA_COLABORADOR_SEM_ACESSO
        )

    def test_colaborador_inativo_e_sem_acesso_recebe_a_recusa_do_inativo(self):
        usuario, _ = self.criar_colaborador_com_senha(
            cargo="Eletricista",
            acesso_sistema=False,
            ativo=False
        )

        self.assertResposta(
            self.entrar(usuario),
            400,
            RECUSA_COLABORADOR_INATIVO
        )

    def test_troca_de_senha_pendente_e_exigida(self):
        usuario, colaborador = self.criar_colaborador_com_senha()
        self.marcar_senha_pendente(colaborador)

        self.assertResposta(
            self.entrar(usuario),
            400,
            {
                "detail": ["Alteração de senha obrigatória."],
                "status_usuario": ["ALTERAR_SENHA_PENDENTE"],
                "username": [usuario.username],
            }
        )

    def test_bloqueio_vem_antes_da_troca_de_senha_pendente(self):
        usuario_inativo, colaborador_inativo = (
            self.criar_colaborador_com_senha(ativo=False)
        )
        usuario_sem_acesso, colaborador_sem_acesso = (
            self.criar_colaborador_com_senha(
                cargo="Eletricista",
                acesso_sistema=False
            )
        )

        for usuario, colaborador, recusa in (
            (
                usuario_inativo,
                colaborador_inativo,
                RECUSA_COLABORADOR_INATIVO,
            ),
            (
                usuario_sem_acesso,
                colaborador_sem_acesso,
                RECUSA_COLABORADOR_SEM_ACESSO,
            ),
        ):
            with self.subTest(recusa["detail"][0]):
                self.marcar_senha_pendente(colaborador)

                self.assertResposta(self.entrar(usuario), 400, recusa)

    def test_senha_errada_e_usuario_desativado_sao_recusados(self):
        usuario, _ = self.criar_colaborador_com_senha()

        with self.subTest("senha errada"):
            self.assertResposta(
                self.entrar(usuario, senha="Senha-errada-1"),
                401,
                RECUSA_CREDENCIAIS
            )

        # Como fica o usuário depois da retirada do acesso pela API.
        Usuario.objects.filter(pk=usuario.pk).update(is_active=False)

        with self.subTest("usuário desativado"):
            self.assertResposta(self.entrar(usuario), 401, RECUSA_CREDENCIAIS)

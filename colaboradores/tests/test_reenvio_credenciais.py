from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from orcamentos.tests.base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    criar_colaborador,
    criar_colaborador_do_grupo,
    criar_usuario,
)

from ..models import Colaborador
from .test_senha_provisoria import senha_do_email


Usuario = get_user_model()


def criar_usuario_colaboradores(username, *codenames):
    usuario = criar_usuario(username, ver_todos=False)

    permissoes = list(
        Permission.objects.filter(
            content_type__app_label="colaboradores",
            codename__in=codenames,
        )
    )

    if len(permissoes) != len(codenames):
        raise AssertionError(f"Permissões não encontradas: {codenames}")

    usuario.user_permissions.add(*permissoes)

    return usuario


# Cada colaborador com acesso ganha uma senha provisória: com o hasher padrão,
# cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class ReenvioCredenciaisTests(APITestCase):
    """
    O reenvio de credenciais redefine a senha do colaborador: é uma
    alteração, então exige change_colaborador, e não add_colaborador.
    """

    @classmethod
    def setUpTestData(cls):
        # Um usuário para cada conjunto de permissões: o Django guarda as
        # permissões em cache no objeto do usuário.
        cls.usuario_cadastro = criar_usuario_colaboradores(
            "cadastro.reenvio@prestserv.test",
            "add_colaborador"
        )
        cls.usuario_edicao = criar_usuario_colaboradores(
            "edicao.reenvio@prestserv.test",
            "change_colaborador"
        )
        cls.superusuario = Usuario.objects.create_superuser(
            username="admin@prestserv.test",
            email="admin@prestserv.test",
            password=None,
        )

        # O usuário do colaborador começa inativo e sem senha utilizável,
        # para que a recusa mostre que nada mudou.
        cls.colaborador = criar_colaborador(
            "Colaborador do Reenvio",
            "TECNICO",
            usuario=criar_usuario(
                "reenvio@prestserv.test",
                ver_todos=False,
                is_active=False,
            ),
        )

    def reenviar(self, usuario, colaborador_id=None):
        api = APIClient()
        api.force_authenticate(user=usuario)

        return api.post(
            reverse(
                "colaboradores-reenviar-credenciais",
                args=[colaborador_id or self.colaborador.id]
            ),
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

    def recarregar_colaborador(self):
        return (
            Colaborador.objects
            .select_related("usuario")
            .get(pk=self.colaborador.pk)
        )

    def assertNadaMudou(self):
        colaborador = self.recarregar_colaborador()

        self.assertFalse(colaborador.usuario.has_usable_password())
        self.assertFalse(colaborador.usuario.is_active)
        self.assertFalse(colaborador.alterar_senha_pendente)
        self.assertEqual(mail.outbox, [])

    def test_so_com_add_colaborador_e_recusado_com_403(self):
        # A permissão de cadastrar não basta: o reenvio altera o colaborador.
        self.assertResposta(self.reenviar(self.usuario_cadastro), 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_MODEL
        })
        self.assertNadaMudou()

    def test_com_change_colaborador_redefine_e_reenvia(self):
        # Sem add_colaborador: a permissão de alterar basta.
        self.assertResposta(self.reenviar(self.usuario_edicao), 200, {
            "detail": "Credenciais redefinidas e reenviadas com sucesso."
        })

        colaborador = self.recarregar_colaborador()

        self.assertTrue(colaborador.usuario.is_active)
        self.assertTrue(colaborador.alterar_senha_pendente)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [colaborador.email])

        # A senha nova é a do e-mail, e não o CPF.
        self.assertTrue(
            colaborador.usuario.check_password(senha_do_email(mail.outbox[0]))
        )
        self.assertFalse(
            colaborador.usuario.check_password(colaborador.documento)
        )

    def test_permissao_vem_antes_da_busca_do_colaborador(self):
        self.assertResposta(
            self.reenviar(self.usuario_cadastro, 999999),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
        )
        self.assertResposta(
            self.reenviar(self.usuario_edicao, 999999),
            404,
            {"detail": "No Colaborador matches the given query."}
        )

    def test_perfis_dos_grupos(self):
        # Com os grupos reais, só o gestor reenvia as credenciais, além do
        # superusuário.
        for nome, cargo in (
            ("Atendente do Grupo", "ATENDENTE"),
            ("Técnico do Grupo", "TECNICO"),
        ):
            with self.subTest(cargo):
                colaborador = criar_colaborador_do_grupo(nome, cargo)

                self.assertResposta(
                    self.reenviar(colaborador.usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
                )

        self.assertNadaMudou()

        gestor_do_grupo = criar_colaborador_do_grupo(
            "Gestor do Grupo",
            "GESTOR"
        )

        for usuario in (gestor_do_grupo.usuario, self.superusuario):
            with self.subTest(usuario.username):
                self.assertResposta(self.reenviar(usuario), 200)

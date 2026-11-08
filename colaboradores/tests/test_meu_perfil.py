from itertools import count

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from orcamentos.tests.base import criar_colaborador, criar_usuario

from ..models import EnderecoColaborador


Usuario = get_user_model()

_sequencia = count(1)

PERMISSOES_TECNICO = [
    "orcamentos.avaliar_orcamento",
    "orcamentos.view_orcamento",
    "ordens_servico.executar_ordem_servico",
    "ordens_servico.view_ordemservico",
    "servicos.view_servico",
]


def codigos_permissoes(permissoes):
    return sorted(
        f"{app_label}.{codename}"
        for app_label, codename in permissoes.values_list(
            "content_type__app_label",
            "codename"
        )
    )


# Com o hasher padrão, cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class MeuPerfilTests(APITestCase):
    """
    A rota do meu perfil, chamada com tokens de verdade: os dados do
    usuário, como no login, e os do próprio colaborador.
    """

    @classmethod
    def setUpTestData(cls):
        cls.usuario_consulta = criar_usuario("consulta.perfil@prestserv.test")
        cls.usuario_consulta.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="colaboradores",
                codename="view_colaborador",
            )
        )

    def criar_colaborador_do_grupo(self, cargo, grupo):
        numero = next(_sequencia)

        # Só com as permissões do grupo, sem as de ver todos das fixtures.
        usuario = criar_usuario(
            f"perfil{numero}@prestserv.test",
            f"Colaborador {numero}",
            ver_todos=False
        )
        Group.objects.get(name=grupo).user_set.add(usuario)

        colaborador = criar_colaborador(
            f"Colaborador {numero}",
            cargo,
            usuario=usuario
        )

        return usuario, colaborador

    def como(self, usuario):
        api = APIClient()
        api.credentials(
            HTTP_AUTHORIZATION=(
                f"Bearer {RefreshToken.for_user(usuario).access_token}"
            )
        )

        return api

    def meu_perfil(self, usuario):
        resposta = self.como(usuario).get(reverse("colaboradores-meu-perfil"))

        self.assertResposta(resposta, 200)

        return resposta.json()

    def assertResposta(self, resposta, status_esperado, corpo=None):
        self.assertEqual(
            resposta.status_code,
            status_esperado,
            resposta.content.decode("utf-8", "replace")
        )

        if corpo is not None:
            self.assertEqual(resposta.json(), corpo)

    def test_tecnico_ve_os_proprios_dados_e_as_permissoes_do_grupo(self):
        usuario, colaborador = self.criar_colaborador_do_grupo(
            "TECNICO",
            "Técnico"
        )
        EnderecoColaborador.objects.create(
            colaborador=colaborador,
            cep="76380000",
            logradouro="Rua 2",
            numero="20",
            bairro="Centro",
            cidade="Goianésia",
            estado="GO",
        )

        dados = self.meu_perfil(usuario)

        self.assertEqual(
            {
                chave: valor
                for chave, valor in dados.items()
                if chave != "colaborador"
            },
            {
                "id": usuario.id,
                "nome": usuario.first_name,
                "email": usuario.email,
                "colaborador_id": colaborador.id,
                "colaborador_cargo": "TECNICO",
                "permissoes": PERMISSOES_TECNICO,
            }
        )

        # O colaborador vem no formato do detalhe de colaborador.
        detalhe = self.como(self.usuario_consulta).get(
            reverse("colaboradores-detalhar-atualizar", args=[colaborador.id])
        )

        self.assertResposta(detalhe, 200)
        self.assertEqual(dados["colaborador"], detalhe.json())
        self.assertEqual(dados["colaborador"]["usuario"], usuario.id)
        self.assertEqual(dados["colaborador"]["endereco"]["cep"], "76380000")

    def test_gestor_recebe_as_permissoes_do_grupo(self):
        usuario, colaborador = self.criar_colaborador_do_grupo(
            "GESTOR",
            "Gestor"
        )

        dados = self.meu_perfil(usuario)

        self.assertEqual(dados["colaborador_cargo"], "GESTOR")
        self.assertEqual(dados["colaborador"]["id"], colaborador.id)
        self.assertEqual(len(dados["permissoes"]), 28)
        self.assertEqual(
            dados["permissoes"],
            codigos_permissoes(Group.objects.get(name="Gestor").permissions)
        )

    def test_superusuario_recebe_todas_as_permissoes_sem_colaborador(self):
        superusuario = Usuario.objects.create_superuser(
            username="super.perfil@prestserv.test",
            email="super.perfil@prestserv.test",
            password=None,
        )

        self.assertEqual(
            self.meu_perfil(superusuario),
            {
                "id": superusuario.id,
                "nome": superusuario.username,
                "email": superusuario.email,
                "colaborador_id": None,
                "colaborador_cargo": None,
                "permissoes": codigos_permissoes(Permission.objects.all()),
                "colaborador": None,
            }
        )

    def test_usuario_sem_colaborador_e_sem_permissoes(self):
        usuario = criar_usuario(
            "sem.colaborador.perfil@prestserv.test",
            ver_todos=False
        )

        self.assertEqual(
            self.meu_perfil(usuario),
            {
                "id": usuario.id,
                "nome": usuario.username,
                "email": usuario.email,
                "colaborador_id": None,
                "colaborador_cargo": None,
                "permissoes": [],
                "colaborador": None,
            }
        )

    def test_colaborador_sem_endereco_vem_com_endereco_nulo(self):
        # Como o colaborador criado pelo Django admin sem o endereço.
        usuario, colaborador = self.criar_colaborador_do_grupo(
            "ATENDENTE",
            "Atendente"
        )

        dados = self.meu_perfil(usuario)

        self.assertEqual(dados["colaborador"]["id"], colaborador.id)
        self.assertIsNone(dados["colaborador"]["endereco"])

    def test_traz_os_mesmos_dados_do_usuario_do_login(self):
        usuario, _ = self.criar_colaborador_do_grupo("TECNICO", "Técnico")
        usuario.set_password("Quadro-Eletrico-2026")
        usuario.save()

        login = APIClient().post(
            reverse("gerar_token"),
            {"username": usuario.username, "password": "Quadro-Eletrico-2026"},
            format="json"
        )

        self.assertResposta(login, 200)

        # Com o próprio token devolvido pelo login.
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {login.json()['access']}")

        resposta = api.get(reverse("colaboradores-meu-perfil"))

        self.assertResposta(resposta, 200)

        dados = resposta.json()
        del dados["colaborador"]

        self.assertEqual(dados, login.json()["usuario"])

    def test_sem_token_e_recusado_e_so_aceita_get(self):
        self.assertResposta(
            APIClient().get(reverse("colaboradores-meu-perfil")),
            401,
            {"detail": "As credenciais de autenticação não foram fornecidas."}
        )

        usuario, _ = self.criar_colaborador_do_grupo("GESTOR", "Gestor")
        api = self.como(usuario)

        for metodo in ("post", "put", "patch", "delete"):
            with self.subTest(metodo):
                self.assertResposta(
                    getattr(api, metodo)(
                        reverse("colaboradores-meu-perfil"),
                        {},
                        format="json"
                    ),
                    405,
                    {
                        "detail": (
                            f"Método \"{metodo.upper()}\" não é permitido."
                        )
                    }
                )

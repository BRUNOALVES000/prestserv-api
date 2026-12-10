from itertools import count

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from validate_docbr import CPF

from ..models import Colaborador


Usuario = get_user_model()

_sequencia = count(1)

_cpfs_usados = set()


def novo_cpf():
    # O validate-docbr gera CPFs ao acaso: um inválido (o de dígitos todos
    # iguais) ou já usado é gerado de novo.
    gerador = CPF()

    while True:
        cpf = gerador.generate()

        if gerador.validate(cpf) and cpf not in _cpfs_usados:
            _cpfs_usados.add(cpf)
            return cpf


def grupos_do_usuario(usuario_id):
    return set(
        Group.objects
        .filter(user__id=usuario_id)
        .values_list("name", flat=True)
    )


# Cada colaborador com acesso ganha uma senha provisória: com o hasher padrão,
# cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class GrupoPeloCargoTests(APITestCase):
    """O grupo de perfil acompanha o cargo do colaborador pela API."""

    @classmethod
    def setUpTestData(cls):
        cls.usuario_cadastro = Usuario.objects.create_user(
            username="cadastro@prestserv.test",
            email="cadastro@prestserv.test",
            password=None,
        )
        cls.usuario_cadastro.user_permissions.set(
            Permission.objects.filter(
                content_type__app_label="colaboradores",
                codename__in=("add_colaborador", "change_colaborador"),
            )
        )

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(user=self.usuario_cadastro)

    def assertResposta(self, resposta, status_esperado):
        self.assertEqual(
            resposta.status_code,
            status_esperado,
            resposta.content.decode("utf-8", "replace")
        )

    def criar(self, cargo, acesso_sistema=True):
        numero = next(_sequencia)

        resposta = self.api.post(
            reverse("colaboradores-listar-criar"),
            {
                "nome": f"Colaborador {numero}",
                "documento": novo_cpf(),
                "telefone": "62988887777",
                "email": f"colaborador{numero}@prestserv.test",
                "acesso_sistema": acesso_sistema,
                "cargo": cargo,
                "endereco": {
                    "cep": "76380000",
                    "logradouro": "Rua 2",
                    "numero": "20",
                    "bairro": "Centro",
                    "cidade": "Goianésia",
                    "estado": "GO",
                },
            },
            format="json"
        )

        self.assertResposta(resposta, 201)

        return Colaborador.objects.get(pk=resposta.json()["id"])

    def editar(self, colaborador, dados):
        resposta = self.api.patch(
            reverse("colaboradores-detalhar-atualizar", args=[colaborador.id]),
            dados,
            format="json"
        )

        self.assertResposta(resposta, 200)

    def test_criacao_com_acesso_poe_no_grupo_do_cargo(self):
        for cargo, grupo in (
            ("GESTOR", "Gestor"),
            ("ATENDENTE", "Atendente"),
            ("TECNICO", "Técnico"),
        ):
            with self.subTest(cargo):
                colaborador = self.criar(cargo)

                self.assertEqual(
                    grupos_do_usuario(colaborador.usuario_id),
                    {grupo}
                )

    def test_criacao_sem_acesso_nao_cria_usuario_nem_grupo(self):
        colaborador = self.criar("Eletricista", acesso_sistema=False)

        self.assertIsNone(colaborador.usuario_id)
        self.assertFalse(
            Usuario.objects.filter(
                groups__name__in=("Gestor", "Atendente", "Técnico")
            ).exists()
        )

    def test_troca_de_cargo_troca_o_grupo(self):
        colaborador = self.criar("GESTOR")

        self.editar(colaborador, {"cargo": "TECNICO"})
        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Técnico"}
        )

        self.editar(colaborador, {"cargo": "ATENDENTE"})
        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Atendente"}
        )

    def test_retirada_do_acesso_mantem_o_grupo(self):
        colaborador = self.criar("ATENDENTE")

        # A retirada do acesso vem com um cargo livre: os três cargos com
        # grupo são reservados a quem tem acesso.
        self.editar(
            colaborador,
            {"acesso_sistema": False, "cargo": "Auxiliar administrativo"}
        )

        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Atendente"}
        )
        self.assertFalse(
            Usuario.objects.get(pk=colaborador.usuario_id).is_active
        )

    def test_inativacao_mantem_o_grupo(self):
        colaborador = self.criar("TECNICO")

        self.editar(colaborador, {"ativo": False})

        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Técnico"}
        )

    def test_volta_do_acesso_com_outro_cargo_poe_so_no_grupo_novo(self):
        colaborador = self.criar("GESTOR")

        self.editar(
            colaborador,
            {"acesso_sistema": False, "cargo": "Eletricista terceiro"}
        )
        self.editar(
            colaborador,
            {"acesso_sistema": True, "cargo": "ATENDENTE"}
        )

        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Atendente"}
        )
        self.assertTrue(
            Usuario.objects.get(pk=colaborador.usuario_id).is_active
        )

    def test_reativacao_volta_ao_grupo_do_cargo(self):
        colaborador = self.criar("GESTOR")
        self.editar(colaborador, {"ativo": False})

        # O grupo trocado fora da API, como pelo admin.
        Usuario.objects.get(pk=colaborador.usuario_id).groups.set(
            [Group.objects.get(name="Técnico")]
        )

        self.editar(colaborador, {"ativo": True})

        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Gestor"}
        )

    def test_outros_grupos_do_usuario_sao_preservados(self):
        colaborador = self.criar("GESTOR")
        relatorios = Group.objects.create(name="Relatórios")
        Usuario.objects.get(pk=colaborador.usuario_id).groups.add(
            relatorios
        )

        self.editar(colaborador, {"cargo": "TECNICO"})

        self.assertEqual(
            grupos_do_usuario(colaborador.usuario_id),
            {"Técnico", "Relatórios"}
        )

    def test_superusuario_vinculado_nao_recebe_grupo(self):
        superusuario = Usuario.objects.create_superuser(
            username="super@prestserv.test",
            email="super@prestserv.test",
            password=None
        )

        # Vinculado direto no banco, como pelo admin, e sem endereço: o PATCH
        # vai sem o endereço.
        colaborador = Colaborador.objects.create(
            nome="Superusuário Gestor",
            documento=novo_cpf(),
            telefone="62988887777",
            email=superusuario.email,
            acesso_sistema=True,
            cargo="GESTOR",
            usuario=superusuario,
        )

        self.editar(colaborador, {"telefone": "62977776666"})

        self.assertEqual(grupos_do_usuario(superusuario.id), set())

import importlib
from contextlib import redirect_stdout
from io import StringIO

from django.apps import apps as registro_apps
from django.contrib.auth import get_user_model
from django.contrib.auth.management import create_permissions
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase

from orcamentos.tests.base import criar_colaborador, criar_usuario


Usuario = get_user_model()

MIGRACAO = ("autenticacao", "0001_grupos_perfis")

APPS_DAS_PERMISSOES = (
    "clientes",
    "colaboradores",
    "servicos",
    "orcamentos",
    "ordens_servico",
)

# As permissões de cada perfil ficam escritas aqui, e não importadas da
# migração: o teste confere a lista dela.
PERMISSOES_DOS_GRUPOS = {
    "Gestor": frozenset({
        "clientes.view_cliente",
        "clientes.add_cliente",
        "clientes.change_cliente",
        "colaboradores.view_colaborador",
        "colaboradores.add_colaborador",
        "colaboradores.change_colaborador",
        "servicos.view_servico",
        "servicos.add_servico",
        "servicos.change_servico",
        "servicos.ver_precos_servico",
        "orcamentos.view_orcamento",
        "orcamentos.add_orcamento",
        "orcamentos.change_orcamento",
        "orcamentos.definir_tecnica_orcamento",
        "orcamentos.avaliar_orcamento",
        "orcamentos.reatribuir_avaliador_orcamento",
        "orcamentos.precificar_orcamento",
        "orcamentos.enviar_orcamento",
        "orcamentos.decidir_orcamento",
        "orcamentos.reativar_orcamento",
        "orcamentos.ver_todos_orcamentos",
        "orcamentos.ver_valores_orcamento",
        "ordens_servico.view_ordemservico",
        "ordens_servico.definir_ordem_servico",
        "ordens_servico.executar_ordem_servico",
        "ordens_servico.cancelar_ordem_servico",
        "ordens_servico.ver_todas_ordens_servico",
    }),
    "Atendente": frozenset({
        "clientes.view_cliente",
        "clientes.add_cliente",
        "clientes.change_cliente",
        "colaboradores.view_colaborador",
        "servicos.view_servico",
        "servicos.ver_precos_servico",
        "orcamentos.view_orcamento",
        "orcamentos.add_orcamento",
        "orcamentos.change_orcamento",
        "orcamentos.enviar_orcamento",
        "orcamentos.decidir_orcamento",
        "orcamentos.reativar_orcamento",
        "orcamentos.ver_todos_orcamentos",
        "orcamentos.ver_valores_orcamento",
        "ordens_servico.view_ordemservico",
        "ordens_servico.ver_todas_ordens_servico",
    }),
    "Técnico": frozenset({
        "servicos.view_servico",
        "orcamentos.view_orcamento",
        "orcamentos.avaliar_orcamento",
        "ordens_servico.view_ordemservico",
        "ordens_servico.executar_ordem_servico",
    }),
}

MIGRACAO_RELATORIOS = ("autenticacao", "0002_permissao_relatorios_gestor")

# As permissões dadas aos grupos pelas migrações seguintes, também escritas
# aqui.
PERMISSOES_ACRESCENTADAS = {
    "Gestor": frozenset({"relatorios.ver_relatorios"}),
}

# As permissões de cada grupo depois de todas as migrações.
PERMISSOES_FINAIS_DOS_GRUPOS = {
    nome: permissoes | PERMISSOES_ACRESCENTADAS.get(nome, frozenset())
    for nome, permissoes in PERMISSOES_DOS_GRUPOS.items()
}


def permissoes_do_grupo(grupo):
    return {
        f"{permissao.content_type.app_label}.{permissao.codename}"
        for permissao in grupo.permissions.select_related("content_type")
    }


def grupos_do_usuario(usuario):
    return set(
        Group.objects
        .filter(user=usuario)
        .values_list("name", flat=True)
    )


def permissoes_avulsas(usuario):
    return set(
        usuario.user_permissions.values_list(
            "content_type__app_label",
            "codename"
        )
    )


class GruposPerfisTests(TestCase):
    def test_cada_grupo_tem_exatamente_as_permissoes_do_perfil(self):
        # O banco de teste nasce das migrations, e as permissões só seriam
        # criadas pelo post_migrate, depois delas: os grupos completos
        # mostram que as migrações funcionam num banco vazio.
        for nome, esperadas in PERMISSOES_FINAIS_DOS_GRUPOS.items():
            with self.subTest(nome):
                self.assertEqual(
                    permissoes_do_grupo(Group.objects.get(name=nome)),
                    esperadas
                )

        self.assertEqual(
            {
                nome: len(permissoes)
                for nome, permissoes in PERMISSOES_FINAIS_DOS_GRUPOS.items()
            },
            {"Gestor": 28, "Atendente": 16, "Técnico": 5}
        )

    def test_app_de_relatorios_tem_so_a_permissao_de_ver_os_relatorios(self):
        self.assertEqual(
            set(
                Permission.objects
                .filter(content_type__app_label="relatorios")
                .values_list("codename", flat=True)
            ),
            {"ver_relatorios"}
        )

    def test_quem_ve_os_relatorios_tambem_ve_todos_os_orcamentos_e_valores(
        self
    ):
        grupos = Group.objects.filter(
            permissions__content_type__app_label="relatorios",
            permissions__codename="ver_relatorios",
        ).distinct()

        # A regra não pode passar por falta de grupo.
        self.assertTrue(grupos.exists())

        for grupo in grupos:
            with self.subTest(grupo.name):
                self.assertLessEqual(
                    {
                        "orcamentos.ver_todos_orcamentos",
                        "orcamentos.ver_valores_orcamento",
                    },
                    permissoes_do_grupo(grupo)
                )

    def test_quem_ve_todos_os_orcamentos_tambem_ve_os_valores(self):
        grupos = Group.objects.filter(
            permissions__content_type__app_label="orcamentos",
            permissions__codename="ver_todos_orcamentos",
        ).distinct()

        # A regra não pode passar por falta de grupo.
        self.assertTrue(grupos.exists())

        for grupo in grupos:
            with self.subTest(grupo.name):
                self.assertIn(
                    "orcamentos.ver_valores_orcamento",
                    permissoes_do_grupo(grupo)
                )


class MigracaoGruposPerfisTests(TestCase):
    """
    As funções da migração chamadas direto, com os models do estado das
    migrations, como no migrate.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # Montados aqui, e não no setUpTestData, que copia os atributos a
        # cada teste: um módulo não pode ser copiado.
        cls.migracao = importlib.import_module(
            "autenticacao.migrations.0001_grupos_perfis"
        )
        cls.apps_migracao = (
            MigrationLoader(connection)
            .project_state(MIGRACAO, at_end=False)
            .apps
        )

    def ida(self):
        # O schema_editor vai sem o contexto aberto: no SQLite, ele não abre
        # dentro da transação do teste, e a migração só usa a conexão dele.
        saida = StringIO()

        with redirect_stdout(saida):
            self.migracao.criar_grupos_perfis(
                self.apps_migracao,
                connection.schema_editor()
            )

        return saida.getvalue()

    def volta(self):
        self.migracao.apagar_grupos_perfis(
            self.apps_migracao,
            connection.schema_editor()
        )

    def assertGruposDosPerfis(self):
        # Buscados pelo nome: depois de uma volta, os grupos voltam com ids
        # novos.
        for nome, esperadas in PERMISSOES_DOS_GRUPOS.items():
            with self.subTest(nome):
                self.assertEqual(
                    permissoes_do_grupo(Group.objects.get(name=nome)),
                    esperadas
                )

    def test_banco_limpo(self):
        # Sem grupos e sem permissões, como num banco vazio antes do
        # post_migrate.
        Group.objects.all().delete()
        Permission.objects.all().delete()

        self.assertEqual(self.ida(), "")
        self.assertGruposDosPerfis()

        # O post_migrate, com os models reais, não acha nenhuma permissão
        # desses apps a criar: a migração criou todas.
        total = Permission.objects.count()

        for app_label in APPS_DAS_PERMISSOES:
            create_permissions(
                registro_apps.get_app_config(app_label),
                verbosity=0
            )

        self.assertEqual(Permission.objects.count(), total)

        # A configuração de cada app no estado das migrations volta como
        # estava.
        for app_label in APPS_DAS_PERMISSOES:
            with self.subTest(app_label):
                self.assertIsNone(
                    getattr(
                        self.apps_migracao.get_app_config(app_label),
                        "models_module",
                        None
                    )
                )

    def test_banco_com_dados(self):
        # As permissões avulsas são só as que o teste dá, sem as de ver todos
        # das fixtures.
        gestor = criar_colaborador(
            "Gestor Ativo",
            "GESTOR",
            usuario=criar_usuario(
                "gestor@prestserv.test",
                permissoes=("view_orcamento",),
                ver_todos=False
            )
        )
        atendente_inativa = criar_colaborador(
            "Atendente Inativa",
            "ATENDENTE",
            usuario=criar_usuario(
                "atendente@prestserv.test",
                ver_todos=False
            ),
            ativo=False
        )
        tecnico = criar_colaborador(
            "Técnico Ativo",
            "TECNICO",
            usuario=criar_usuario(
                "tecnico@prestserv.test",
                permissoes=("avaliar_orcamento",),
                ver_todos=False
            )
        )
        # Acesso retirado: o usuário fica inativo e o vínculo continua.
        sem_acesso = criar_colaborador(
            "Sem Acesso",
            "Eletricista",
            usuario=criar_usuario(
                "sem.acesso@prestserv.test",
                ver_todos=False,
                is_active=False
            ),
            acesso_sistema=False
        )
        # Cargo gravado por uma versão antiga do cadastro.
        cargo_antigo = criar_colaborador(
            "Cargo Antigo",
            "Técnico",
            usuario=criar_usuario(
                "cargo.antigo@prestserv.test",
                ver_todos=False
            )
        )
        superusuario = Usuario.objects.create_superuser(
            username="super@prestserv.test",
            email="super@prestserv.test",
            password=None
        )
        criar_colaborador(
            "Superusuário Gestor",
            "GESTOR",
            usuario=superusuario
        )

        # Um grupo que não é de perfil fica fora da migração.
        relatorios = Group.objects.create(name="Relatórios")
        gestor.usuario.groups.add(relatorios)

        usuarios = (
            gestor.usuario,
            atendente_inativa.usuario,
            tecnico.usuario,
            sem_acesso.usuario,
            cargo_antigo.usuario,
            superusuario,
        )

        def grupos_de_cada_usuario():
            return {
                usuario.username: grupos_do_usuario(usuario)
                for usuario in usuarios
            }

        def avulsas_de_cada_usuario():
            return {
                usuario.username: permissoes_avulsas(usuario)
                for usuario in usuarios
            }

        avulsas = avulsas_de_cada_usuario()
        self.assertEqual(
            avulsas["gestor@prestserv.test"],
            {("orcamentos", "view_orcamento")}
        )
        self.assertEqual(
            avulsas["tecnico@prestserv.test"],
            {("orcamentos", "avaliar_orcamento")}
        )

        grupos_depois_da_ida = {
            "gestor@prestserv.test": {"Gestor", "Relatórios"},
            "atendente@prestserv.test": {"Atendente"},
            "tecnico@prestserv.test": {"Técnico"},
            "sem.acesso@prestserv.test": set(),
            "cargo.antigo@prestserv.test": set(),
            "super@prestserv.test": set(),
        }
        lista_sem_grupo = (
            "\n"
            "Colaboradores com acesso ao sistema que ficaram sem grupo de "
            "perfil, porque o cargo não é GESTOR, ATENDENTE nem TECNICO:\n"
            f"  - colaborador {cargo_antigo.id}, Cargo Antigo, "
            "cargo \"Técnico\", usuário cargo.antigo@prestserv.test\n"
        )

        # Ida: cada colaborador com acesso, ativo ou não, entra no grupo do
        # cargo; o cargo antigo fica sem grupo e sai na lista.
        self.assertEqual(self.ida(), lista_sem_grupo)
        self.assertEqual(grupos_de_cada_usuario(), grupos_depois_da_ida)
        self.assertEqual(avulsas_de_cada_usuario(), avulsas)

        # Volta: os grupos de perfil e os vínculos com eles somem; o outro
        # grupo e as permissões avulsas ficam.
        self.volta()

        self.assertFalse(
            Group.objects.filter(
                name__in=PERMISSOES_DOS_GRUPOS.keys()
            ).exists()
        )
        self.assertTrue(Group.objects.filter(pk=relatorios.pk).exists())
        self.assertEqual(grupos_de_cada_usuario(), {
            "gestor@prestserv.test": {"Relatórios"},
            "atendente@prestserv.test": set(),
            "tecnico@prestserv.test": set(),
            "sem.acesso@prestserv.test": set(),
            "cargo.antigo@prestserv.test": set(),
            "super@prestserv.test": set(),
        })
        self.assertEqual(avulsas_de_cada_usuario(), avulsas)

        # A ida de novo dá o mesmo resultado.
        self.assertEqual(self.ida(), lista_sem_grupo)
        self.assertEqual(grupos_de_cada_usuario(), grupos_depois_da_ida)
        self.assertEqual(avulsas_de_cada_usuario(), avulsas)
        self.assertGruposDosPerfis()


class MigracaoPermissaoRelatoriosTests(TestCase):
    """
    A migração que dá a permissão de ver os relatórios ao grupo Gestor, com
    as funções chamadas direto e os models do estado das migrations.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.migracao = importlib.import_module(
            "autenticacao.migrations.0002_permissao_relatorios_gestor"
        )
        cls.apps_migracao = (
            MigrationLoader(connection)
            .project_state(MIGRACAO_RELATORIOS, at_end=False)
            .apps
        )

    def ida(self):
        self.migracao.dar_permissao_relatorios_ao_gestor(
            self.apps_migracao,
            connection.schema_editor()
        )

    def volta(self):
        self.migracao.tirar_permissao_relatorios_do_gestor(
            self.apps_migracao,
            connection.schema_editor()
        )

    def permissao_relatorios(self):
        return Permission.objects.filter(
            content_type__app_label="relatorios",
            codename="ver_relatorios",
        )

    def permissoes_dos_grupos(self):
        return {
            nome: permissoes_do_grupo(Group.objects.get(name=nome))
            for nome in PERMISSOES_DOS_GRUPOS
        }

    def test_ida_da_a_permissao_so_ao_gestor(self):
        Group.objects.get(name="Gestor").permissions.remove(
            self.permissao_relatorios().get()
        )

        self.assertEqual(self.permissoes_dos_grupos(), PERMISSOES_DOS_GRUPOS)

        self.ida()

        self.assertEqual(
            self.permissoes_dos_grupos(),
            PERMISSOES_FINAIS_DOS_GRUPOS
        )

    def test_volta_tira_a_permissao_do_gestor_e_mantem_a_permissao(self):
        self.volta()

        self.assertEqual(self.permissoes_dos_grupos(), PERMISSOES_DOS_GRUPOS)
        self.assertTrue(self.permissao_relatorios().exists())

    def test_ida_duas_vezes_nao_duplica(self):
        self.ida()
        self.ida()

        self.assertEqual(
            self.permissoes_dos_grupos(),
            PERMISSOES_FINAIS_DOS_GRUPOS
        )
        self.assertEqual(self.permissao_relatorios().count(), 1)
        self.assertEqual(
            Group.objects.get(name="Gestor").permissions.count(),
            28
        )

    def test_ida_cria_a_permissao_que_falta_no_banco(self):
        # Como num banco vazio, antes do post_migrate.
        self.permissao_relatorios().delete()

        self.ida()

        self.assertEqual(self.permissao_relatorios().count(), 1)
        self.assertEqual(
            self.permissoes_dos_grupos(),
            PERMISSOES_FINAIS_DOS_GRUPOS
        )

        # A configuração do app no estado das migrations volta como estava.
        self.assertIsNone(
            getattr(
                self.apps_migracao.get_app_config("relatorios"),
                "models_module",
                None
            )
        )

    def test_ida_sem_o_grupo_gestor_para_com_mensagem_clara(self):
        Group.objects.filter(name="Gestor").delete()

        with self.assertRaisesMessage(
            LookupError,
            "Grupo Gestor não encontrado"
        ):
            self.ida()

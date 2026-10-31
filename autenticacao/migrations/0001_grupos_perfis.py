"""
Grupos de perfil (Gestor, Atendente e Técnico) com as permissões de cada
perfil, e cada colaborador com acesso ao sistema no grupo do seu cargo.
"""

from django.contrib.auth.management import create_permissions
from django.db import migrations


# Apps cujas permissões entram nos grupos de perfil.
APPS_DAS_PERMISSOES = (
    "clientes",
    "colaboradores",
    "servicos",
    "orcamentos",
    "ordens_servico",
)

# Permissões de cada grupo de perfil, copiadas aqui: a migration não importa
# código do app, que pode mudar depois, e uma mudança futura nas permissões
# dos grupos é uma migration nova. As permissões de exclusão e as de inclusão
# e alteração da ordem de serviço não são usadas pela API e não entram em
# nenhum grupo.
PERMISSOES_DOS_GRUPOS = {
    "Gestor": (
        ("clientes", "view_cliente"),
        ("clientes", "add_cliente"),
        ("clientes", "change_cliente"),
        ("colaboradores", "view_colaborador"),
        ("colaboradores", "add_colaborador"),
        ("colaboradores", "change_colaborador"),
        ("servicos", "view_servico"),
        ("servicos", "add_servico"),
        ("servicos", "change_servico"),
        ("servicos", "ver_precos_servico"),
        ("orcamentos", "view_orcamento"),
        ("orcamentos", "add_orcamento"),
        ("orcamentos", "change_orcamento"),
        ("orcamentos", "definir_tecnica_orcamento"),
        ("orcamentos", "avaliar_orcamento"),
        ("orcamentos", "reatribuir_avaliador_orcamento"),
        ("orcamentos", "precificar_orcamento"),
        ("orcamentos", "enviar_orcamento"),
        ("orcamentos", "decidir_orcamento"),
        ("orcamentos", "reativar_orcamento"),
        ("orcamentos", "ver_todos_orcamentos"),
        ("orcamentos", "ver_valores_orcamento"),
        ("ordens_servico", "view_ordemservico"),
        ("ordens_servico", "definir_ordem_servico"),
        ("ordens_servico", "executar_ordem_servico"),
        ("ordens_servico", "cancelar_ordem_servico"),
        ("ordens_servico", "ver_todas_ordens_servico"),
    ),
    "Atendente": (
        ("clientes", "view_cliente"),
        ("clientes", "add_cliente"),
        ("clientes", "change_cliente"),
        ("colaboradores", "view_colaborador"),
        ("servicos", "view_servico"),
        ("servicos", "ver_precos_servico"),
        ("orcamentos", "view_orcamento"),
        ("orcamentos", "add_orcamento"),
        ("orcamentos", "change_orcamento"),
        ("orcamentos", "enviar_orcamento"),
        ("orcamentos", "decidir_orcamento"),
        ("orcamentos", "reativar_orcamento"),
        ("orcamentos", "ver_todos_orcamentos"),
        ("orcamentos", "ver_valores_orcamento"),
        ("ordens_servico", "view_ordemservico"),
        ("ordens_servico", "ver_todas_ordens_servico"),
    ),
    "Técnico": (
        ("servicos", "view_servico"),
        ("orcamentos", "view_orcamento"),
        ("orcamentos", "avaliar_orcamento"),
        ("ordens_servico", "view_ordemservico"),
        ("ordens_servico", "executar_ordem_servico"),
    ),
}

# Grupo de perfil de cada cargo com acesso ao sistema.
GRUPO_DO_CARGO = {
    "GESTOR": "Gestor",
    "ATENDENTE": "Atendente",
    "TECNICO": "Técnico",
}


def criar_permissoes(apps, banco):
    """
    Cria as permissões que faltam nos apps dos grupos. Num banco vazio, elas
    só seriam criadas depois de todas as migrations, pelo sinal post_migrate,
    e os grupos não teriam como recebê-las.
    """
    for app_label in APPS_DAS_PERMISSOES:
        configuracao = apps.get_app_config(app_label)

        # O create_permissions ignora o app sem models_module, e as
        # configurações do estado das migrations não têm esse atributo. Ele
        # só é definido quando falta, e o valor original volta no fim.
        models_module_original = getattr(
            configuracao,
            "models_module",
            None
        )

        if not models_module_original:
            configuracao.models_module = True

        try:
            create_permissions(
                configuracao,
                verbosity=0,
                using=banco,
                apps=apps
            )

        finally:
            configuracao.models_module = models_module_original


def criar_grupos_perfis(apps, schema_editor):
    banco = schema_editor.connection.alias

    criar_permissoes(apps, banco)

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    Colaborador = apps.get_model("colaboradores", "Colaborador")

    permissoes = {
        (permissao.content_type.app_label, permissao.codename): permissao
        for permissao in (
            Permission.objects
            .using(banco)
            .select_related("content_type")
            .filter(content_type__app_label__in=APPS_DAS_PERMISSOES)
        )
    }

    grupos = {}

    for nome_grupo, chaves in PERMISSOES_DOS_GRUPOS.items():
        faltando = [
            f"{app_label}.{codename}"
            for app_label, codename in chaves
            if (app_label, codename) not in permissoes
        ]

        # Uma permissão que falta é um erro na lista acima: a migração para,
        # em vez de montar um grupo incompleto.
        if faltando:
            raise LookupError(
                f"Permissões não encontradas para o grupo {nome_grupo}: "
                f"{', '.join(faltando)}."
            )

        grupo, _ = Group.objects.using(banco).get_or_create(
            name=nome_grupo
        )
        grupo.permissions.set(
            [permissoes[chave] for chave in chaves]
        )

        grupos[nome_grupo] = grupo

    # Cada colaborador com acesso ao sistema entra no grupo do cargo, ativo ou
    # não. O superusuário não recebe grupo: ele já tem todas as permissões.
    colaboradores = (
        Colaborador.objects
        .using(banco)
        .select_related("usuario")
        .filter(
            acesso_sistema=True,
            usuario__isnull=False,
            usuario__is_superuser=False,
        )
        .order_by("id")
    )

    sem_grupo = []

    for colaborador in colaboradores:
        nome_grupo = GRUPO_DO_CARGO.get(colaborador.cargo)

        if nome_grupo is None:
            sem_grupo.append(colaborador)
            continue

        colaborador.usuario.groups.add(grupos[nome_grupo])

    # Um cargo fora dos três códigos, como os gravados por uma versão antiga
    # do cadastro, não tem grupo. A lista serve para corrigir esses
    # colaboradores à mão.
    if sem_grupo:
        print()
        print(
            "Colaboradores com acesso ao sistema que ficaram sem grupo de "
            "perfil, porque o cargo não é GESTOR, ATENDENTE nem TECNICO:"
        )

        for colaborador in sem_grupo:
            print(
                f"  - colaborador {colaborador.id}, {colaborador.nome}, "
                f"cargo \"{colaborador.cargo}\", "
                f"usuário {colaborador.usuario.username}"
            )


def apagar_grupos_perfis(apps, schema_editor):
    # Os vínculos dos usuários com os grupos e as permissões dos grupos somem
    # junto. As permissões continuam: elas são do Django.
    Group = apps.get_model("auth", "Group")

    (
        Group.objects
        .using(schema_editor.connection.alias)
        .filter(name__in=PERMISSOES_DOS_GRUPOS.keys())
        .delete()
    )


class Migration(migrations.Migration):

    # Dependências fixadas pelo nome: com a primeira migration de cada app,
    # num banco vazio esta migração poderia rodar antes das últimas mudanças
    # do auth e do contenttypes e antes das permissões próprias dos models.
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        (
            "clientes",
            "0003_alter_cliente_email_alter_enderecocliente_cep_and_more"
        ),
        ("colaboradores", "0002_enderecocolaborador"),
        ("servicos", "0003_alter_servico_options"),
        ("orcamentos", "0005_alter_orcamento_options"),
        ("ordens_servico", "0003_alter_ordemservico_options"),
    ]

    operations = [
        migrations.RunPython(
            criar_grupos_perfis,
            apagar_grupos_perfis
        ),
    ]

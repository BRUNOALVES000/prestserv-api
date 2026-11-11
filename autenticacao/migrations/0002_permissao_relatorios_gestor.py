"""
Permissão de ver os relatórios gerenciais dada ao grupo Gestor. Atendente e
técnico continuam sem ela.
"""

from django.contrib.auth.management import create_permissions
from django.db import migrations


# Copiados aqui: a migration não importa outra migration nem código do app,
# que pode mudar depois.
APP_DA_PERMISSAO = "relatorios"

CODENAME_DA_PERMISSAO = "ver_relatorios"

NOME_DO_GRUPO = "Gestor"


def criar_permissao(apps, banco):
    """
    Cria a permissão, se faltar. Num banco vazio, ela só seria criada depois
    de todas as migrations, pelo sinal post_migrate, e o grupo não teria
    como recebê-la.
    """
    configuracao = apps.get_app_config(APP_DA_PERMISSAO)

    # O create_permissions ignora o app sem models_module, e as
    # configurações do estado das migrations não têm esse atributo. Ele só é
    # definido quando falta, e o valor original volta no fim.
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


def buscar_grupo_e_permissao(apps, banco):
    """
    O grupo Gestor e a permissão de ver os relatórios, ou None no que não
    existir.
    """
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")

    grupo = (
        Group.objects
        .using(banco)
        .filter(name=NOME_DO_GRUPO)
        .first()
    )
    permissao = (
        Permission.objects
        .using(banco)
        .filter(
            content_type__app_label=APP_DA_PERMISSAO,
            codename=CODENAME_DA_PERMISSAO,
        )
        .first()
    )

    return grupo, permissao


def dar_permissao_relatorios_ao_gestor(apps, schema_editor):
    banco = schema_editor.connection.alias

    criar_permissao(apps, banco)

    grupo, permissao = buscar_grupo_e_permissao(apps, banco)

    # Sem o grupo ou sem a permissão, a migração para, em vez de deixar o
    # gestor sem os relatórios.
    if grupo is None:
        raise LookupError(
            f"Grupo {NOME_DO_GRUPO} não encontrado para receber a permissão "
            f"{APP_DA_PERMISSAO}.{CODENAME_DA_PERMISSAO}."
        )

    if permissao is None:
        raise LookupError(
            f"Permissão não encontrada para o grupo {NOME_DO_GRUPO}: "
            f"{APP_DA_PERMISSAO}.{CODENAME_DA_PERMISSAO}."
        )

    # O add não duplica uma permissão que o grupo já tem.
    grupo.permissions.add(permissao)


def tirar_permissao_relatorios_do_gestor(apps, schema_editor):
    # Só o vínculo com o grupo sai. A permissão continua: ela é do Django.
    banco = schema_editor.connection.alias

    grupo, permissao = buscar_grupo_e_permissao(apps, banco)

    if grupo is not None and permissao is not None:
        grupo.permissions.remove(permissao)


class Migration(migrations.Migration):

    dependencies = [
        ("autenticacao", "0001_grupos_perfis"),
        ("relatorios", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(
            dar_permissao_relatorios_ao_gestor,
            tirar_permissao_relatorios_do_gestor
        ),
    ]

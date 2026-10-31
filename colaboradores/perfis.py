from django.contrib.auth.models import Group

from colaboradores.enums import GrupoPerfilEnum


NOMES_GRUPOS_PERFIL = frozenset(
    grupo.value for grupo in GrupoPerfilEnum
)


def sincronizar_grupo_perfil(colaborador):
    """
    Põe o usuário do colaborador com acesso ao sistema no grupo de perfil do
    cargo e o tira dos outros grupos de perfil. Os demais grupos do usuário
    ficam.

    Sem acesso ao sistema, o grupo fica como está: a retirada do acesso
    desativa o usuário, e o usuário inativo não tem permissão nenhuma. O
    superusuário não recebe grupo, porque já tem todas as permissões.
    """
    usuario = colaborador.usuario

    if (
        not colaborador.acesso_sistema
        or usuario is None
        or usuario.is_superuser
    ):
        return

    # Com acesso ao sistema, o cadastro só aceita os cargos que têm grupo.
    # Os grupos são criados pela migração dos grupos de perfil: se um deles
    # faltar, o erro aparece, em vez de um grupo vazio criado aqui.
    grupo = Group.objects.get(
        name=GrupoPerfilEnum[colaborador.cargo].value
    )

    outros_grupos_perfil = (
        Group.objects
        .filter(name__in=NOMES_GRUPOS_PERFIL)
        .exclude(pk=grupo.pk)
    )

    usuario.groups.remove(*outros_grupos_perfil)
    usuario.groups.add(grupo)

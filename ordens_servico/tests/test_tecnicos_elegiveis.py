from django.contrib.auth.models import Group

from colaboradores.models import Colaborador
from orcamentos.tests.base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    criar_colaborador,
    url,
)

from .base import (
    OrdemServicoTestCase,
    criar_tecnico,
    permissoes_ordem_servico,
)


class TecnicosElegiveisTests(OrdemServicoTestCase):
    def listar_tecnicos(self, usuario=None):
        return self.como(
            usuario or self.usuario_consulta_ordem_servico
        ).get(url("ordens-servico-tecnicos-elegiveis"))

    def test_campos_e_ordem_por_nome(self):
        bruno = criar_tecnico("Bruno Técnico")
        # O mesmo nome de uma fixture: o id desempata.
        outro_rafael = criar_tecnico("Rafael Técnico")

        resposta = self.listar_tecnicos()

        self.assertResposta(resposta, 200, [
            {
                "id": bruno.id,
                "nome": "Bruno Técnico",
                "cargo": "TECNICO",
            },
            {
                "id": self.gestor_executor.id,
                "nome": "Gabriela Gestora",
                "cargo": "GESTOR",
            },
            {
                "id": self.tecnico.id,
                "nome": "Rafael Técnico",
                "cargo": "TECNICO",
            },
            {
                "id": outro_rafael.id,
                "nome": "Rafael Técnico",
                "cargo": "TECNICO",
            },
        ])

    def test_mesmo_conjunto_que_a_definicao_aceita(self):
        # Um colaborador de cada situação, além das fixtures. A permissão
        # do técnico também pode vir de um grupo.
        grupo = Group.objects.create(name="Técnicos")
        grupo.permissions.set(
            permissoes_ordem_servico("executar_ordem_servico")
        )
        por_grupo = criar_tecnico("Por Grupo", com_permissao=False)
        por_grupo.usuario.groups.add(grupo)

        criar_tecnico("Inativo", ativo=False)
        criar_tecnico("Sem Acesso", acesso_sistema=False)
        criar_colaborador("Sem Usuário", "TECNICO")
        criar_tecnico("Usuário Inativo", usuario_ativo=False)
        criar_tecnico("Atendente", cargo="ATENDENTE")
        criar_tecnico("Sem Permissão", com_permissao=False)

        aceitos = set()

        for colaborador in Colaborador.objects.all():
            resposta = self.definir(
                self.nova_ordem_servico().id,
                self.dados_definicao_ordem_servico(tecnico=colaborador)
            )

            if resposta.status_code == 200:
                aceitos.add(colaborador.id)

            else:
                self.assertResposta(resposta, 400)

        self.assertEqual(aceitos, {
            self.tecnico.id,
            self.gestor_executor.id,
            por_grupo.id,
        })
        self.assertEqual(
            {tecnico["id"] for tecnico in self.listar_tecnicos().json()},
            aceitos
        )

    def test_sem_view_ordemservico_e_recusado_com_403(self):
        # As permissões das ações não dão acesso à lista.
        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_definicao_ordem_servico,
            self.tecnico.usuario,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(self.listar_tecnicos(usuario), 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_MODEL
                })

from decimal import Decimal

from django.contrib.auth.models import Permission

from orcamentos.tests.base import (
    OrcamentoAPITestCase,
    criar_colaborador_do_grupo,
    criar_usuario,
    url,
)

from ..models import Servico
from ..serializers import ServicoListaSerializer, ServicoSerializer


CAMPOS_LISTA = {
    "id",
    "nome",
    "descricao",
    "tipo_preco",
    "preco",
    "unidade_medida",
    "ativo",
}

CAMPOS_DETALHE = CAMPOS_LISTA | {"data_cadastro"}


class PrecosOcultosTests(OrcamentoAPITestCase):
    """
    O preço do catálogo só vem na resposta para quem pode ver os preços. O
    técnico, o gestor e o atendente têm as permissões dos grupos reais.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.tecnico = criar_colaborador_do_grupo("Técnico do Grupo", "TECNICO")
        cls.gestor = criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR")
        cls.atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )

    def listar_servicos(self, usuario):
        resposta = self.como(usuario).get(url("servicos-listar-criar"))

        self.assertResposta(resposta, 200)

        return {servico["id"]: servico for servico in resposta.json()}

    def detalhar_servico(self, usuario, servico):
        resposta = self.como(usuario).get(
            url("servicos-detalhar-atualizar", servico.id)
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    def test_tecnico_ve_o_catalogo_sem_o_preco(self):
        servicos = self.listar_servicos(self.tecnico.usuario)

        # O catálogo inteiro, inclusive os inativos, sem a chave do preço.
        self.assertEqual(
            set(servicos),
            set(Servico.objects.values_list("id", flat=True))
        )

        for servico in servicos.values():
            self.assertEqual(set(servico), CAMPOS_LISTA - {"preco"})

        fixo = servicos[self.servico_fixo.id]
        self.assertEqual(fixo["tipo_preco"], "FIXO")
        self.assertEqual(fixo["unidade_medida"], "UNIDADE")

        detalhe = self.detalhar_servico(
            self.tecnico.usuario,
            self.servico_fixo
        )

        self.assertEqual(set(detalhe), CAMPOS_DETALHE - {"preco"})
        self.assertEqual(detalhe["nome"], "Instalação de tomada")

    def test_gestor_atendente_e_superusuario_veem_o_preco(self):
        for usuario in (
            self.gestor.usuario,
            self.atendente.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                servicos = self.listar_servicos(usuario)

                for servico in servicos.values():
                    self.assertEqual(set(servico), CAMPOS_LISTA)

                self.assertEqual(
                    servicos[self.servico_fixo.id]["preco"],
                    "80.00"
                )
                self.assertIsNone(
                    servicos[self.servico_avaliacao.id]["preco"]
                )

                detalhe = self.detalhar_servico(usuario, self.servico_fixo)

                self.assertEqual(set(detalhe), CAMPOS_DETALHE)
                self.assertEqual(detalhe["preco"], "80.00")

    def test_cadastro_e_edicao_respondem_com_o_preco_so_com_a_permissao(self):
        # Cadastra e edita o catálogo, mas não pode ver os preços.
        sem_precos = criar_usuario(
            "catalogo.sem.precos@prestserv.test",
            ver_todos=False
        )
        sem_precos.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="servicos",
                codename__in=[
                    "view_servico",
                    "add_servico",
                    "change_servico",
                ],
            )
        )

        for usuario, campos in (
            (sem_precos, CAMPOS_DETALHE - {"preco"}),
            (self.gestor.usuario, CAMPOS_DETALHE),
        ):
            with self.subTest(usuario.username):
                cadastro = self.como(usuario).post(
                    url("servicos-listar-criar"),
                    {
                        "nome": f"Troca de disjuntor ({usuario.username})",
                        "tipo_preco": "FIXO",
                        "preco": "150.00",
                        "unidade_medida": "UNIDADE",
                    },
                    format="json"
                )

                self.assertResposta(cadastro, 201)
                self.assertEqual(set(cadastro.json()), campos)

                servico_id = cadastro.json()["id"]

                edicao = self.como(usuario).patch(
                    url("servicos-detalhar-atualizar", servico_id),
                    {"preco": "175.50"},
                    format="json"
                )

                self.assertResposta(edicao, 200)
                self.assertEqual(set(edicao.json()), campos)

                # Só a resposta muda: o preço enviado é gravado.
                self.assertEqual(
                    Servico.objects.get(pk=servico_id).preco,
                    Decimal("175.50")
                )

    def test_sem_requisicao_no_contexto_o_preco_fica_de_fora(self):
        for serializer, campos in (
            (ServicoListaSerializer, CAMPOS_LISTA),
            (ServicoSerializer, CAMPOS_DETALHE),
        ):
            with self.subTest(serializer.__name__):
                self.assertEqual(
                    set(serializer(self.servico_fixo).data),
                    campos - {"preco"}
                )

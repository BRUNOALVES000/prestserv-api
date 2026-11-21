from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from orcamentos.tests.base import criar_colaborador_do_grupo

from ..models import Cliente, EnderecoCliente
from .test_cadastro import dados_cliente, dados_endereco


MENSAGEM_CAMPOS_DO_ENDERECO = (
    "Todos os campos obrigatórios do endereço devem ser preenchidos."
)
MENSAGEM_OBRIGATORIO = "Este campo é obrigatório."
MENSAGEM_EM_BRANCO = "Este campo não pode estar em branco."
MENSAGEM_NULO = "Este campo não pode ser nulo."

# Os campos do endereço que continuam obrigatórios.
CAMPOS_OBRIGATORIOS = (
    "logradouro",
    "numero",
    "bairro",
    "cidade",
    "estado",
    "cep",
)


def sem_campo(dados, campo):
    return {chave: valor for chave, valor in dados.items() if chave != campo}


def formas_sem_complemento():
    # O complemento fora do corpo, vazio e nulo, com o valor que fica gravado.
    return (
        ("omitido", sem_campo(dados_endereco(), "complemento"), None),
        ("vazio", dados_endereco(complemento=""), ""),
        ("nulo", dados_endereco(complemento=None), None),
    )


class ComplementoEnderecoClienteTests(APITestCase):
    """
    O complemento opcional no endereço do cliente, pela API, com uma
    atendente que tem só as permissões do grupo de perfil. Os demais campos
    do endereço continuam obrigatórios.
    """

    @classmethod
    def setUpTestData(cls):
        cls.atendente = criar_colaborador_do_grupo(
            "Atendente",
            "ATENDENTE"
        ).usuario

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(user=self.atendente)

    def assertResposta(self, resposta, status_esperado, corpo=None):
        self.assertEqual(
            resposta.status_code,
            status_esperado,
            resposta.content.decode("utf-8", "replace")
        )

        if corpo is not None:
            self.assertEqual(resposta.json(), corpo)

    def cadastrar(self, dados):
        return self.api.post(
            reverse("clientes-listar-criar"),
            dados,
            format="json"
        )

    def editar(self, cliente_id, dados):
        return self.api.patch(
            reverse("clientes-detalhar-atualizar", args=[cliente_id]),
            dados,
            format="json"
        )

    def detalhar(self, cliente_id):
        return self.api.get(
            reverse("clientes-detalhar-atualizar", args=[cliente_id])
        )

    def cadastrar_cliente(self, **alteracoes):
        resposta = self.cadastrar(dados_cliente(**alteracoes))

        self.assertResposta(resposta, 201)

        return resposta.json()

    def test_cadastro_aceita_o_complemento_omitido_vazio_ou_nulo(self):
        for descricao, endereco, gravado in formas_sem_complemento():
            with self.subTest(descricao):
                resposta = self.cadastrar(dados_cliente(enderecos=[endereco]))

                self.assertResposta(resposta, 201)
                corpo = resposta.json()
                endereco_id = corpo["enderecos"][0]["id"]
                self.assertEqual(corpo["enderecos"][0]["complemento"], gravado)
                self.assertEqual(
                    EnderecoCliente.objects.get(pk=endereco_id).complemento,
                    gravado
                )

                detalhe = self.detalhar(corpo["id"])

                self.assertResposta(detalhe, 200)
                self.assertEqual(
                    detalhe.json()["enderecos"][0]["complemento"],
                    gravado
                )

    def test_endereco_novo_no_patch_aceita_o_complemento_omitido_vazio_ou_nulo(
        self
    ):
        for descricao, endereco_novo, gravado in formas_sem_complemento():
            with self.subTest(descricao):
                cliente = self.cadastrar_cliente()
                existente = cliente["enderecos"][0]

                resposta = self.editar(cliente["id"], {
                    "enderecos": [existente, endereco_novo],
                })

                self.assertResposta(resposta, 200)
                enderecos = resposta.json()["enderecos"]
                self.assertEqual(
                    [endereco["complemento"] for endereco in enderecos],
                    ["Casa", gravado]
                )
                self.assertEqual(
                    EnderecoCliente.objects.get(pk=enderecos[1]["id"])
                    .complemento,
                    gravado
                )

    def test_patch_apaga_o_complemento_de_um_endereco_existente(self):
        for descricao, complemento in (("vazio", ""), ("nulo", None)):
            with self.subTest(descricao):
                cliente = self.cadastrar_cliente()
                endereco = cliente["enderecos"][0]

                resposta = self.editar(cliente["id"], {
                    "enderecos": [{**endereco, "complemento": complemento}],
                })

                self.assertResposta(resposta, 200)
                enderecos = resposta.json()["enderecos"]
                self.assertEqual(
                    [(item["id"], item["complemento"]) for item in enderecos],
                    [(endereco["id"], complemento)]
                )
                self.assertEqual(
                    EnderecoCliente.objects.get(pk=endereco["id"]).complemento,
                    complemento
                )

    def test_demais_campos_do_endereco_continuam_obrigatorios(self):
        cliente = self.cadastrar_cliente()
        existente = cliente["enderecos"][0]
        clientes_antes = Cliente.objects.count()
        enderecos_antes = EnderecoCliente.objects.count()

        for campo in CAMPOS_OBRIGATORIOS:
            casos_cadastro = (
                (
                    "omitido",
                    sem_campo(dados_endereco(), campo),
                    MENSAGEM_OBRIGATORIO,
                ),
                ("vazio", dados_endereco(**{campo: ""}), MENSAGEM_EM_BRANCO),
                ("nulo", dados_endereco(**{campo: None}), MENSAGEM_NULO),
            )

            for descricao, endereco, mensagem in casos_cadastro:
                with self.subTest(rota="POST", campo=campo, caso=descricao):
                    resposta = self.cadastrar(
                        dados_cliente(enderecos=[endereco])
                    )

                    self.assertResposta(resposta, 400, {
                        "enderecos": [{campo: [mensagem]}]
                    })

            # No PATCH, o campo vai vazio ou nulo num endereço novo.
            casos_edicao = (
                ("vazio", "", MENSAGEM_EM_BRANCO),
                ("nulo", None, MENSAGEM_NULO),
            )

            for descricao, valor, mensagem in casos_edicao:
                with self.subTest(rota="PATCH", campo=campo, caso=descricao):
                    resposta = self.editar(cliente["id"], {
                        "enderecos": [
                            existente,
                            dados_endereco(**{campo: valor}),
                        ],
                    })

                    self.assertResposta(resposta, 400, {
                        "enderecos": [{}, {campo: [mensagem]}]
                    })

        self.assertEqual(Cliente.objects.count(), clientes_antes)
        self.assertEqual(EnderecoCliente.objects.count(), enderecos_antes)

    def test_id_zero_no_endereco_mantem_a_mensagem(self):
        # O teste confere só a resposta. Que nada fica gravado está no
        # test_transacao.
        casos = (
            ("POST com complemento", dados_endereco(id=0)),
            (
                "POST sem complemento",
                sem_campo(dados_endereco(id=0), "complemento"),
            ),
        )

        for descricao, endereco in casos:
            with self.subTest(descricao):
                resposta = self.cadastrar(dados_cliente(enderecos=[endereco]))

                self.assertResposta(resposta, 400, {
                    "enderecos": MENSAGEM_CAMPOS_DO_ENDERECO
                })

        cliente = self.cadastrar_cliente()

        with self.subTest("PATCH com um endereço novo"):
            resposta = self.editar(cliente["id"], {
                "enderecos": [cliente["enderecos"][0], dados_endereco(id=0)],
            })

            self.assertResposta(resposta, 400, {
                "enderecos": MENSAGEM_CAMPOS_DO_ENDERECO
            })

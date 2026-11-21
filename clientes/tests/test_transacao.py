from unittest import mock

from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from orcamentos.tests.base import criar_colaborador_do_grupo

from ..models import Cliente, EnderecoCliente
from .test_cadastro import (
    MENSAGEM_SEM_ENDERECO,
    dados_cliente,
    dados_endereco,
)
from .test_complemento import MENSAGEM_CAMPOS_DO_ENDERECO


class FalhaSimulada(Exception):
    pass


def create_que_falha_na_chamada(numero_da_falha):
    """
    Substitui o EnderecoCliente.objects.create: grava normalmente até a
    chamada de número numero_da_falha, que levanta a FalhaSimulada.
    """
    create_original = EnderecoCliente.objects.create
    chamadas = []

    def create(*args, **kwargs):
        chamadas.append(kwargs)

        if len(chamadas) == numero_da_falha:
            raise FalhaSimulada("falha simulada na criação do endereço")

        return create_original(*args, **kwargs)

    return create


class TransacaoClienteTests(APITestCase):
    """
    O cadastro e a edição do cliente gravam tudo ou nada: um erro no meio da
    gravação desfaz o cliente e os endereços já gravados na mesma requisição.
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

    def cadastrar_cliente(self, **alteracoes):
        resposta = self.cadastrar(dados_cliente(**alteracoes))

        self.assertResposta(resposta, 201)

        return resposta.json()

    def assertClienteInalterado(self, cliente):
        # Compara o cliente e os endereços gravados com os da resposta do
        # cadastro.
        gravado = Cliente.objects.get(pk=cliente["id"])

        self.assertEqual(
            (gravado.nome, gravado.email, gravado.telefone),
            (cliente["nome"], cliente["email"], cliente["telefone"])
        )
        self.assertEqual(
            list(
                gravado.enderecos.values(
                    "id",
                    "logradouro",
                    "numero",
                    "complemento",
                )
            ),
            [
                {
                    chave: endereco[chave]
                    for chave in ("id", "logradouro", "numero", "complemento")
                }
                for endereco in cliente["enderecos"]
            ]
        )

    def test_cadastro_com_endereco_incompleto_nao_grava_nada(self):
        # O "id": 0 passa pela validação do campo e só é barrado na gravação,
        # depois de o cliente e os endereços anteriores já estarem gravados.
        casos = (
            ("único endereço", [dados_endereco(id=0)]),
            (
                "depois de um endereço válido",
                [dados_endereco(), dados_endereco(id=0, logradouro="Rua 2")],
            ),
        )

        for descricao, enderecos in casos:
            with self.subTest(descricao):
                dados = dados_cliente(enderecos=enderecos)

                resposta = self.cadastrar(dados)

                self.assertResposta(resposta, 400, {
                    "enderecos": MENSAGEM_CAMPOS_DO_ENDERECO
                })
                self.assertFalse(
                    Cliente.objects.filter(
                        documento=dados["documento"]
                    ).exists()
                )
                self.assertFalse(Cliente.objects.exists())
                self.assertFalse(EnderecoCliente.objects.exists())

    def test_edicao_com_endereco_novo_incompleto_nao_altera_nada(self):
        cliente = self.cadastrar_cliente()
        existente = cliente["enderecos"][0]

        resposta = self.editar(cliente["id"], {
            "nome": "Nome Alterado",
            "enderecos": [
                {**existente, "numero": "999"},
                dados_endereco(id=0, logradouro="Rua 2"),
            ],
        })

        self.assertResposta(resposta, 400, {
            "enderecos": MENSAGEM_CAMPOS_DO_ENDERECO
        })
        self.assertClienteInalterado(cliente)
        self.assertEqual(EnderecoCliente.objects.count(), 1)

    def test_edicao_com_lista_de_enderecos_vazia_mantem_o_nome(self):
        cliente = self.cadastrar_cliente()

        resposta = self.editar(cliente["id"], {
            "nome": "Nome Alterado",
            "enderecos": [],
        })

        self.assertResposta(resposta, 400, {
            "enderecos": MENSAGEM_SEM_ENDERECO
        })
        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).nome,
            "João da Silva"
        )
        self.assertClienteInalterado(cliente)

    def test_falha_na_criacao_do_endereco_no_cadastro_nao_grava_nada(self):
        casos = (
            ("no primeiro endereço", 1),
            ("no segundo endereço", 2),
        )

        for descricao, numero_da_falha in casos:
            with self.subTest(descricao):
                dados = dados_cliente(
                    enderecos=[
                        dados_endereco(),
                        dados_endereco(tipo="COM", logradouro="Rua 2"),
                    ]
                )

                with mock.patch.object(
                    EnderecoCliente.objects,
                    "create",
                    side_effect=create_que_falha_na_chamada(numero_da_falha)
                ):
                    with self.assertRaises(FalhaSimulada):
                        self.cadastrar(dados)

                self.assertFalse(Cliente.objects.exists())
                self.assertFalse(EnderecoCliente.objects.exists())

    def test_falha_na_criacao_do_endereco_na_edicao_nao_altera_nada(self):
        cliente = self.cadastrar_cliente()
        existente = cliente["enderecos"][0]

        with mock.patch.object(
            EnderecoCliente.objects,
            "create",
            side_effect=create_que_falha_na_chamada(1)
        ):
            with self.assertRaises(FalhaSimulada):
                self.editar(cliente["id"], {
                    "nome": "Nome Alterado",
                    "telefone": "62988881111",
                    "enderecos": [
                        {**existente, "numero": "999"},
                        dados_endereco(tipo="COM", logradouro="Rua 2"),
                    ],
                })

        self.assertClienteInalterado(cliente)
        self.assertEqual(EnderecoCliente.objects.count(), 1)

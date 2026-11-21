from django.urls import reverse
from rest_framework.test import APIClient, APITestCase
from validate_docbr import CNPJ

from colaboradores.tests.test_grupo_pelo_cargo import novo_cpf
from orcamentos.tests.base import criar_colaborador_do_grupo

from ..models import Cliente


MENSAGEM_TAMANHO_DOCUMENTO = (
    "O documento deve ter 11 dígitos (CPF) ou 14 dígitos (CNPJ)."
)
MENSAGEM_CPF_INVALIDO = "O CPF informado é inválido."
MENSAGEM_CNPJ_INVALIDO = "O CNPJ informado é inválido."
MENSAGEM_DOCUMENTO_DUPLICADO = (
    "Este número de documento (CPF/CNPJ) já está cadastrado."
)
MENSAGEM_DOCUMENTO_ALTERADO = (
    "O documento (CPF/CNPJ) não pode ser alterado após o cadastro."
)
MENSAGEM_SEM_ENDERECO = "O cliente deve possuir pelo menos um endereço."

# A UF fora da lista, em minúsculas, inexistente ou incompleta, recebe a
# mensagem padrão do DRF para a escolha inválida.
UFS_RECUSADAS = ("go", "XX", "G")


def mensagem_uf_invalida(uf):
    return f'"{uf}" não é um escolha válida.'

# As chaves das respostas, na ordem em que saem.
CHAVES_LISTA = ["id", "nome", "telefone", "ativo"]

CHAVES_DETALHE = [
    "id",
    "enderecos",
    "documento",
    "nome",
    "email",
    "telefone",
    "data_cadastro",
    "ativo",
]

CHAVES_ENDERECO = [
    "id",
    "tipo",
    "logradouro",
    "numero",
    "complemento",
    "bairro",
    "cidade",
    "estado",
    "cep",
    "cliente",
]

_cnpjs_usados = set()


def novo_cnpj():
    # Como no novo_cpf: um CNPJ inválido ou já usado é gerado de novo.
    gerador = CNPJ()

    while True:
        cnpj = gerador.generate()

        if gerador.validate(cnpj) and cnpj not in _cnpjs_usados:
            _cnpjs_usados.add(cnpj)
            return cnpj


def com_ultimo_digito_trocado(documento):
    # O último dígito verificador errado deixa o documento inválido.
    ultimo = (int(documento[-1]) + 1) % 10

    return f"{documento[:-1]}{ultimo}"


def dados_endereco(**alteracoes):
    return {
        "tipo": "RES",
        "cep": "76380000",
        "logradouro": "Rua 1",
        "numero": "100",
        "complemento": "Casa",
        "bairro": "Centro",
        "cidade": "Goianésia",
        "estado": "GO",
        **alteracoes,
    }


def dados_cliente(**alteracoes):
    return {
        "nome": "João da Silva",
        "documento": novo_cpf(),
        "email": "joao@exemplo.com",
        "telefone": "62999990000",
        "enderecos": [dados_endereco()],
        **alteracoes,
    }


class CadastroClienteTests(APITestCase):
    """
    As chaves das respostas, a ordem delas e as mensagens do cadastro de
    clientes, pela API, com uma atendente que tem só as permissões do grupo
    de perfil.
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

    def test_lista_traz_as_chaves_na_ordem(self):
        self.cadastrar_cliente()

        resposta = self.api.get(reverse("clientes-listar-criar"))

        self.assertResposta(resposta, 200)
        self.assertEqual(
            [list(item) for item in resposta.json()],
            [CHAVES_LISTA]
        )

    def test_detalhe_traz_as_chaves_na_ordem(self):
        cliente = self.cadastrar_cliente()

        resposta = self.api.get(
            reverse("clientes-detalhar-atualizar", args=[cliente["id"]])
        )

        self.assertResposta(resposta, 200)
        detalhe = resposta.json()
        self.assertEqual(list(detalhe), CHAVES_DETALHE)
        self.assertEqual(
            [list(endereco) for endereco in detalhe["enderecos"]],
            [CHAVES_ENDERECO]
        )

    def test_lista_segue_a_ordem_do_id_depois_da_edicao(self):
        primeiro = self.cadastrar_cliente()
        segundo = self.cadastrar_cliente()

        resposta = self.editar(primeiro["id"], {"telefone": "62988881111"})

        self.assertResposta(resposta, 200)

        resposta = self.api.get(reverse("clientes-listar-criar"))

        self.assertResposta(resposta, 200)
        self.assertEqual(
            [(item["id"], item["telefone"]) for item in resposta.json()],
            [
                (primeiro["id"], "62988881111"),
                (segundo["id"], "62999990000"),
            ]
        )

    def test_enderecos_seguem_a_ordem_do_id_depois_da_edicao(self):
        cliente = self.cadastrar_cliente(
            enderecos=[
                dados_endereco(),
                dados_endereco(tipo="COM", logradouro="Rua 2"),
            ]
        )
        primeiro, segundo = sorted(
            cliente["enderecos"],
            key=lambda endereco: endereco["id"]
        )

        # O primeiro endereço é editado, com a lista enviada na ordem inversa.
        resposta = self.editar(cliente["id"], {
            "enderecos": [segundo, {**primeiro, "numero": "200"}],
        })

        self.assertResposta(resposta, 200)

        resposta = self.api.get(
            reverse("clientes-detalhar-atualizar", args=[cliente["id"]])
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            [
                (endereco["id"], endereco["numero"])
                for endereco in resposta.json()["enderecos"]
            ],
            [(primeiro["id"], "200"), (segundo["id"], "100")]
        )

    def test_cadastro_devolve_o_cliente_completo(self):
        dados = dados_cliente()

        resposta = self.cadastrar(dados)

        self.assertResposta(resposta, 201)
        corpo = resposta.json()
        self.assertEqual(list(corpo), CHAVES_DETALHE)

        cliente = Cliente.objects.get(pk=corpo["id"])
        endereco = cliente.enderecos.get()

        self.assertEqual(
            {
                chave: corpo[chave]
                for chave in ("documento", "nome", "email", "telefone", "ativo")
            },
            {
                "documento": dados["documento"],
                "nome": "João da Silva",
                "email": "joao@exemplo.com",
                "telefone": "62999990000",
                "ativo": True,
            }
        )
        self.assertEqual(
            corpo["enderecos"],
            [{"id": endereco.id, **dados_endereco(), "cliente": cliente.id}]
        )

    def test_cnpj_valido_e_aceito(self):
        cnpj = novo_cnpj()

        cliente = self.cadastrar_cliente(
            nome="Comércio Exemplo Ltda.",
            documento=cnpj
        )

        self.assertEqual(cliente["documento"], cnpj)

    def test_documento_com_tamanho_errado_ou_invalido_e_recusado(self):
        for documento, mensagem in (
            ("123", MENSAGEM_TAMANHO_DOCUMENTO),
            (com_ultimo_digito_trocado(novo_cpf()), MENSAGEM_CPF_INVALIDO),
            (com_ultimo_digito_trocado(novo_cnpj()), MENSAGEM_CNPJ_INVALIDO),
        ):
            with self.subTest(documento=documento):
                resposta = self.cadastrar(dados_cliente(documento=documento))

                self.assertResposta(resposta, 400, {"documento": [mensagem]})

        self.assertFalse(Cliente.objects.exists())

    def test_documento_repetido_e_recusado(self):
        cliente = self.cadastrar_cliente()

        resposta = self.cadastrar(
            dados_cliente(documento=cliente["documento"])
        )

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_DOCUMENTO_DUPLICADO]}
        )
        self.assertEqual(Cliente.objects.count(), 1)

    def test_documento_nao_pode_ser_alterado(self):
        cliente = self.cadastrar_cliente()

        # Um documento que nenhum cliente tem.
        resposta = self.editar(cliente["id"], {"documento": novo_cpf()})

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_DOCUMENTO_ALTERADO]}
        )
        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).documento,
            cliente["documento"]
        )

    def test_lista_de_enderecos_vazia_e_recusada(self):
        resposta = self.cadastrar(dados_cliente(enderecos=[]))

        self.assertResposta(
            resposta,
            400,
            {"enderecos": MENSAGEM_SEM_ENDERECO}
        )
        self.assertFalse(Cliente.objects.exists())

        cliente = self.cadastrar_cliente()

        resposta = self.editar(cliente["id"], {"enderecos": []})

        self.assertResposta(
            resposta,
            400,
            {"enderecos": MENSAGEM_SEM_ENDERECO}
        )
        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).enderecos.count(),
            1
        )

    def test_uf_da_lista_e_aceita_no_cadastro_e_na_edicao(self):
        cliente = self.cadastrar_cliente(
            enderecos=[dados_endereco(estado="SP")]
        )
        endereco = cliente["enderecos"][0]

        self.assertEqual(endereco["estado"], "SP")

        resposta = self.editar(cliente["id"], {
            "enderecos": [{**endereco, "estado": "TO"}],
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["enderecos"][0]["estado"], "TO")
        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).enderecos.get().estado,
            "TO"
        )

    def test_uf_minuscula_ou_inexistente_e_recusada_no_cadastro(self):
        for uf in UFS_RECUSADAS:
            with self.subTest(uf=uf):
                resposta = self.cadastrar(
                    dados_cliente(enderecos=[dados_endereco(estado=uf)])
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"enderecos": [{"estado": [mensagem_uf_invalida(uf)]}]}
                )

        self.assertFalse(Cliente.objects.exists())

    def test_uf_minuscula_ou_inexistente_e_recusada_na_edicao(self):
        cliente = self.cadastrar_cliente()
        endereco = cliente["enderecos"][0]

        for uf in UFS_RECUSADAS:
            with self.subTest(uf=uf):
                resposta = self.editar(cliente["id"], {
                    "enderecos": [{**endereco, "estado": uf}],
                })

                self.assertResposta(
                    resposta,
                    400,
                    {"enderecos": [{"estado": [mensagem_uf_invalida(uf)]}]}
                )

        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).enderecos.get().estado,
            "GO"
        )

    def test_texto_do_cliente_e_o_nome(self):
        self.assertEqual(str(Cliente(nome="Maria Souza")), "Maria Souza")

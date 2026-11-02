from unittest import mock

from django.db import IntegrityError
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from colaboradores.tests.test_grupo_pelo_cargo import novo_cpf
from orcamentos.tests.base import criar_colaborador_do_grupo
from uteis import validacao

from ..models import Cliente, EnderecoCliente
from .test_cadastro import (
    MENSAGEM_DOCUMENTO_ALTERADO,
    MENSAGEM_DOCUMENTO_DUPLICADO,
    MENSAGEM_TAMANHO_DOCUMENTO,
    dados_cliente,
    dados_endereco,
    novo_cnpj,
)


MENSAGEM_TELEFONE = "O telefone deve ter 10 ou 11 dígitos, com o DDD."
MENSAGEM_CEP = "O CEP deve ter 8 dígitos."
MENSAGEM_TAMANHO_20 = (
    "Certifique-se de que este campo não tenha mais de 20 caracteres."
)
MENSAGEM_TAMANHO_10 = (
    "Certifique-se de que este campo não tenha mais de 10 caracteres."
)
MENSAGEM_NAO_E_TEXTO = "Não é uma string válida."
MENSAGEM_NULO = "Este campo não pode ser nulo."


def com_mascara(documento):
    # CPF no formato 000.000.000-00 e CNPJ no formato 00.000.000/0000-00.
    if len(documento) == 11:
        return (
            f"{documento[:3]}.{documento[3:6]}.{documento[6:9]}-"
            f"{documento[9:]}"
        )

    return (
        f"{documento[:2]}.{documento[2:5]}.{documento[5:8]}/"
        f"{documento[8:12]}-{documento[12:]}"
    )


class NormalizacaoClienteTests(APITestCase):
    """
    Documento, telefone e CEP do cliente, com e sem máscara, pela API, com
    uma atendente que tem só as permissões do grupo de perfil.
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

    def test_mascara_e_gravada_e_devolvida_so_com_os_digitos(self):
        for documento in (novo_cpf(), novo_cnpj()):
            with self.subTest(documento=documento):
                resposta = self.cadastrar(dados_cliente(
                    documento=com_mascara(documento),
                    telefone="(62) 99999-0000",
                    enderecos=[dados_endereco(cep="76380-000")],
                ))

                self.assertResposta(resposta, 201)
                corpo = resposta.json()
                cliente = Cliente.objects.get(pk=corpo["id"])
                esperado = (documento, "62999990000", "76380000")

                self.assertEqual(
                    (
                        corpo["documento"],
                        corpo["telefone"],
                        corpo["enderecos"][0]["cep"],
                    ),
                    esperado
                )
                self.assertEqual(
                    (
                        cliente.documento,
                        cliente.telefone,
                        cliente.enderecos.get().cep,
                    ),
                    esperado
                )

        # No PATCH, com um telefone fixo, de 10 dígitos.
        cliente = self.cadastrar_cliente()
        endereco = cliente["enderecos"][0]

        resposta = self.editar(cliente["id"], {
            "telefone": "(62) 3353-1234",
            "enderecos": [{**endereco, "cep": "76.380-000"}],
        })

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        cliente = Cliente.objects.get(pk=cliente["id"])

        self.assertEqual(
            (corpo["telefone"], corpo["enderecos"][0]["cep"]),
            ("6233531234", "76380000")
        )
        self.assertEqual(
            (cliente.telefone, cliente.enderecos.get().cep),
            ("6233531234", "76380000")
        )

    def test_texto_fora_da_mascara_e_recusado(self):
        cpf = novo_cpf()

        for alteracoes, corpo in (
            (
                {"documento": f"CPF {com_mascara(cpf)}"},
                {"documento": [MENSAGEM_TAMANHO_DOCUMENTO]},
            ),
            (
                {"documento": f"{cpf}a"},
                {"documento": [MENSAGEM_TAMANHO_DOCUMENTO]},
            ),
            (
                {"telefone": "tel. 62999990000"},
                {"telefone": [MENSAGEM_TELEFONE]},
            ),
            (
                {"telefone": "6299999000²"},
                {"telefone": [MENSAGEM_TELEFONE]},
            ),
            (
                {"enderecos": [dados_endereco(cep="CEP 76380")]},
                {"enderecos": [{"cep": [MENSAGEM_CEP]}]},
            ),
            (
                {"enderecos": [dados_endereco(cep="7638000²")]},
                {"enderecos": [{"cep": [MENSAGEM_CEP]}]},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_cliente(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

        self.assertFalse(Cliente.objects.exists())

    def test_entrada_acima_do_limite_e_recusada(self):
        # O documento fica por último: sem o limite de entrada, ele passaria na
        # validação, e o erro do banco ao gravar abortaria a transação do teste.
        for alteracoes, corpo in (
            (
                {"telefone": "62999990000" + "." * 10},
                {"telefone": [MENSAGEM_TAMANHO_20]},
            ),
            (
                {"enderecos": [dados_endereco(cep="76380000" + "-" * 3)]},
                {"enderecos": [{"cep": [MENSAGEM_TAMANHO_10]}]},
            ),
            (
                {"documento": novo_cpf() + "." * 10},
                {"documento": [MENSAGEM_TAMANHO_20]},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_cliente(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

        self.assertFalse(Cliente.objects.exists())

    def test_documento_com_e_sem_mascara_e_duplicado(self):
        documento = novo_cpf()
        outro = novo_cpf()

        for primeiro, segundo in (
            (documento, com_mascara(documento)),
            (com_mascara(outro), outro),
        ):
            with self.subTest(primeiro=primeiro, segundo=segundo):
                self.cadastrar_cliente(documento=primeiro)

                resposta = self.cadastrar(dados_cliente(documento=segundo))

                self.assertResposta(
                    resposta,
                    400,
                    {"documento": [MENSAGEM_DOCUMENTO_DUPLICADO]}
                )

        self.assertEqual(Cliente.objects.count(), 2)

    def test_mesmo_documento_com_mascara_no_patch_nao_e_troca(self):
        cliente = self.cadastrar_cliente()
        outro = self.cadastrar_cliente()

        resposta = self.editar(
            cliente["id"],
            {"documento": com_mascara(cliente["documento"])}
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["documento"], cliente["documento"])

        # O documento de outro cliente também é uma troca.
        resposta = self.editar(cliente["id"], {"documento": outro["documento"]})

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_DOCUMENTO_ALTERADO]}
        )
        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).documento,
            cliente["documento"]
        )

    def test_quantidade_de_digitos_do_telefone_e_do_cep(self):
        cliente = self.cadastrar_cliente()
        endereco = cliente["enderecos"][0]

        for telefone in ("629999900", "629999900001"):
            with self.subTest(telefone=telefone):
                resposta = self.cadastrar(dados_cliente(telefone=telefone))

                self.assertResposta(
                    resposta,
                    400,
                    {"telefone": [MENSAGEM_TELEFONE]}
                )

                resposta = self.editar(cliente["id"], {"telefone": telefone})

                self.assertResposta(
                    resposta,
                    400,
                    {"telefone": [MENSAGEM_TELEFONE]}
                )

        for cep in ("7638000", "763800000"):
            with self.subTest(cep=cep):
                resposta = self.cadastrar(
                    dados_cliente(enderecos=[dados_endereco(cep=cep)])
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"enderecos": [{"cep": [MENSAGEM_CEP]}]}
                )

                resposta = self.editar(
                    cliente["id"],
                    {"enderecos": [{**endereco, "cep": cep}]}
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"enderecos": [{"cep": [MENSAGEM_CEP]}]}
                )

        self.assertEqual(Cliente.objects.count(), 1)
        cliente = Cliente.objects.get(pk=cliente["id"])
        self.assertEqual(
            (cliente.telefone, cliente.enderecos.get().cep),
            ("62999990000", "76380000")
        )

    def test_sobrescrito_no_documento_e_recusado_sem_500(self):
        cpf = novo_cpf()

        # O "²" no lugar do primeiro dígito, entre os nove que entram no
        # cálculo dos dígitos verificadores.
        resposta = self.cadastrar(dados_cliente(documento=f"²{cpf[1:]}"))

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_TAMANHO_DOCUMENTO]}
        )
        self.assertFalse(Cliente.objects.exists())

    def test_corrida_no_documento_vira_400_sem_gravar_nada(self):
        cliente = self.cadastrar_cliente()

        # Simula dois envios ao mesmo tempo: a checagem de unicidade não vê o
        # cliente já gravado, e só a restrição única do banco barra o segundo.
        with mock.patch.object(
            validacao,
            "documento_cadastrado",
            return_value=False
        ):
            resposta = self.cadastrar(
                dados_cliente(documento=cliente["documento"])
            )

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_DOCUMENTO_DUPLICADO]}
        )
        self.assertEqual(Cliente.objects.count(), 1)
        self.assertEqual(EnderecoCliente.objects.count(), 1)

    def test_outro_erro_de_integridade_continua_sendo_levantado(self):
        dados = dados_cliente(nome=None)
        del dados["enderecos"]

        with self.assertRaises(IntegrityError):
            validacao.criar_com_documento_unico(
                Cliente,
                dados,
                MENSAGEM_DOCUMENTO_DUPLICADO
            )

        # O erro fica restrito ao savepoint: o banco continua respondendo.
        self.assertFalse(Cliente.objects.exists())

    def test_valor_que_nao_e_texto_nao_da_500(self):
        for alteracoes, corpo in (
            (
                {"documento": [novo_cpf()]},
                {"documento": [MENSAGEM_NAO_E_TEXTO]},
            ),
            (
                {"telefone": True},
                {"telefone": [MENSAGEM_NAO_E_TEXTO]},
            ),
            (
                {"enderecos": [dados_endereco(cep=None)]},
                {"enderecos": [{"cep": [MENSAGEM_NULO]}]},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_cliente(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

        self.assertFalse(Cliente.objects.exists())

        # Um número é convertido em texto, como nos outros campos de texto.
        cliente = self.cadastrar_cliente(telefone=62999990000)

        self.assertEqual(cliente["telefone"], "62999990000")
        self.assertEqual(
            Cliente.objects.get(pk=cliente["id"]).telefone,
            "62999990000"
        )

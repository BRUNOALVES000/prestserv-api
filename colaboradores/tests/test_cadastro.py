from itertools import count

from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from orcamentos.tests.base import criar_colaborador_do_grupo

from ..models import Colaborador
from .test_grupo_pelo_cargo import novo_cpf


MENSAGEM_TAMANHO_CPF = "Para este cadastro, é necessário um CPF (11 dígitos)."
MENSAGEM_CPF_INVALIDO = "O CPF informado é inválido."
MENSAGEM_CPF_DUPLICADO = "Este CPF já está cadastrado."
MENSAGEM_CPF_ALTERADO = "O CPF não pode ser alterado após o cadastro."
MENSAGEM_EMAIL_OBRIGATORIO = (
    "E-mail obrigatório para colaborador com acesso ao sistema."
)
MENSAGEM_CARGO_INVALIDO = (
    "Cargo inválido para colaborador com acesso ao sistema."
)
MENSAGEM_CARGO_RESERVADO = (
    "Cargo reservado para colaboradores com acesso ao sistema."
)

# A UF fora da lista, em minúsculas, inexistente ou incompleta, recebe a
# mensagem padrão do DRF para a escolha inválida.
UFS_RECUSADAS = ("go", "XX", "G")

MENSAGEM_EM_BRANCO = "Este campo não pode estar em branco."


def mensagem_uf_invalida(uf):
    return f'"{uf}" não é um escolha válida.'

# As chaves das respostas, na ordem em que saem. Sem usuário, a chave
# username_acesso não vem.
CHAVES_LISTA = [
    "id",
    "nome",
    "telefone",
    "cargo",
    "acesso_sistema",
    "username_acesso",
    "ativo",
]

CHAVES_DETALHE = [
    "id",
    "nome",
    "documento",
    "telefone",
    "email",
    "acesso_sistema",
    "cargo",
    "usuario",
    "username_acesso",
    "alterar_senha_pendente",
    "data_cadastro",
    "ativo",
    "endereco",
]

CHAVES_ENDERECO = [
    "cep",
    "logradouro",
    "numero",
    "complemento",
    "bairro",
    "cidade",
    "estado",
]

_sequencia = count(1)


def sem_username_acesso(chaves):
    return [chave for chave in chaves if chave != "username_acesso"]


def com_ultimo_digito_trocado(documento):
    # O último dígito verificador errado deixa o CPF inválido.
    ultimo = (int(documento[-1]) + 1) % 10

    return f"{documento[:-1]}{ultimo}"


def dados_endereco(**alteracoes):
    return {
        "cep": "76380000",
        "logradouro": "Rua 2",
        "numero": "20",
        "complemento": None,
        "bairro": "Centro",
        "cidade": "Goianésia",
        "estado": "GO",
        **alteracoes,
    }


def dados_colaborador(**alteracoes):
    numero = next(_sequencia)

    return {
        "nome": f"Colaborador {numero}",
        "documento": novo_cpf(),
        "telefone": "62988887777",
        "email": f"cadastro{numero}@prestserv.test",
        "acesso_sistema": False,
        "cargo": "Eletricista",
        "endereco": dados_endereco(),
        **alteracoes,
    }


# Cada colaborador com acesso ganha uma senha provisória: com o hasher padrão,
# cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class CadastroColaboradorTests(APITestCase):
    """
    As chaves das respostas, a ordem delas e as mensagens do cadastro de
    colaboradores, pela API, com uma gestora que tem só as permissões do
    grupo de perfil.
    """

    @classmethod
    def setUpTestData(cls):
        cls.gestora = criar_colaborador_do_grupo("Gestora", "GESTOR").usuario

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(user=self.gestora)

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
            reverse("colaboradores-listar-criar"),
            dados,
            format="json"
        )

    def editar(self, colaborador_id, dados):
        return self.api.patch(
            reverse(
                "colaboradores-detalhar-atualizar",
                args=[colaborador_id]
            ),
            dados,
            format="json"
        )

    def detalhar(self, colaborador_id):
        resposta = self.api.get(
            reverse(
                "colaboradores-detalhar-atualizar",
                args=[colaborador_id]
            )
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    def cadastrar_colaborador(self, **alteracoes):
        resposta = self.cadastrar(dados_colaborador(**alteracoes))

        self.assertResposta(resposta, 201)

        return resposta.json()

    def test_lista_traz_as_chaves_na_ordem(self):
        com_acesso = self.cadastrar_colaborador(
            acesso_sistema=True,
            cargo="TECNICO"
        )
        sem_acesso = self.cadastrar_colaborador()

        resposta = self.api.get(reverse("colaboradores-listar-criar"))

        self.assertResposta(resposta, 200)
        chaves = {item["id"]: list(item) for item in resposta.json()}
        self.assertEqual(chaves[com_acesso["id"]], CHAVES_LISTA)
        self.assertEqual(
            chaves[sem_acesso["id"]],
            sem_username_acesso(CHAVES_LISTA)
        )

    def test_detalhe_traz_as_chaves_na_ordem(self):
        com_acesso = self.cadastrar_colaborador(
            acesso_sistema=True,
            cargo="TECNICO"
        )
        sem_acesso = self.cadastrar_colaborador()

        detalhe = self.detalhar(com_acesso["id"])
        self.assertEqual(list(detalhe), CHAVES_DETALHE)
        self.assertEqual(list(detalhe["endereco"]), CHAVES_ENDERECO)

        detalhe = self.detalhar(sem_acesso["id"])
        self.assertEqual(list(detalhe), sem_username_acesso(CHAVES_DETALHE))
        self.assertIsNone(detalhe["usuario"])

    def test_lista_segue_a_ordem_do_id_depois_da_edicao(self):
        gestora = self.gestora.colaborador
        primeiro = self.cadastrar_colaborador()
        segundo = self.cadastrar_colaborador()

        resposta = self.editar(primeiro["id"], {"telefone": "62988881111"})

        self.assertResposta(resposta, 200)

        resposta = self.api.get(reverse("colaboradores-listar-criar"))

        self.assertResposta(resposta, 200)
        self.assertEqual(
            [(item["id"], item["telefone"]) for item in resposta.json()],
            [
                (gestora.id, gestora.telefone),
                (primeiro["id"], "62988881111"),
                (segundo["id"], "62988887777"),
            ]
        )

    def test_cpf_com_tamanho_errado_ou_invalido_e_recusado(self):
        for documento, mensagem in (
            ("123", MENSAGEM_TAMANHO_CPF),
            (com_ultimo_digito_trocado(novo_cpf()), MENSAGEM_CPF_INVALIDO),
        ):
            with self.subTest(documento=documento):
                resposta = self.cadastrar(
                    dados_colaborador(documento=documento)
                )

                self.assertResposta(resposta, 400, {"documento": [mensagem]})

    def test_cpf_repetido_e_recusado(self):
        colaborador = self.cadastrar_colaborador()

        resposta = self.cadastrar(
            dados_colaborador(documento=colaborador["documento"])
        )

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_CPF_DUPLICADO]}
        )
        self.assertEqual(
            Colaborador.objects.filter(
                documento=colaborador["documento"]
            ).count(),
            1
        )

    def test_cpf_nao_pode_ser_alterado(self):
        colaborador = self.cadastrar_colaborador()

        # Um CPF que nenhum colaborador tem.
        resposta = self.editar(colaborador["id"], {"documento": novo_cpf()})

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_CPF_ALTERADO]}
        )
        self.assertEqual(
            Colaborador.objects.get(pk=colaborador["id"]).documento,
            colaborador["documento"]
        )

    def test_nome_em_branco_e_recusado(self):
        resposta = self.cadastrar(dados_colaborador(nome="   "))

        self.assertResposta(
            resposta,
            400,
            {"nome": ["Este campo não pode estar em branco."]}
        )

    def test_regras_do_acesso_e_do_cargo(self):
        for alteracoes, corpo in (
            (
                {"acesso_sistema": True, "cargo": "TECNICO", "email": None},
                {"email": [MENSAGEM_EMAIL_OBRIGATORIO]},
            ),
            (
                {"acesso_sistema": True, "cargo": "Supervisor"},
                {"cargo": [MENSAGEM_CARGO_INVALIDO]},
            ),
            (
                {"acesso_sistema": False, "cargo": "Técnico"},
                {"cargo": [MENSAGEM_CARGO_RESERVADO]},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_colaborador(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

    def test_endereco_obrigatorio_e_completo(self):
        dados = dados_colaborador()
        del dados["endereco"]

        resposta = self.cadastrar(dados)

        self.assertResposta(
            resposta,
            400,
            {"endereco": ["Este campo é obrigatório."]}
        )

        # No PATCH, o endereço enviado precisa vir completo.
        colaborador = self.cadastrar_colaborador()
        endereco = dados_endereco()
        del endereco["cidade"]

        resposta = self.editar(colaborador["id"], {"endereco": endereco})

        self.assertResposta(
            resposta,
            400,
            {"endereco": "O campo 'cidade' do endereço é obrigatório."}
        )

    def test_uf_da_lista_e_aceita_no_cadastro_e_na_edicao(self):
        colaborador = self.cadastrar_colaborador(
            endereco=dados_endereco(estado="SP")
        )

        self.assertEqual(colaborador["endereco"]["estado"], "SP")

        resposta = self.editar(colaborador["id"], {
            "endereco": dados_endereco(estado="TO"),
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["endereco"]["estado"], "TO")
        self.assertEqual(
            Colaborador.objects.get(pk=colaborador["id"]).endereco.estado,
            "TO"
        )

    def test_uf_minuscula_ou_inexistente_e_recusada_no_cadastro(self):
        for uf in UFS_RECUSADAS:
            with self.subTest(uf=uf):
                dados = dados_colaborador(endereco=dados_endereco(estado=uf))

                resposta = self.cadastrar(dados)

                self.assertResposta(
                    resposta,
                    400,
                    {"endereco": {"estado": [mensagem_uf_invalida(uf)]}}
                )
                self.assertFalse(
                    Colaborador.objects.filter(
                        documento=dados["documento"]
                    ).exists()
                )

    def test_uf_minuscula_ou_inexistente_e_recusada_na_edicao(self):
        colaborador = self.cadastrar_colaborador()

        for uf in UFS_RECUSADAS:
            with self.subTest(uf=uf):
                resposta = self.editar(colaborador["id"], {
                    "endereco": dados_endereco(estado=uf),
                })

                self.assertResposta(
                    resposta,
                    400,
                    {"endereco": {"estado": [mensagem_uf_invalida(uf)]}}
                )

        self.assertEqual(
            Colaborador.objects.get(pk=colaborador["id"]).endereco.estado,
            "GO"
        )

    def test_uf_vazia_e_recusada_como_campo_em_branco(self):
        colaborador = self.cadastrar_colaborador()

        for uf in ("", "   "):
            with self.subTest(rota="POST", uf=uf):
                resposta = self.cadastrar(
                    dados_colaborador(endereco=dados_endereco(estado=uf))
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"endereco": {"estado": [MENSAGEM_EM_BRANCO]}}
                )

            with self.subTest(rota="PATCH", uf=uf):
                resposta = self.editar(colaborador["id"], {
                    "endereco": dados_endereco(estado=uf),
                })

                self.assertResposta(
                    resposta,
                    400,
                    {"endereco": {"estado": [MENSAGEM_EM_BRANCO]}}
                )

        self.assertEqual(
            Colaborador.objects.get(pk=colaborador["id"]).endereco.estado,
            "GO"
        )

    def test_texto_do_colaborador_e_o_nome(self):
        self.assertEqual(str(Colaborador(nome="Ana Lima")), "Ana Lima")

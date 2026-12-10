from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from orcamentos.tests.base import criar_colaborador_do_grupo
from uteis import validacao

from ..models import Colaborador, EnderecoColaborador
from .test_cadastro import (
    MENSAGEM_CPF_ALTERADO,
    MENSAGEM_CPF_DUPLICADO,
    MENSAGEM_TAMANHO_CPF,
    dados_colaborador,
    dados_endereco,
)
from .test_grupo_pelo_cargo import novo_cpf
from .test_senha_provisoria import senha_do_email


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


def com_mascara(cpf):
    # O CPF no formato 000.000.000-00.
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


# Cada colaborador com acesso ganha uma senha provisória: com o hasher padrão,
# cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class NormalizacaoColaboradorTests(APITestCase):
    """
    Documento, telefone e CEP do colaborador, com e sem máscara, pela API,
    com uma gestora que tem só as permissões do grupo de perfil.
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

    def cadastrar_colaborador(self, **alteracoes):
        resposta = self.cadastrar(dados_colaborador(**alteracoes))

        self.assertResposta(resposta, 201)

        return resposta.json()

    def test_mascara_e_gravada_e_devolvida_so_com_os_digitos(self):
        cpf = novo_cpf()

        # No POST, com um telefone fixo, de 10 dígitos.
        resposta = self.cadastrar(dados_colaborador(
            documento=com_mascara(cpf),
            telefone="(62) 3353-1234",
            endereco=dados_endereco(cep="76380-000"),
        ))

        self.assertResposta(resposta, 201)
        corpo = resposta.json()
        colaborador = Colaborador.objects.get(pk=corpo["id"])
        esperado = (cpf, "6233531234", "76380000")

        self.assertEqual(
            (corpo["documento"], corpo["telefone"], corpo["endereco"]["cep"]),
            esperado
        )
        self.assertEqual(
            (
                colaborador.documento,
                colaborador.telefone,
                colaborador.endereco.cep,
            ),
            esperado
        )

        resposta = self.editar(colaborador.id, {
            "telefone": "(62) 99999-0000",
            "endereco": dados_endereco(cep="76.380-000"),
        })

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        colaborador = Colaborador.objects.get(pk=colaborador.id)

        self.assertEqual(
            (corpo["telefone"], corpo["endereco"]["cep"]),
            ("62999990000", "76380000")
        )
        self.assertEqual(
            (colaborador.telefone, colaborador.endereco.cep),
            ("62999990000", "76380000")
        )

    def test_texto_fora_da_mascara_e_recusado(self):
        cpf = novo_cpf()

        for alteracoes, corpo in (
            (
                {"documento": f"CPF {com_mascara(cpf)}"},
                {"documento": [MENSAGEM_TAMANHO_CPF]},
            ),
            (
                {"documento": f"{cpf}a"},
                {"documento": [MENSAGEM_TAMANHO_CPF]},
            ),
            (
                {"telefone": "tel. 62988887777"},
                {"telefone": [MENSAGEM_TELEFONE]},
            ),
            (
                {"telefone": "6298888777²"},
                {"telefone": [MENSAGEM_TELEFONE]},
            ),
            (
                {"endereco": dados_endereco(cep="CEP 76380")},
                {"endereco": {"cep": [MENSAGEM_CEP]}},
            ),
            (
                {"endereco": dados_endereco(cep="7638000²")},
                {"endereco": {"cep": [MENSAGEM_CEP]}},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_colaborador(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

        # Só a gestora.
        self.assertEqual(Colaborador.objects.count(), 1)

    def test_entrada_acima_do_limite_e_recusada(self):
        for alteracoes, corpo in (
            (
                {"documento": novo_cpf() + "." * 10},
                {"documento": [MENSAGEM_TAMANHO_20]},
            ),
            (
                {"telefone": "62988887777" + "." * 10},
                {"telefone": [MENSAGEM_TAMANHO_20]},
            ),
            (
                {"endereco": dados_endereco(cep="76380000" + "-" * 3)},
                {"endereco": {"cep": [MENSAGEM_TAMANHO_10]}},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_colaborador(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

        self.assertEqual(Colaborador.objects.count(), 1)

    def test_documento_com_e_sem_mascara_e_duplicado(self):
        cpf = novo_cpf()
        outro = novo_cpf()

        for primeiro, segundo in (
            (cpf, com_mascara(cpf)),
            (com_mascara(outro), outro),
        ):
            with self.subTest(primeiro=primeiro, segundo=segundo):
                self.cadastrar_colaborador(documento=primeiro)

                resposta = self.cadastrar(
                    dados_colaborador(documento=segundo)
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"documento": [MENSAGEM_CPF_DUPLICADO]}
                )

        self.assertEqual(
            Colaborador.objects.filter(documento__in=[cpf, outro]).count(),
            2
        )

    def test_mesmo_documento_com_mascara_no_patch_nao_e_troca(self):
        colaborador = self.cadastrar_colaborador()
        outro = self.cadastrar_colaborador()

        resposta = self.editar(
            colaborador["id"],
            {"documento": com_mascara(colaborador["documento"])}
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            resposta.json()["documento"],
            colaborador["documento"]
        )

        # O CPF de outro colaborador também é uma troca.
        resposta = self.editar(
            colaborador["id"],
            {"documento": outro["documento"]}
        )

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_CPF_ALTERADO]}
        )
        self.assertEqual(
            Colaborador.objects.get(pk=colaborador["id"]).documento,
            colaborador["documento"]
        )

    def test_quantidade_de_digitos_do_telefone_e_do_cep(self):
        colaborador = self.cadastrar_colaborador()

        for telefone in ("629888877", "629888877771"):
            with self.subTest(telefone=telefone):
                resposta = self.cadastrar(
                    dados_colaborador(telefone=telefone)
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"telefone": [MENSAGEM_TELEFONE]}
                )

                resposta = self.editar(
                    colaborador["id"],
                    {"telefone": telefone}
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"telefone": [MENSAGEM_TELEFONE]}
                )

        for cep in ("7638000", "763800000"):
            with self.subTest(cep=cep):
                resposta = self.cadastrar(
                    dados_colaborador(endereco=dados_endereco(cep=cep))
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"endereco": {"cep": [MENSAGEM_CEP]}}
                )

                resposta = self.editar(
                    colaborador["id"],
                    {"endereco": dados_endereco(cep=cep)}
                )

                self.assertResposta(
                    resposta,
                    400,
                    {"endereco": {"cep": [MENSAGEM_CEP]}}
                )

        # A gestora e o colaborador cadastrado no começo.
        self.assertEqual(Colaborador.objects.count(), 2)
        colaborador = Colaborador.objects.get(pk=colaborador["id"])
        self.assertEqual(
            (colaborador.telefone, colaborador.endereco.cep),
            ("62988887777", "76380000")
        )

    def test_sobrescrito_no_documento_e_recusado_sem_500(self):
        cpf = novo_cpf()

        # O "²" no lugar do primeiro dígito, entre os nove que entram no
        # cálculo dos dígitos verificadores.
        resposta = self.cadastrar(dados_colaborador(documento=f"²{cpf[1:]}"))

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_TAMANHO_CPF]}
        )
        self.assertEqual(Colaborador.objects.count(), 1)

    def test_corrida_no_documento_vira_400_sem_gravar_nada(self):
        existente = self.cadastrar_colaborador()
        dados = dados_colaborador(
            documento=existente["documento"],
            acesso_sistema=True,
            cargo="TECNICO"
        )
        enderecos_antes = EnderecoColaborador.objects.count()

        # Simula dois envios ao mesmo tempo: a checagem de unicidade não vê o
        # colaborador já gravado, e só a restrição única do banco barra o
        # segundo, depois de o usuário dele já ter sido criado.
        with mock.patch.object(
            validacao,
            "documento_cadastrado",
            return_value=False
        ):
            resposta = self.cadastrar(dados)

        self.assertResposta(
            resposta,
            400,
            {"documento": [MENSAGEM_CPF_DUPLICADO]}
        )
        self.assertEqual(
            Colaborador.objects.filter(
                documento=existente["documento"]
            ).count(),
            1
        )
        self.assertEqual(
            EnderecoColaborador.objects.count(),
            enderecos_antes
        )
        self.assertFalse(
            get_user_model().objects.filter(
                username=dados["email"]
            ).exists()
        )
        self.assertEqual(mail.outbox, [])

    def test_outro_erro_de_integridade_continua_sendo_levantado(self):
        # O usuário da gestora já está ligado a ela.
        dados = dados_colaborador(usuario=self.gestora)
        del dados["endereco"]

        with self.assertRaises(IntegrityError):
            validacao.criar_com_documento_unico(
                Colaborador,
                dados,
                MENSAGEM_CPF_DUPLICADO
            )

        # O erro fica restrito ao savepoint: o banco continua respondendo.
        self.assertFalse(
            Colaborador.objects.filter(documento=dados["documento"]).exists()
        )

    def test_senha_provisoria_nao_e_o_cpf_com_nem_sem_mascara(self):
        cpf = novo_cpf()
        dados = dados_colaborador(
            documento=com_mascara(cpf),
            acesso_sistema=True,
            cargo="TECNICO"
        )

        resposta = self.cadastrar(dados)

        self.assertResposta(resposta, 201)
        self.assertEqual(len(mail.outbox), 1)
        usuario = get_user_model().objects.get(username=dados["email"])
        self.assertTrue(
            usuario.check_password(senha_do_email(mail.outbox[0]))
        )
        self.assertFalse(usuario.check_password(cpf))
        self.assertFalse(usuario.check_password(com_mascara(cpf)))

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
                {"endereco": dados_endereco(cep=None)},
                {"endereco": {"cep": [MENSAGEM_NULO]}},
            ),
        ):
            with self.subTest(**alteracoes):
                resposta = self.cadastrar(dados_colaborador(**alteracoes))

                self.assertResposta(resposta, 400, corpo)

        self.assertEqual(Colaborador.objects.count(), 1)

        # Um número é convertido em texto, como nos outros campos de texto.
        colaborador = self.cadastrar_colaborador(telefone=62988887777)

        self.assertEqual(colaborador["telefone"], "62988887777")
        self.assertEqual(
            Colaborador.objects.get(pk=colaborador["id"]).telefone,
            "62988887777"
        )

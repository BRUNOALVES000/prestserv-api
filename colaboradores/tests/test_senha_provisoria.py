import re

from django.core import mail
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from orcamentos.tests.base import criar_colaborador_do_grupo

from ..emails import enviar_credenciais_colaborador
from ..models import Colaborador
from ..senhas import gerar_senha_provisoria
from .test_cadastro import dados_colaborador
from .test_grupo_pelo_cargo import novo_cpf


ASSUNTO_CREDENCIAIS = "Credenciais de acesso ao PrestServ"

CARACTERES_AMBIGUOS = "0Oo1lI"

PADRAO_SENHA_DO_EMAIL = re.compile(
    r"^Senha provisória: (\S+)$",
    re.MULTILINE
)

RECUSA_CREDENCIAIS = {"detail": "Usuário e/ou senha incorreto(s)"}

SENHA_DEFINITIVA = "Quadro-Eletrico-2026"


def senha_do_email(mensagem):
    """A senha provisória, lida do texto puro do e-mail das credenciais."""
    encontrada = PADRAO_SENHA_DO_EMAIL.search(mensagem.body)

    if encontrada is None:
        raise AssertionError(
            "O e-mail das credenciais não traz a senha provisória."
        )

    return encontrada.group(1)


def html_do_email(mensagem):
    conteudo, _ = mensagem.alternatives[0]

    return conteudo


class GeracaoSenhaProvisoriaTests(SimpleTestCase):
    """A senha provisória sorteada para o e-mail das credenciais."""

    QUANTIDADE = 500

    def test_tem_12_caracteres_as_tres_classes_e_nenhum_ambiguo(self):
        for _ in range(self.QUANTIDADE):
            senha = gerar_senha_provisoria()

            with self.subTest(senha=senha):
                self.assertEqual(len(senha), 12)
                self.assertTrue(senha.isascii() and senha.isalnum())
                self.assertTrue(any(c.isupper() for c in senha))
                self.assertTrue(any(c.islower() for c in senha))
                self.assertTrue(any(c.isdigit() for c in senha))
                self.assertFalse(set(senha) & set(CARACTERES_AMBIGUOS))

    def test_duas_geracoes_seguidas_sao_diferentes(self):
        self.assertNotEqual(gerar_senha_provisoria(), gerar_senha_provisoria())

        senhas = {
            gerar_senha_provisoria() for _ in range(self.QUANTIDADE)
        }

        self.assertEqual(len(senhas), self.QUANTIDADE)

    def test_nunca_e_o_cpf(self):
        # O CPF é gravado só com dígitos, e a senha sempre tem letras.
        for _ in range(50):
            cpf = novo_cpf()
            senha = gerar_senha_provisoria()

            with self.subTest(cpf=cpf):
                self.assertFalse(senha.isdigit())
                self.assertNotEqual(senha, cpf)


# Cada colaborador com acesso ganha uma senha provisória: com o hasher padrão,
# cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class SenhaProvisoriaPelaApiTests(APITestCase):
    """
    A senha provisória do cadastro, da liberação do acesso e do reenvio de
    credenciais, pela API, com uma gestora que tem só as permissões do grupo
    de perfil: aleatória, enviada só no e-mail e com a troca obrigatória.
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

    def assertSemSenha(self, resposta, senha):
        self.assertNotIn(senha, resposta.content.decode("utf-8"))

    def assertEmailDasCredenciais(self, email, cpf):
        """
        Confere o único e-mail enviado, com a senha no texto e no HTML, sem
        o CPF e sem "None", e devolve a senha provisória dele.
        """
        self.assertEqual(len(mail.outbox), 1)

        mensagem = mail.outbox[0]

        self.assertEqual(mensagem.to, [email])
        self.assertEqual(mensagem.subject, ASSUNTO_CREDENCIAIS)

        senha = senha_do_email(mensagem)
        html = html_do_email(mensagem)

        self.assertIn(senha, html)

        for conteudo in (mensagem.body, html):
            self.assertNotIn("None", conteudo)
            self.assertNotIn(cpf, conteudo)

        mail.outbox.clear()

        return senha

    def cadastrar(self, dados):
        resposta = self.api.post(
            reverse("colaboradores-listar-criar"),
            dados,
            format="json"
        )

        self.assertResposta(resposta, 201)

        return resposta

    def cadastrar_com_acesso(self):
        dados = dados_colaborador(acesso_sistema=True, cargo="TECNICO")

        return self.cadastrar(dados), dados

    def editar(self, colaborador_id, dados):
        resposta = self.api.patch(
            reverse(
                "colaboradores-detalhar-atualizar",
                args=[colaborador_id]
            ),
            dados,
            format="json"
        )

        self.assertResposta(resposta, 200)

        return resposta

    def reenviar(self, colaborador_id):
        resposta = self.api.post(
            reverse(
                "colaboradores-reenviar-credenciais",
                args=[colaborador_id]
            ),
            format="json"
        )

        self.assertResposta(resposta, 200, {
            "detail": "Credenciais redefinidas e reenviadas com sucesso."
        })

        return resposta

    def entrar(self, username, senha):
        return APIClient().post(
            reverse("gerar_token"),
            {"username": username, "password": senha},
            format="json"
        )

    def trocar_senha(self, username, senha_atual, nova_senha):
        resposta = APIClient().post(
            reverse("redefinir_senha_pendente"),
            {
                "username": username,
                "senha_atual": senha_atual,
                "nova_senha": nova_senha,
                "confirmar_nova_senha": nova_senha,
            },
            format="json"
        )

        self.assertResposta(resposta, 200, {
            "detail": "Senha redefinida com sucesso. Faça login novamente."
        })

    def assertTrocaObrigatoria(self, username, senha):
        self.assertResposta(self.entrar(username, senha), 400, {
            "detail": ["Alteração de senha obrigatória."],
            "status_usuario": ["ALTERAR_SENHA_PENDENTE"],
            "username": [username],
        })

    def assertCredenciaisRecusadas(self, username, senha):
        self.assertResposta(
            self.entrar(username, senha),
            401,
            RECUSA_CREDENCIAIS
        )

    def senha_pendente(self, colaborador_id):
        return Colaborador.objects.get(pk=colaborador_id).alterar_senha_pendente

    def test_cadastro_com_acesso_entra_com_a_senha_do_email_e_cai_na_troca(self):
        resposta, dados = self.cadastrar_com_acesso()
        colaborador_id = resposta.json()["id"]
        email, cpf = dados["email"], dados["documento"]

        senha = self.assertEmailDasCredenciais(email, cpf)

        self.assertSemSenha(resposta, senha)
        self.assertTrue(resposta.json()["alterar_senha_pendente"])
        self.assertSemSenha(
            self.api.get(
                reverse(
                    "colaboradores-detalhar-atualizar",
                    args=[colaborador_id]
                )
            ),
            senha
        )

        self.assertCredenciaisRecusadas(email, cpf)
        self.assertTrocaObrigatoria(email, senha)

        # A troca com a senha do e-mail desliga a marcação, e a senha nova
        # entra.
        self.trocar_senha(email, senha, SENHA_DEFINITIVA)

        self.assertFalse(self.senha_pendente(colaborador_id))
        self.assertResposta(self.entrar(email, SENHA_DEFINITIVA), 200)

    def test_acesso_dado_na_edicao_cria_o_usuario_com_a_senha_do_email(self):
        dados = dados_colaborador()
        colaborador_id = self.cadastrar(dados).json()["id"]
        email, cpf = dados["email"], dados["documento"]

        self.assertEqual(mail.outbox, [])

        resposta = self.editar(colaborador_id, {
            "acesso_sistema": True,
            "cargo": "TECNICO",
        })

        senha = self.assertEmailDasCredenciais(email, cpf)

        self.assertSemSenha(resposta, senha)
        self.assertTrue(resposta.json()["alterar_senha_pendente"])
        self.assertCredenciaisRecusadas(email, cpf)
        self.assertTrocaObrigatoria(email, senha)

    def test_reativacao_do_acesso_gera_senha_nova_no_mesmo_usuario(self):
        resposta, dados = self.cadastrar_com_acesso()
        colaborador_id = resposta.json()["id"]
        usuario_id = resposta.json()["usuario"]
        email, cpf = dados["email"], dados["documento"]

        senha_do_cadastro = self.assertEmailDasCredenciais(email, cpf)

        # A retirada do acesso não envia e-mail.
        self.editar(colaborador_id, {
            "acesso_sistema": False,
            "cargo": "Eletricista",
        })

        self.assertEqual(mail.outbox, [])

        resposta = self.editar(colaborador_id, {
            "acesso_sistema": True,
            "cargo": "TECNICO",
        })

        senha = self.assertEmailDasCredenciais(email, cpf)

        self.assertEqual(resposta.json()["usuario"], usuario_id)
        self.assertNotEqual(senha, senha_do_cadastro)
        self.assertSemSenha(resposta, senha)
        self.assertTrue(resposta.json()["alterar_senha_pendente"])
        self.assertCredenciaisRecusadas(email, senha_do_cadastro)
        self.assertCredenciaisRecusadas(email, cpf)
        self.assertTrocaObrigatoria(email, senha)

    def test_reenvio_gera_senha_nova_e_a_anterior_deixa_de_funcionar(self):
        resposta, dados = self.cadastrar_com_acesso()
        colaborador_id = resposta.json()["id"]
        email, cpf = dados["email"], dados["documento"]

        senha_anterior = self.assertEmailDasCredenciais(email, cpf)

        reenvio = self.reenviar(colaborador_id)

        senha = self.assertEmailDasCredenciais(email, cpf)

        self.assertNotEqual(senha, senha_anterior)
        self.assertSemSenha(reenvio, senha)
        self.assertTrue(self.senha_pendente(colaborador_id))
        self.assertCredenciaisRecusadas(email, senha_anterior)
        self.assertCredenciaisRecusadas(email, cpf)
        self.assertTrocaObrigatoria(email, senha)

    def test_reenvio_depois_da_troca_exige_nova_troca(self):
        resposta, dados = self.cadastrar_com_acesso()
        colaborador_id = resposta.json()["id"]
        email, cpf = dados["email"], dados["documento"]

        self.trocar_senha(
            email,
            self.assertEmailDasCredenciais(email, cpf),
            SENHA_DEFINITIVA
        )

        self.assertFalse(self.senha_pendente(colaborador_id))

        self.reenviar(colaborador_id)

        senha = self.assertEmailDasCredenciais(email, cpf)

        self.assertTrue(self.senha_pendente(colaborador_id))
        self.assertCredenciaisRecusadas(email, SENHA_DEFINITIVA)
        self.assertTrocaObrigatoria(email, senha)

    def test_edicao_que_nao_da_o_acesso_nao_envia_email(self):
        resposta, dados = self.cadastrar_com_acesso()
        com_acesso_id = resposta.json()["id"]
        email, cpf = dados["email"], dados["documento"]
        senha = self.assertEmailDasCredenciais(email, cpf)

        sem_acesso_id = self.cadastrar(dados_colaborador()).json()["id"]

        self.assertEqual(mail.outbox, [])

        for colaborador_id in (com_acesso_id, sem_acesso_id):
            with self.subTest(colaborador_id=colaborador_id):
                self.editar(colaborador_id, {"telefone": "62977776666"})

                self.assertEqual(mail.outbox, [])

        # A senha provisória do cadastro continua a mesma.
        self.assertTrue(self.senha_pendente(com_acesso_id))
        self.assertTrocaObrigatoria(email, senha)

    def test_email_sem_senha_nao_e_enviado(self):
        colaborador = criar_colaborador_do_grupo("Técnico", "TECNICO")

        for senha in (None, ""):
            with self.subTest(senha=senha):
                with self.assertRaisesMessage(
                    ValueError,
                    "Senha provisória não informada."
                ):
                    enviar_credenciais_colaborador(colaborador, senha)

        self.assertEqual(mail.outbox, [])

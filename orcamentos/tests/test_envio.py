from datetime import time, timedelta
from smtplib import SMTPException
from unittest import mock

from django.core import mail
from django.core.mail.backends import locmem

from clientes.models import Cliente
from .base import (
    MENSAGEM_CLIENTE_INATIVO,
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    criar_cliente,
    criar_colaborador,
    criar_usuario,
    instante_local,
    relogio_em,
    url,
)


class RegistrarEnvioTests(OrcamentoAPITestCase):
    def setUp(self):
        self.orcamento_id = self.criar_a_enviar()

    def enviar(self, forma_envio, usuario=None, orcamento_id=None):
        return self.como(usuario or self.usuario_envio).post(
            url(
                "orcamentos-registrar-envio",
                orcamento_id or self.orcamento_id
            ),
            {"forma_envio": forma_envio},
            format="json"
        )

    def assertNaoEnviou(self, orcamento_id=None):
        orcamento = self.recarregar(orcamento_id or self.orcamento_id)
        self.assertEqual(orcamento.status, "A_ENVIAR")
        self.assertEqual(orcamento.forma_envio, "")
        self.assertIsNone(orcamento.enviado_em)
        self.assertIsNone(orcamento.enviado_por)
        self.assertEqual(len(mail.outbox), 0)

    def test_envio_manual(self):
        resposta = self.enviar("MANUAL")

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        self.assertEqual(set(corpo), {
            "id",
            "status",
            "forma_envio",
            "email_envio",
            "enviado_em",
            "detail",
        })
        self.assertEqual(corpo["id"], self.orcamento_id)
        self.assertEqual(corpo["status"], "AGUARDANDO_APROVACAO")
        self.assertEqual(corpo["forma_envio"], "MANUAL")
        self.assertEqual(corpo["email_envio"], "")
        self.assertEqual(
            corpo["detail"],
            "Envio do orçamento registrado com sucesso."
        )
        self.assertEqual(len(mail.outbox), 0)

        # O mesmo instante sai em UTC ("Z") na resposta da ação e com
        # -03:00 no detalhe.
        self.assertTrue(corpo["enviado_em"].endswith("Z"))
        detalhe = self.detalhe(self.orcamento_id)
        self.assertTrue(detalhe["enviado_em"].endswith("-03:00"))
        self.assertMesmoInstante(corpo["enviado_em"], detalhe["enviado_em"])
        self.assertEqual(detalhe["enviado_por"], self.usuario_envio.id)
        self.assertEqual(detalhe["enviado_por_nome"], "Envio")
        self.assertEqual(detalhe["forma_envio"], "MANUAL")

    def test_envio_por_email(self):
        resposta = self.enviar("EMAIL")

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        self.assertEqual(corpo["status"], "AGUARDANDO_APROVACAO")
        self.assertEqual(corpo["forma_envio"], "EMAIL")
        self.assertEqual(corpo["email_envio"], "joao@exemplo.com")

        self.assertEqual(len(mail.outbox), 1)
        mensagem = mail.outbox[0]
        self.assertEqual(mensagem.to, ["joao@exemplo.com"])
        self.assertEqual(
            mensagem.subject,
            f"Proposta comercial - Orçamento nº {self.orcamento_id}"
        )
        self.assertEqual(
            [tipo for _, tipo in mensagem.alternatives],
            ["text/html"]
        )
        self.assertEqual(len(mensagem.attachments), 1)
        nome_arquivo, conteudo, tipo = mensagem.attachments[0]
        self.assertEqual(nome_arquivo, f"orcamento_{self.orcamento_id}.pdf")
        self.assertEqual(tipo, "application/pdf")
        self.assertTrue(conteudo.startswith(b"%PDF"))

    def test_email_vai_para_o_endereco_do_snapshot(self):
        Cliente.objects.filter(pk=self.cliente.pk).update(
            email="novo@exemplo.com"
        )

        resposta = self.enviar("EMAIL")

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["email_envio"], "joao@exemplo.com")
        self.assertEqual(mail.outbox[0].to, ["joao@exemplo.com"])

    def test_nome_de_quem_enviou_no_detalhe(self):
        com_colaborador = criar_usuario(
            "bia@prestserv.test", "Bia", ["enviar_orcamento"]
        )
        criar_colaborador("Bia Atendente", "ATENDENTE", usuario=com_colaborador)
        so_first_name = criar_usuario(
            "bruno@prestserv.test", "Bruno", ["enviar_orcamento"]
        )
        sem_first_name = criar_usuario(
            "anonimo@prestserv.test", "", ["enviar_orcamento"]
        )

        casos = [
            ("nome do colaborador", com_colaborador, "Bia Atendente"),
            ("first_name", so_first_name, "Bruno"),
            ("username", sem_first_name, "anonimo@prestserv.test"),
        ]

        for descricao, usuario, nome in casos:
            with self.subTest(descricao):
                orcamento_id = self.criar_a_enviar()

                resposta = self.enviar(
                    "MANUAL",
                    usuario=usuario,
                    orcamento_id=orcamento_id
                )

                self.assertResposta(resposta, 200)
                self.assertEqual(
                    self.detalhe(orcamento_id)["enviado_por_nome"],
                    nome
                )

    def test_sem_permissao_e_recusado_com_403(self):
        resposta = self.enviar("EMAIL", usuario=self.usuario_sem_permissao)

        self.assertResposta(resposta, 403, {
            "detail": "O usuário não possui permissão para enviar orçamentos."
        })
        self.assertNaoEnviou()

    def test_status_errado_vem_antes_da_permissao(self):
        self.registrar_envio(self.orcamento_id)
        enviado_em = self.recarregar(self.orcamento_id).enviado_em

        for usuario in (self.usuario_envio, self.usuario_sem_permissao):
            with self.subTest(usuario.username):
                resposta = self.enviar("MANUAL", usuario=usuario)

                self.assertResposta(resposta, 400, {
                    "non_field_errors": [
                        "Somente orçamentos com status A enviar podem "
                        "ter o envio registrado."
                    ]
                })
                orcamento = self.recarregar(self.orcamento_id)
                self.assertEqual(orcamento.status, "AGUARDANDO_APROVACAO")
                self.assertEqual(orcamento.enviado_em, enviado_em)

    def test_cliente_inativo_e_recusado(self):
        self.desativar_cliente()

        resposta = self.enviar("MANUAL")

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoEnviou()

    def test_orcamento_vencido_e_recusado(self):
        validade = self.recarregar(self.orcamento_id).data_validade

        with relogio_em(instante_local(validade + timedelta(days=1))):
            resposta = self.enviar("EMAIL")
            detalhe = self.detalhe(self.orcamento_id)
            lista = self.listar()

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "O orçamento não pode ser enviado porque sua data "
                "de validade já passou."
            ]
        })
        self.assertNaoEnviou()
        self.assertTrue(detalhe["esta_vencido"])
        self.assertTrue(lista[0]["esta_vencido"])
        self.assertFalse(self.detalhe(self.orcamento_id)["esta_vencido"])

    def test_ultimo_dia_de_validade_ainda_aceita_o_envio(self):
        validade = self.recarregar(self.orcamento_id).data_validade

        with relogio_em(instante_local(validade, time(23, 59))):
            resposta = self.enviar("MANUAL")

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "AGUARDANDO_APROVACAO")

    def test_email_sem_endereco_no_snapshot_e_recusado(self):
        cliente_sem_email, endereco = criar_cliente("Pedro Lima", email=None)
        orcamento_id = self.criar_a_enviar(
            cliente=cliente_sem_email,
            endereco=endereco
        )

        resposta = self.enviar("EMAIL", orcamento_id=orcamento_id)

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "O orçamento não possui e-mail do cliente registrado "
                "no snapshot para envio."
            ]
        })
        self.assertNaoEnviou(orcamento_id)

    def test_falha_no_envio_do_email_devolve_500_sem_mudar_status(self):
        # O e-mail sai antes de gravar o envio, e a falha não é tratada.
        api = self.como(self.usuario_envio)
        api.raise_request_exception = False

        with (
            mock.patch.object(
                locmem.EmailBackend,
                "send_messages",
                side_effect=SMTPException("falha simulada")
            ),
            self.assertLogs("orcamentos.emails", "ERROR"),
            self.assertLogs("django.request", "ERROR"),
        ):
            resposta = api.post(
                url("orcamentos-registrar-envio", self.orcamento_id),
                {"forma_envio": "EMAIL"},
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNaoEnviou()


class PdfOrcamentoTests(OrcamentoAPITestCase):
    def baixar(self, orcamento_id, usuario=None, parametros=None):
        return self.como(usuario or self.usuario_consulta).get(
            url("orcamentos-pdf", orcamento_id),
            parametros or {}
        )

    def test_inline_ou_download(self):
        orcamento_id = self.criar_a_enviar()
        nome_arquivo = f'filename="orcamento_{orcamento_id}.pdf"'

        casos = [
            ({}, "inline"),
            ({"download": "nao"}, "inline"),
            ({"download": "1"}, "attachment"),
            ({"download": "true"}, "attachment"),
            ({"download": "SIM"}, "attachment"),
        ]

        for parametros, disposicao in casos:
            with self.subTest(parametros):
                resposta = self.baixar(orcamento_id, parametros=parametros)

                self.assertEqual(resposta.status_code, 200)
                self.assertEqual(resposta["Content-Type"], "application/pdf")
                self.assertEqual(
                    resposta["Content-Disposition"],
                    f"{disposicao}; {nome_arquivo}"
                )
                self.assertTrue(resposta.content.startswith(b"%PDF"))

    def test_disponivel_a_partir_de_a_enviar(self):
        a_enviar = self.criar_a_enviar()
        aguardando = self.criar_aguardando_aprovacao()
        aprovado = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado)
        reprovado = self.criar_aguardando_aprovacao()
        self.reprovar(reprovado)

        for orcamento_id in (a_enviar, aguardando, aprovado, reprovado):
            with self.subTest(self.recarregar(orcamento_id).status):
                resposta = self.baixar(orcamento_id)

                self.assertEqual(resposta.status_code, 200)
                self.assertTrue(resposta.content.startswith(b"%PDF"))

    def test_indisponivel_antes_da_proposta(self):
        orcamento_id = self.criar_em_definicao_tecnica()

        resposta = self.baixar(orcamento_id)

        self.assertResposta(resposta, 400, {
            "detail": (
                "O orçamento ainda não possui uma proposta comercial "
                "disponível para geração do PDF."
            )
        })

    def test_sem_view_orcamento_e_recusado(self):
        orcamento_id = self.criar_a_enviar()

        resposta = self.baixar(orcamento_id, self.usuario_sem_permissao)

        self.assertResposta(resposta, 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_MODEL
        })

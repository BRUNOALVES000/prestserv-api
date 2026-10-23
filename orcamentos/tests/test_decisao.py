from datetime import timedelta

from .base import (
    MENSAGEM_CLIENTE_INATIVO,
    OrcamentoAPITestCase,
    instante_local,
    relogio_em,
    url,
)


MENSAGEM_SEM_PERMISSAO_DECISAO = (
    "O usuário não possui permissão para registrar a decisão do orçamento."
)

MENSAGEM_NAO_AGUARDANDO = "O orçamento não está aguardando aprovação."

MENSAGEM_VENCIDO = (
    "O orçamento está vencido e não pode receber uma decisão."
)


class DecisaoTestCase(OrcamentoAPITestCase):
    acao = None

    def setUp(self):
        self.orcamento_id = self.criar_aguardando_aprovacao()

    def decidir(self, dados=None, usuario=None, orcamento_id=None):
        return self.como(usuario or self.usuario_decisao).post(
            url(self.acao, orcamento_id or self.orcamento_id),
            dados or {},
            format="json"
        )

    def assertNaoDecidiu(self, orcamento_id=None):
        orcamento = self.recarregar(orcamento_id or self.orcamento_id)
        self.assertEqual(orcamento.status, "AGUARDANDO_APROVACAO")
        self.assertIsNone(orcamento.decisao_em)
        self.assertIsNone(orcamento.decisao_registrada_por)
        self.assertEqual(orcamento.motivo_reprovacao, "")

    def orcamentos_fora_de_aguardando(self):
        a_enviar = self.criar_a_enviar()
        aprovado = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado)
        reprovado = self.criar_aguardando_aprovacao()
        self.reprovar(reprovado)

        return {
            "A_ENVIAR": a_enviar,
            "APROVADO": aprovado,
            "REPROVADO": reprovado,
        }


class AprovarOrcamentoTests(DecisaoTestCase):
    acao = "orcamentos-aprovar"

    def test_aprova_e_ignora_o_corpo(self):
        resposta = self.decidir({
            "motivo_reprovacao": "PRECO",
            "descricao_motivo_reprovacao": "Ignorado",
        })

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        self.assertEqual(set(corpo), {
            "id",
            "status",
            "decisao_em",
            "decisao_registrada_por",
            "detail",
        })
        self.assertEqual(corpo["id"], self.orcamento_id)
        self.assertEqual(corpo["status"], "APROVADO")
        self.assertEqual(
            corpo["decisao_registrada_por"],
            self.usuario_decisao.id
        )
        self.assertEqual(corpo["detail"], "Orçamento aprovado com sucesso.")

        # O mesmo instante sai em UTC ("Z") na resposta da ação e com
        # -03:00 no detalhe.
        self.assertTrue(corpo["decisao_em"].endswith("Z"))
        detalhe = self.detalhe(self.orcamento_id)
        self.assertTrue(detalhe["decisao_em"].endswith("-03:00"))
        self.assertMesmoInstante(corpo["decisao_em"], detalhe["decisao_em"])
        self.assertEqual(detalhe["decisao_registrada_por_nome"], "Decisão")
        self.assertEqual(detalhe["motivo_reprovacao"], "")
        self.assertEqual(detalhe["descricao_motivo_reprovacao"], "")

    def test_sem_permissao_e_recusado_com_403(self):
        resposta = self.decidir(usuario=self.usuario_sem_permissao)

        self.assertResposta(resposta, 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_DECISAO
        })
        self.assertNaoDecidiu()

    def test_status_errado_vem_antes_da_permissao(self):
        # Para a decisão normal (aprovar e reprovar), APROVADO e REPROVADO
        # são finais. O reprovado tem uma rota própria de aprovação.
        for status, orcamento_id in self.orcamentos_fora_de_aguardando().items():
            for usuario in (self.usuario_decisao, self.usuario_sem_permissao):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.decidir(
                        usuario=usuario,
                        orcamento_id=orcamento_id
                    )

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_NAO_AGUARDANDO]
                    })
                    self.assertEqual(
                        self.recarregar(orcamento_id).status,
                        status
                    )

    def test_orcamento_vencido_e_recusado(self):
        validade = self.recarregar(self.orcamento_id).data_validade

        with relogio_em(instante_local(validade + timedelta(days=1))):
            resposta = self.decidir()

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_VENCIDO]
        })
        self.assertNaoDecidiu()

    def test_esta_vencido_so_antes_da_decisao(self):
        decidido_id = self.criar_aguardando_aprovacao()
        self.aprovar(decidido_id)
        validade = self.recarregar(self.orcamento_id).data_validade

        with relogio_em(instante_local(validade + timedelta(days=1))):
            aguardando = self.detalhe(self.orcamento_id)
            aprovado = self.detalhe(decidido_id)

        self.assertTrue(aguardando["esta_vencido"])
        self.assertFalse(aprovado["esta_vencido"])

    def test_cliente_inativo_e_recusado(self):
        # O cliente é conferido antes da permissão.
        self.desativar_cliente()

        for usuario in (self.usuario_decisao, self.usuario_sem_permissao):
            with self.subTest(usuario=usuario.username):
                resposta = self.decidir(usuario=usuario)

                self.assertResposta(resposta, 400, {
                    "cliente": [MENSAGEM_CLIENTE_INATIVO]
                })

        self.assertNaoDecidiu()


class ReprovarOrcamentoTests(DecisaoTestCase):
    acao = "orcamentos-reprovar"

    def test_reprova_com_motivo(self):
        resposta = self.decidir({"motivo_reprovacao": "PRECO"})

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        decisao_em = corpo.pop("decisao_em")
        self.assertTrue(decisao_em.endswith("Z"))
        self.assertEqual(corpo, {
            "id": self.orcamento_id,
            "status": "REPROVADO",
            "motivo_reprovacao": "PRECO",
            "descricao_motivo_reprovacao": "",
            "decisao_registrada_por": self.usuario_decisao.id,
            "detail": "Orçamento reprovado com sucesso.",
        })

        detalhe = self.detalhe(self.orcamento_id)
        self.assertMesmoInstante(decisao_em, detalhe["decisao_em"])
        self.assertEqual(detalhe["motivo_reprovacao"], "PRECO")

    def test_reprova_com_outro_e_descricao(self):
        resposta = self.decidir({
            "motivo_reprovacao": "OUTRO",
            "descricao_motivo_reprovacao": "  Cliente adiou a obra  ",
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["motivo_reprovacao"], "OUTRO")
        self.assertEqual(
            resposta.json()["descricao_motivo_reprovacao"],
            "Cliente adiou a obra"
        )
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(orcamento.status, "REPROVADO")
        self.assertEqual(
            orcamento.descricao_motivo_reprovacao,
            "Cliente adiou a obra"
        )

    def test_motivo_invalido_ou_ausente_e_recusado(self):
        casos = [
            (
                "OUTRO sem descrição",
                {"motivo_reprovacao": "OUTRO"},
                {"descricao_motivo_reprovacao": [
                    "Descreva o motivo da reprovação quando a opção "
                    "Outro for selecionada."
                ]},
            ),
            (
                "sem motivo",
                {},
                {"motivo_reprovacao": ["Este campo é obrigatório."]},
            ),
        ]

        for descricao, dados, erro in casos:
            with self.subTest(descricao):
                resposta = self.decidir(dados)

                self.assertResposta(resposta, 400, erro)
                self.assertNaoDecidiu()

    def test_sem_permissao_e_recusado_com_403(self):
        resposta = self.decidir(
            {"motivo_reprovacao": "PRECO"},
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 403, {
            "detail": MENSAGEM_SEM_PERMISSAO_DECISAO
        })
        self.assertNaoDecidiu()

    def test_status_errado_vem_antes_da_permissao(self):
        for status, orcamento_id in self.orcamentos_fora_de_aguardando().items():
            for usuario in (self.usuario_decisao, self.usuario_sem_permissao):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.decidir(
                        {"motivo_reprovacao": "PRAZO"},
                        usuario=usuario,
                        orcamento_id=orcamento_id
                    )

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_NAO_AGUARDANDO]
                    })
                    self.assertEqual(
                        self.recarregar(orcamento_id).status,
                        status
                    )

    def test_orcamento_vencido_e_recusado(self):
        validade = self.recarregar(self.orcamento_id).data_validade

        with relogio_em(instante_local(validade + timedelta(days=1))):
            resposta = self.decidir({"motivo_reprovacao": "PRECO"})

        self.assertResposta(resposta, 400, {
            "non_field_errors": [MENSAGEM_VENCIDO]
        })
        self.assertNaoDecidiu()

    def test_cliente_inativo_e_recusado(self):
        # O cliente é conferido antes da permissão.
        self.desativar_cliente()

        for usuario in (self.usuario_decisao, self.usuario_sem_permissao):
            with self.subTest(usuario=usuario.username):
                resposta = self.decidir(
                    {"motivo_reprovacao": "PRECO"},
                    usuario=usuario
                )

                self.assertResposta(resposta, 400, {
                    "cliente": [MENSAGEM_CLIENTE_INATIVO]
                })

        self.assertNaoDecidiu()

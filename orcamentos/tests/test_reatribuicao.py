from datetime import datetime, time, timedelta

from ..models import ReatribuicaoAvaliadorOrcamento
from .base import (
    CAMPOS_REATRIBUICAO,
    MENSAGEM_CLIENTE_INATIVO,
    OrcamentoAPITestCase,
    criar_avaliador,
    hoje,
    instante_local,
    relogio_em,
    url,
)


MENSAGEM_SEM_PERMISSAO = (
    "O usuário não possui permissão para reatribuir avaliações de orçamento."
)

MENSAGEM_STATUS = (
    "O avaliador somente pode ser reatribuído durante a etapa de avaliação "
    "técnica."
)


class ReatribuirAvaliadorTests(OrcamentoAPITestCase):
    def setUp(self):
        self.orcamento_id = self.criar_em_avaliacao_tecnica()
        self.data_atual = hoje() + timedelta(days=2)

    def reatribuir(self, dados, usuario=None, orcamento_id=None):
        return self.como(usuario or self.usuario_reatribuicao).post(
            url(
                "orcamentos-reatribuir-avaliador",
                orcamento_id or self.orcamento_id
            ),
            dados,
            format="json"
        )

    def dados(self, **extra):
        return {
            "avaliador_novo": self.colaborador_gestor.id,
            "motivo": "Carlos de férias",
            "nova_data_avaliacao": (
                hoje() + timedelta(days=5)
            ).isoformat(),
            **extra,
        }

    def assertNaoReatribuiu(self, status="AVALIACAO_TECNICA"):
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(orcamento.status, status)
        self.assertEqual(
            orcamento.avaliador_responsavel,
            self.colaborador_tecnico
        )
        self.assertEqual(orcamento.data_avaliacao, self.data_atual)
        self.assertFalse(ReatribuicaoAvaliadorOrcamento.objects.exists())

    def test_reatribui_com_nova_data(self):
        nova_data = hoje() + timedelta(days=5)

        resposta = self.reatribuir(
            self.dados(motivo="  Carlos de férias  ")
        )

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "AVALIACAO_TECNICA",
            "detail": "Avaliador reatribuído com sucesso.",
        })
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(orcamento.avaliador_responsavel, self.colaborador_gestor)
        self.assertEqual(orcamento.data_avaliacao, nova_data)

        registro = ReatribuicaoAvaliadorOrcamento.objects.get(
            orcamento_id=self.orcamento_id
        )
        self.assertEqual(registro.avaliador_anterior, self.colaborador_tecnico)
        self.assertEqual(registro.avaliador_novo, self.colaborador_gestor)
        self.assertEqual(registro.alterado_por, self.usuario_reatribuicao)
        self.assertEqual(registro.motivo, "Carlos de férias")
        self.assertEqual(registro.data_anterior, self.data_atual)
        self.assertEqual(registro.data_nova, nova_data)

        self.assertEqual(
            self.detalhe(self.orcamento_id)[
                "quantidade_reatribuicoes_avaliador"
            ],
            1
        )

    def test_sem_nova_data_mantem_a_data_atual(self):
        # Sem nova data, a reatribuição mantém a data atual da avaliação,
        # desde que ela não tenha passado. Ainda não está decidido se a
        # nova data deveria ser obrigatória.
        dados = self.dados()
        del dados["nova_data_avaliacao"]

        resposta = self.reatribuir(dados)

        self.assertResposta(resposta, 200, {
            "id": self.orcamento_id,
            "status": "AVALIACAO_TECNICA",
            "detail": "Avaliador reatribuído com sucesso.",
        })
        orcamento = self.recarregar(self.orcamento_id)
        self.assertEqual(orcamento.avaliador_responsavel, self.colaborador_gestor)
        self.assertEqual(orcamento.data_avaliacao, self.data_atual)

        registro = ReatribuicaoAvaliadorOrcamento.objects.get(
            orcamento_id=self.orcamento_id
        )
        self.assertEqual(registro.data_anterior, self.data_atual)
        self.assertEqual(registro.data_nova, self.data_atual)

    def test_sem_permissao_e_recusado_com_403(self):
        resposta = self.reatribuir(
            self.dados(),
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 403, {
            "detail": (
                "O usuário não possui permissão para reatribuir "
                "avaliações de orçamento."
            )
        })
        self.assertNaoReatribuiu()

    def test_status_errado_vem_antes_da_permissao(self):
        self.concluir_avaliacao(self.orcamento_id)

        for usuario in (self.usuario_reatribuicao, self.usuario_sem_permissao):
            with self.subTest(usuario.username):
                resposta = self.reatribuir(self.dados(), usuario=usuario)

                self.assertResposta(resposta, 400, {
                    "non_field_errors": [MENSAGEM_STATUS]
                })
                self.assertNaoReatribuiu(status="PRECIFICACAO")

    def test_cliente_inativo_vem_antes_da_permissao(self):
        self.desativar_cliente()

        resposta = self.reatribuir(
            self.dados(),
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoReatribuiu()

    def test_permissao_vem_antes_das_regras_do_corpo(self):
        # O novo avaliador e a nova data são conferidos depois da permissão.
        casos = [
            (
                "mesmo avaliador",
                self.dados(avaliador_novo=self.colaborador_tecnico.id),
            ),
            (
                "avaliador inelegível",
                self.dados(
                    avaliador_novo=criar_avaliador(
                        "Atendente",
                        cargo="ATENDENTE"
                    ).id
                ),
            ),
            (
                "nova data anterior a hoje",
                self.dados(
                    nova_data_avaliacao=(
                        hoje() - timedelta(days=1)
                    ).isoformat()
                ),
            ),
        ]

        for descricao, dados in casos:
            with self.subTest(descricao):
                resposta = self.reatribuir(
                    dados,
                    usuario=self.usuario_sem_permissao
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO
                })
                self.assertNaoReatribuiu()

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        self.concluir_avaliacao(self.orcamento_id)

        resposta = self.reatribuir(
            self.dados(motivo="   "),
            usuario=self.usuario_sem_permissao
        )

        self.assertResposta(resposta, 400, {
            "motivo": ["Este campo não pode estar em branco."]
        })
        self.assertNaoReatribuiu(status="PRECIFICACAO")

    def test_status_errado_e_recusado(self):
        self.concluir_avaliacao(self.orcamento_id)

        resposta = self.reatribuir(self.dados())

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "O avaliador somente pode ser reatribuído durante "
                "a etapa de avaliação técnica."
            ]
        })
        self.assertNaoReatribuiu(status="PRECIFICACAO")

    def test_cliente_inativo_e_recusado(self):
        self.desativar_cliente()

        resposta = self.reatribuir(self.dados())

        self.assertResposta(resposta, 400, {
            "cliente": [MENSAGEM_CLIENTE_INATIVO]
        })
        self.assertNaoReatribuiu()

    def test_mesmo_avaliador_e_recusado(self):
        resposta = self.reatribuir(
            self.dados(avaliador_novo=self.colaborador_tecnico.id)
        )

        self.assertResposta(resposta, 400, {
            "avaliador_novo": [
                "O novo avaliador deve ser diferente do avaliador "
                "responsável atual."
            ]
        })
        self.assertNaoReatribuiu()

    def test_novo_avaliador_inelegivel_e_recusado(self):
        atendente = criar_avaliador("Atendente", cargo="ATENDENTE")

        resposta = self.reatribuir(self.dados(avaliador_novo=atendente.id))

        self.assertResposta(resposta, 400, {
            "avaliador_novo": [
                "A avaliação técnica deve ser atribuída "
                "a um Técnico ou Gestor."
            ]
        })
        self.assertNaoReatribuiu()

    def test_nova_data_anterior_a_hoje_e_recusada(self):
        resposta = self.reatribuir(self.dados(
            nova_data_avaliacao=(hoje() - timedelta(days=1)).isoformat()
        ))

        self.assertResposta(resposta, 400, {
            "nova_data_avaliacao": [
                "A nova data da avaliação não pode ser anterior "
                "à data atual."
            ]
        })
        self.assertNaoReatribuiu()

    def test_sem_nova_data_com_a_data_atual_vencida_e_recusado(self):
        dados = self.dados()
        del dados["nova_data_avaliacao"]

        with relogio_em(
            instante_local(self.data_atual + timedelta(days=1))
        ):
            resposta = self.reatribuir(dados)

        self.assertResposta(resposta, 400, {
            "nova_data_avaliacao": [
                "A data atual da avaliação já passou. Informe uma "
                "nova data para a reatribuição."
            ]
        })
        self.assertNaoReatribuiu()

    def test_motivo_em_branco_ou_ausente_e_recusado(self):
        sem_motivo = self.dados()
        del sem_motivo["motivo"]

        casos = [
            (
                "em branco",
                self.dados(motivo="   "),
                "Este campo não pode estar em branco.",
            ),
            ("ausente", sem_motivo, "Este campo é obrigatório."),
        ]

        for descricao, dados, mensagem in casos:
            with self.subTest(descricao):
                resposta = self.reatribuir(dados)

                self.assertResposta(resposta, 400, {"motivo": [mensagem]})
                self.assertNaoReatribuiu()


class ListarReatribuicoesTests(OrcamentoAPITestCase):
    def listar_reatribuicoes(self, orcamento_id, usuario=None):
        return self.como(usuario or self.usuario_consulta).get(
            url("orcamentos-reatribuicoes-avaliador", orcamento_id)
        )

    def reatribuir(self, orcamento_id, avaliador, nova_data, motivo):
        resposta = self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": avaliador.id,
                "motivo": motivo,
                "nova_data_avaliacao": nova_data.isoformat(),
            },
            format="json"
        )

        self.assertResposta(resposta, 200)

    def test_campos_ordem_e_nomes(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()
        data_inicial = hoje() + timedelta(days=2)
        primeira_data = hoje() + timedelta(days=4)
        segunda_data = hoje() + timedelta(days=6)
        segundo_instante = instante_local(hoje(), time(10, 0))

        with relogio_em(instante_local(hoje(), time(9, 0))):
            self.reatribuir(
                orcamento_id,
                self.colaborador_gestor,
                primeira_data,
                "Carlos de férias"
            )

        with relogio_em(segundo_instante):
            self.reatribuir(
                orcamento_id,
                self.colaborador_tecnico,
                segunda_data,
                "Carlos voltou"
            )

        resposta = self.listar_reatribuicoes(orcamento_id)

        self.assertResposta(resposta, 200)
        corpo = resposta.json()
        self.assertEqual(len(corpo), 2)

        for registro in corpo:
            self.assertEqual(set(registro), CAMPOS_REATRIBUICAO)

        mais_recente, mais_antiga = corpo
        alterado_em = mais_recente.pop("alterado_em")
        self.assertTrue(alterado_em.endswith("-03:00"))
        self.assertEqual(datetime.fromisoformat(alterado_em), segundo_instante)
        self.assertEqual(mais_recente, {
            "id": ReatribuicaoAvaliadorOrcamento.objects.get(
                motivo="Carlos voltou"
            ).id,
            "orcamento": orcamento_id,
            "avaliador_anterior": self.colaborador_gestor.id,
            "avaliador_anterior_nome": "Ana Gestora",
            "avaliador_novo": self.colaborador_tecnico.id,
            "avaliador_novo_nome": "Carlos Técnico",
            "alterado_por": self.usuario_reatribuicao.id,
            "alterado_por_nome": "Reatribuição",
            "motivo": "Carlos voltou",
            "data_anterior": primeira_data.isoformat(),
            "data_nova": segunda_data.isoformat(),
        })
        self.assertEqual(mais_antiga["motivo"], "Carlos de férias")
        self.assertEqual(mais_antiga["data_anterior"], data_inicial.isoformat())
        self.assertEqual(
            mais_antiga["avaliador_anterior"],
            self.colaborador_tecnico.id
        )

    def test_sem_reatribuicoes_devolve_lista_vazia(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.listar_reatribuicoes(orcamento_id)

        self.assertResposta(resposta, 200, [])

    def test_sem_view_orcamento_e_recusado(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.listar_reatribuicoes(
            orcamento_id,
            self.usuario_sem_permissao
        )

        self.assertEqual(resposta.status_code, 403)

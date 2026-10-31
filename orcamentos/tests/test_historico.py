from datetime import time, timedelta
from decimal import Decimal
from smtplib import SMTPException
from unittest import mock

from django.contrib.auth.models import Permission
from django.core.mail.backends import locmem
from django.test import Client
from django.urls import reverse

from servicos.models import Servico

from ..enums import AcaoHistoricoOrcamentoEnum, StatusOrcamentoEnum
from ..fluxo import (
    TRANSICOES_PERMITIDAS,
    TransicaoNaoPermitida,
    registrar_transicao,
)
from ..models import (
    HistoricoOrcamento,
    Orcamento,
    ReatribuicaoAvaliadorOrcamento,
)
from .base import (
    OrcamentoAPITestCase,
    hoje,
    instante_local,
    relogio_em,
    url,
)


class HistoricoTestCase(OrcamentoAPITestCase):
    """Atalhos para ler o histórico e para as ações usadas nos testes."""

    def historico(self, orcamento_id):
        return [
            (
                registro.acao,
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
            )
            for registro in HistoricoOrcamento.objects.filter(
                orcamento_id=orcamento_id
            )
        ]

    def ultimo_registro(self, orcamento_id):
        return HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).last()

    def assertAcrescentou(self, orcamento_id, esperado, *registro):
        esperado.append(registro)
        self.assertEqual(self.historico(orcamento_id), esperado)

    def editar(self, orcamento_id, dados):
        return self.como(self.usuario_edicao).patch(
            url("orcamentos-detalhar-atualizar-rascunho", orcamento_id),
            dados,
            format="json"
        )

    def reatribuir(self, orcamento_id, motivo="Carlos de férias"):
        return self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": self.colaborador_gestor.id,
                "motivo": motivo,
                "nova_data_avaliacao": (
                    hoje() + timedelta(days=5)
                ).isoformat(),
            },
            format="json"
        )

    def criar_reprovado(self):
        orcamento_id = self.criar_aguardando_aprovacao()
        self.reprovar(orcamento_id)
        return orcamento_id

    def recusar(self, orcamento_id, rota, usuario, dados, status_http):
        antes = self.historico(orcamento_id)

        resposta = self.como(usuario).post(
            url(rota, orcamento_id),
            dados,
            format="json"
        )

        self.assertResposta(resposta, status_http)
        self.assertEqual(self.historico(orcamento_id), antes)


class HistoricoCriacaoTests(HistoricoTestCase):
    def test_rascunho_gera_um_registro_de_criacao(self):
        orcamento_id = self.criar_rascunho()

        self.assertEqual(self.historico(orcamento_id), [
            ("CRIACAO", "", "RASCUNHO", self.usuario_criacao),
        ])
        registro = self.ultimo_registro(orcamento_id)
        self.assertEqual(registro.motivo, "")
        self.assertEqual(registro.dados, {})

    def test_completo_gera_um_registro_no_status_em_que_nasce(self):
        # O orçamento completo avança na mesma requisição. O histórico
        # mostra só a criação, já no status final.
        casos = [
            ("só FIXO", self.criar_a_enviar, "A_ENVIAR"),
            (
                "com AVALIACAO",
                self.criar_em_definicao_tecnica,
                "DEFINICAO_TECNICA",
            ),
        ]

        for descricao, criar, status in casos:
            with self.subTest(descricao):
                orcamento_id = criar()

                self.assertEqual(self.historico(orcamento_id), [
                    ("CRIACAO", "", status, self.usuario_criacao),
                ])

    def test_registrado_em_segue_o_relogio(self):
        instante = instante_local(hoje(), time(9, 30))

        with relogio_em(instante):
            orcamento_id = self.criar_rascunho()

        self.assertEqual(
            self.ultimo_registro(orcamento_id).registrado_em,
            instante
        )

    def test_criacao_recusada_nao_grava(self):
        # Uma recusa na validação e outra dentro da transação, depois de
        # o orçamento e os itens já terem sido gravados.
        servicos = [
            Servico.objects.create(
                nome=f"Obra grande {numero}",
                tipo_preco="FIXO",
                preco=Decimal("9000000.00"),
                unidade_medida="METRO",
            )
            for numero in (1, 2)
        ]

        casos = [
            ("sem motivo do rascunho", {"cliente": self.cliente.id}),
            (
                "total acima do limite",
                {
                    "cliente": self.cliente.id,
                    "endereco_cliente": self.endereco.id,
                    "itens": [
                        {"servico": servico.id, "quantidade": "10"}
                        for servico in servicos
                    ],
                },
            ),
        ]

        for descricao, dados in casos:
            with self.subTest(descricao):
                resposta = self.como(self.usuario_criacao).post(
                    url("orcamentos-listar-criar"),
                    dados,
                    format="json"
                )

                self.assertResposta(resposta, 400)
                self.assertFalse(Orcamento.objects.exists())
                self.assertFalse(HistoricoOrcamento.objects.exists())


class HistoricoRascunhoTests(HistoricoTestCase):
    def test_edicao_sem_mudar_o_status_nao_grava(self):
        orcamento_id = self.criar_rascunho()

        for dados in (
            {"observacoes": "Cliente pediu visita pela manhã"},
            {"motivo_rascunho": "ANALISE"},
        ):
            self.assertResposta(self.editar(orcamento_id, dados), 200)

        self.assertEqual(self.historico(orcamento_id), [
            ("CRIACAO", "", "RASCUNHO", self.usuario_criacao),
        ])

    def test_edicao_que_completa_grava_um_avanco(self):
        casos = [
            (
                "só FIXO",
                [{"servico": self.servico_fixo.id, "quantidade": "2"}],
                "A_ENVIAR",
            ),
            (
                "com AVALIACAO",
                [
                    {"servico": self.servico_fixo.id, "quantidade": "2"},
                    {"servico": self.servico_avaliacao.id},
                ],
                "DEFINICAO_TECNICA",
            ),
        ]

        for descricao, itens, status in casos:
            with self.subTest(descricao):
                orcamento_id = self.criar_rascunho()

                resposta = self.editar(orcamento_id, {
                    "endereco_cliente": self.endereco.id,
                    "itens": itens,
                })

                self.assertResposta(resposta, 200)
                self.assertEqual(self.historico(orcamento_id), [
                    ("CRIACAO", "", "RASCUNHO", self.usuario_criacao),
                    ("AVANCO", "RASCUNHO", status, self.usuario_edicao),
                ])

    def test_edicao_recusada_nao_grava(self):
        orcamento_id = self.criar_rascunho()
        self.desativar_cliente()

        resposta = self.editar(orcamento_id, {
            "endereco_cliente": self.endereco.id,
            "itens": [
                {"servico": self.servico_fixo.id, "quantidade": "1"},
            ],
        })

        self.assertResposta(resposta, 400)
        self.assertEqual(self.historico(orcamento_id), [
            ("CRIACAO", "", "RASCUNHO", self.usuario_criacao),
        ])


class HistoricoFluxoTests(HistoricoTestCase):
    def test_com_avaliacao_ate_reprovado_grava_um_registro_por_acao(self):
        orcamento_id = self.criar_em_definicao_tecnica()

        esperado = [
            ("CRIACAO", "", "DEFINICAO_TECNICA", self.usuario_criacao),
        ]
        self.assertEqual(self.historico(orcamento_id), esperado)

        self.concluir_definicao(orcamento_id)
        self.assertAcrescentou(
            orcamento_id, esperado,
            "AVANCO", "DEFINICAO_TECNICA", "AVALIACAO_TECNICA",
            self.usuario_definicao
        )

        self.assertResposta(self.reatribuir(orcamento_id), 200)
        self.assertAcrescentou(
            orcamento_id, esperado,
            "REATRIBUICAO_AVALIADOR", "AVALIACAO_TECNICA",
            "AVALIACAO_TECNICA", self.usuario_reatribuicao
        )

        # Depois da reatribuição, quem conclui é a nova avaliadora.
        self.concluir_avaliacao(orcamento_id)
        self.assertAcrescentou(
            orcamento_id, esperado,
            "AVANCO", "AVALIACAO_TECNICA", "PRECIFICACAO",
            self.usuario_avaliador_gestor
        )

        self.concluir_precificacao(orcamento_id)
        self.assertAcrescentou(
            orcamento_id, esperado,
            "AVANCO", "PRECIFICACAO", "A_ENVIAR",
            self.usuario_precificacao
        )

        self.registrar_envio(orcamento_id, "EMAIL")
        self.assertAcrescentou(
            orcamento_id, esperado,
            "ENVIO", "A_ENVIAR", "AGUARDANDO_APROVACAO",
            self.usuario_envio
        )

        self.reprovar(orcamento_id, "OUTRO", "Cliente adiou a obra")
        self.assertAcrescentou(
            orcamento_id, esperado,
            "DECISAO", "AGUARDANDO_APROVACAO", "REPROVADO",
            self.usuario_decisao
        )

        envio, decisao = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id,
            acao__in=["ENVIO", "DECISAO"]
        )
        self.assertEqual(envio.dados, {
            "forma_envio": "EMAIL",
            "email_envio": "joao@exemplo.com",
        })
        self.assertEqual(decisao.dados, {
            "motivo_reprovacao": "OUTRO",
            "descricao_motivo_reprovacao": "Cliente adiou a obra",
        })

    def test_so_fixo_ate_aprovado(self):
        orcamento_id = self.criar_a_enviar()
        self.registrar_envio(orcamento_id, "MANUAL")
        self.aprovar(orcamento_id)

        self.assertEqual(self.historico(orcamento_id), [
            ("CRIACAO", "", "A_ENVIAR", self.usuario_criacao),
            ("ENVIO", "A_ENVIAR", "AGUARDANDO_APROVACAO", self.usuario_envio),
            (
                "DECISAO",
                "AGUARDANDO_APROVACAO",
                "APROVADO",
                self.usuario_decisao,
            ),
        ])

        _, envio, decisao = HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        )
        self.assertEqual(envio.dados, {
            "forma_envio": "MANUAL",
            "email_envio": "",
        })
        self.assertEqual(decisao.dados, {})
        self.assertEqual(decisao.motivo, "")


class HistoricoReatribuicaoTests(HistoricoTestCase):
    def test_grava_na_tabela_propria_e_no_historico(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.reatribuir(orcamento_id, motivo="  Carlos de férias  ")

        self.assertResposta(resposta, 200)
        reatribuicao = ReatribuicaoAvaliadorOrcamento.objects.get(
            orcamento_id=orcamento_id
        )
        historico = self.historico(orcamento_id)
        self.assertEqual(len(historico), 3)
        self.assertEqual(historico[-1], (
            "REATRIBUICAO_AVALIADOR",
            "AVALIACAO_TECNICA",
            "AVALIACAO_TECNICA",
            self.usuario_reatribuicao,
        ))

        registro = self.ultimo_registro(orcamento_id)
        self.assertEqual(registro.motivo, "Carlos de férias")
        self.assertEqual(registro.motivo, reatribuicao.motivo)
        self.assertEqual(registro.dados, {
            "avaliador_anterior": self.colaborador_tecnico.id,
            "avaliador_novo": self.colaborador_gestor.id,
            "data_anterior": reatribuicao.data_anterior.isoformat(),
            "data_nova": reatribuicao.data_nova.isoformat(),
        })


class HistoricoRecusasTests(HistoricoTestCase):
    """Uma ação recusada não grava nada no histórico."""

    def test_definicao_tecnica_sem_permissao(self):
        orcamento_id = self.criar_em_definicao_tecnica()

        self.recusar(
            orcamento_id,
            "orcamentos-concluir-definicao-tecnica",
            self.usuario_sem_permissao,
            self.dados_definicao(orcamento_id),
            403
        )

    def test_avaliacao_por_quem_nao_e_o_avaliador(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()

        self.recusar(
            orcamento_id,
            "orcamentos-concluir-avaliacao-tecnica",
            self.usuario_avaliador_gestor,
            self.dados_avaliacao(orcamento_id),
            403
        )

    def test_reatribuicao_sem_motivo(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()
        antes = self.historico(orcamento_id)

        resposta = self.reatribuir(orcamento_id, motivo="")

        self.assertResposta(resposta, 400)
        self.assertEqual(self.historico(orcamento_id), antes)
        self.assertFalse(ReatribuicaoAvaliadorOrcamento.objects.exists())

    def test_precificacao_sem_permissao(self):
        orcamento_id = self.criar_em_precificacao()

        self.recusar(
            orcamento_id,
            "orcamentos-concluir-precificacao",
            self.usuario_sem_permissao,
            self.dados_precificacao(orcamento_id),
            403
        )

    def test_envio_e_decisao_de_orcamento_vencido(self):
        a_enviar = self.criar_a_enviar()
        aguardando = self.criar_aguardando_aprovacao()
        validade = self.recarregar(a_enviar).data_validade

        with relogio_em(instante_local(validade + timedelta(days=1))):
            self.recusar(
                a_enviar,
                "orcamentos-registrar-envio",
                self.usuario_envio,
                {"forma_envio": "MANUAL"},
                400
            )
            self.recusar(
                aguardando,
                "orcamentos-aprovar",
                self.usuario_decisao,
                {},
                400
            )
            self.recusar(
                aguardando,
                "orcamentos-reprovar",
                self.usuario_decisao,
                {"motivo_reprovacao": "PRECO"},
                400
            )

    def test_falha_no_email_do_envio(self):
        # O e-mail sai antes de gravar o envio; a falha devolve 500.
        orcamento_id = self.criar_a_enviar()
        antes = self.historico(orcamento_id)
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
                url("orcamentos-registrar-envio", orcamento_id),
                {"forma_envio": "EMAIL"},
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertEqual(self.historico(orcamento_id), antes)

    def test_decisao_sem_motivo_ou_com_status_errado(self):
        aguardando = self.criar_aguardando_aprovacao()
        a_enviar = self.criar_a_enviar()

        self.recusar(
            aguardando,
            "orcamentos-reprovar",
            self.usuario_decisao,
            {},
            400
        )
        self.recusar(
            a_enviar,
            "orcamentos-aprovar",
            self.usuario_decisao,
            {},
            400
        )


class RegistrarTransicaoTests(HistoricoTestCase):
    def test_mapa_tem_as_transicoes_do_fluxo_atual(self):
        transicoes = {
            (
                origem.value if origem is not None else None,
                destino.value,
                acao.value,
            )
            for origem, destino, acao in TRANSICOES_PERMITIDAS
        }

        self.assertEqual(transicoes, {
            (None, "RASCUNHO", "CRIACAO"),
            (None, "DEFINICAO_TECNICA", "CRIACAO"),
            (None, "A_ENVIAR", "CRIACAO"),
            ("RASCUNHO", "DEFINICAO_TECNICA", "AVANCO"),
            ("RASCUNHO", "A_ENVIAR", "AVANCO"),
            ("DEFINICAO_TECNICA", "AVALIACAO_TECNICA", "AVANCO"),
            (
                "AVALIACAO_TECNICA",
                "AVALIACAO_TECNICA",
                "REATRIBUICAO_AVALIADOR",
            ),
            ("AVALIACAO_TECNICA", "PRECIFICACAO", "AVANCO"),
            ("PRECIFICACAO", "A_ENVIAR", "AVANCO"),
            ("A_ENVIAR", "AGUARDANDO_APROVACAO", "ENVIO"),
            ("AGUARDANDO_APROVACAO", "APROVADO", "DECISAO"),
            ("AGUARDANDO_APROVACAO", "REPROVADO", "DECISAO"),
            ("A_ENVIAR", "A_ENVIAR", "REATIVACAO"),
            ("AGUARDANDO_APROVACAO", "A_ENVIAR", "REATIVACAO"),
            ("AGUARDANDO_APROVACAO", "AGUARDANDO_APROVACAO", "REATIVACAO"),
            ("REPROVADO", "APROVADO", "APROVACAO_APOS_REPROVACAO"),
            ("REPROVADO", "A_ENVIAR", "REATIVACAO"),
        })

    def test_permissoes_do_mapa_existem(self):
        for permissao in set(TRANSICOES_PERMITIDAS.values()):
            app_label, codename = permissao.split(".")

            with self.subTest(permissao):
                self.assertTrue(
                    Permission.objects.filter(
                        content_type__app_label=app_label,
                        codename=codename,
                    ).exists()
                )

    def test_transicao_valida_grava_status_campos_e_historico(self):
        orcamento_id = self.criar_a_enviar()
        orcamento = self.recarregar(orcamento_id)
        orcamento.forma_envio = "MANUAL"

        registro = registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
            AcaoHistoricoOrcamentoEnum.ENVIO,
            self.usuario_envio,
            campos_alterados=["forma_envio"],
            motivo="Entregue em mãos",
            dados={"data": hoje()}
        )

        orcamento = self.recarregar(orcamento_id)
        self.assertEqual(orcamento.status, "AGUARDANDO_APROVACAO")
        self.assertEqual(orcamento.forma_envio, "MANUAL")

        registro.refresh_from_db()
        self.assertEqual(registro.orcamento_id, orcamento_id)
        self.assertEqual(registro.status_anterior, "A_ENVIAR")
        self.assertEqual(registro.status_novo, "AGUARDANDO_APROVACAO")
        self.assertEqual(registro.acao, "ENVIO")
        self.assertEqual(registro.usuario, self.usuario_envio)
        self.assertEqual(registro.motivo, "Entregue em mãos")
        self.assertEqual(registro.dados, {"data": hoje().isoformat()})

    def test_transicao_fora_do_mapa_e_barrada(self):
        casos = [
            (
                "fora do fluxo",
                self.criar_rascunho,
                StatusOrcamentoEnum.APROVADO,
                AcaoHistoricoOrcamentoEnum.DECISAO,
                "RASCUNHO -> APROVADO (DECISAO)",
            ),
            (
                "ação que não é a da transição",
                self.criar_a_enviar,
                StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
                AcaoHistoricoOrcamentoEnum.DECISAO,
                "A_ENVIAR -> AGUARDANDO_APROVACAO (DECISAO)",
            ),
            (
                "reativação para um status que ela não produz",
                self.criar_a_enviar,
                StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
                AcaoHistoricoOrcamentoEnum.REATIVACAO,
                "A_ENVIAR -> AGUARDANDO_APROVACAO (REATIVACAO)",
            ),
            (
                "decisão normal sobre reprovado",
                self.criar_reprovado,
                StatusOrcamentoEnum.APROVADO,
                AcaoHistoricoOrcamentoEnum.DECISAO,
                "REPROVADO -> APROVADO (DECISAO)",
            ),
        ]

        for descricao, criar, status_novo, acao, mensagem in casos:
            with self.subTest(descricao):
                orcamento_id = criar()
                orcamento = self.recarregar(orcamento_id)
                status_atual = orcamento.status
                antes = self.historico(orcamento_id)

                with self.assertRaisesMessage(
                    TransicaoNaoPermitida,
                    mensagem
                ):
                    registrar_transicao(
                        orcamento,
                        status_novo,
                        acao,
                        self.superusuario
                    )

                self.assertEqual(orcamento.status, status_atual)
                self.assertEqual(
                    self.recarregar(orcamento_id).status,
                    status_atual
                )
                self.assertEqual(self.historico(orcamento_id), antes)


class HistoricoAdminTests(HistoricoTestCase):
    """No admin, o histórico é somente leitura, até para o superusuário."""

    def setUp(self):
        self.navegador = Client()
        self.navegador.force_login(self.superusuario)
        self.orcamento_id = self.criar_rascunho()
        self.registro = self.ultimo_registro(self.orcamento_id)

    def url_admin(self, nome, *args):
        return reverse(
            f"admin:orcamentos_historicoorcamento_{nome}",
            args=args
        )

    def test_so_permite_visualizar(self):
        self.assertEqual(
            self.navegador.get(self.url_admin("changelist")).status_code,
            200
        )
        self.assertEqual(
            self.navegador.get(
                self.url_admin("change", self.registro.id)
            ).status_code,
            200
        )

        recusas = [
            ("adicionar", self.navegador.get(self.url_admin("add"))),
            (
                "editar",
                self.navegador.post(
                    self.url_admin("change", self.registro.id),
                    {"motivo": "Alterado"}
                ),
            ),
            (
                "excluir",
                self.navegador.post(
                    self.url_admin("delete", self.registro.id),
                    {"post": "yes"}
                ),
            ),
        ]

        for descricao, resposta in recusas:
            with self.subTest(descricao):
                self.assertEqual(resposta.status_code, 403)

        self.registro.refresh_from_db()
        self.assertEqual(self.registro.motivo, "")

    def test_orcamento_com_historico_nao_e_excluido(self):
        # A exclusão apagaria o histórico em cascata.
        resposta = self.navegador.post(
            reverse(
                "admin:orcamentos_orcamento_delete",
                args=[self.orcamento_id]
            ),
            {"post": "yes"}
        )

        self.assertEqual(resposta.status_code, 403)
        self.assertTrue(
            Orcamento.objects.filter(pk=self.orcamento_id).exists()
        )

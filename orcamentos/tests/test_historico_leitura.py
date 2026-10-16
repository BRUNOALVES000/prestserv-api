from datetime import time, timedelta
from decimal import Decimal

from django.utils import timezone

from ..models import HistoricoOrcamento
from .base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    criar_colaborador,
    criar_usuario,
    hoje,
    instante_local,
    relogio_em,
    url,
)
from .test_reativacao import ReativacaoTestCase


CAMPOS_HISTORICO = {
    "id",
    "acao",
    "status_anterior",
    "status_novo",
    "usuario",
    "usuario_nome",
    "registrado_em",
    "motivo",
    "dados",
}


class LeituraHistoricoTests(ReativacaoTestCase):
    def listar_historico(self, orcamento_id, usuario=None):
        return self.como(usuario or self.usuario_consulta).get(
            url("orcamentos-historico", orcamento_id)
        )

    def historico(self, orcamento_id):
        resposta = self.listar_historico(orcamento_id)

        self.assertResposta(resposta, 200)

        return resposta.json()

    def test_campos_e_formato(self):
        instante = instante_local(hoje(), time(9, 30))

        with relogio_em(instante):
            orcamento_id = self.criar_rascunho()

        registro, = self.historico(orcamento_id)

        self.assertEqual(set(registro), CAMPOS_HISTORICO)
        self.assertEqual(registro, {
            "id": HistoricoOrcamento.objects.get(
                orcamento_id=orcamento_id
            ).id,
            "acao": "CRIACAO",
            "status_anterior": "",
            "status_novo": "RASCUNHO",
            "usuario": self.usuario_criacao.id,
            "usuario_nome": "Criação",
            "registrado_em": timezone.localtime(instante).isoformat(),
            "motivo": "",
            "dados": {},
        })
        self.assertTrue(registro["registrado_em"].endswith("-03:00"))

    def test_ordem_cronologica(self):
        dia = hoje()

        with relogio_em(instante_local(dia, time(9, 0))):
            orcamento_id = self.criar_a_enviar()

        with relogio_em(instante_local(dia, time(10, 0))):
            self.registrar_envio(orcamento_id)

        with relogio_em(instante_local(dia, time(11, 0))):
            self.reprovar(orcamento_id)

        self.assertEqual(
            [registro["acao"] for registro in self.historico(orcamento_id)],
            ["CRIACAO", "ENVIO", "DECISAO"]
        )

        # A ordem segue a data e hora do registro, não o id.
        HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id,
            acao="ENVIO"
        ).update(
            registrado_em=instante_local(dia, time(8, 0))
        )

        self.assertEqual(
            [registro["acao"] for registro in self.historico(orcamento_id)],
            ["ENVIO", "CRIACAO", "DECISAO"]
        )

    def test_mesmo_instante_desempata_pelo_id(self):
        with relogio_em(instante_local(hoje(), time(9, 0))):
            orcamento_id = self.criar_a_enviar()
            self.registrar_envio(orcamento_id)
            self.aprovar(orcamento_id)

        historico = self.historico(orcamento_id)

        self.assertEqual(
            [registro["acao"] for registro in historico],
            ["CRIACAO", "ENVIO", "DECISAO"]
        )
        self.assertEqual(
            len({registro["registrado_em"] for registro in historico}),
            1
        )
        self.assertEqual(
            [registro["id"] for registro in historico],
            sorted(registro["id"] for registro in historico)
        )

    def test_dados_e_motivo_por_acao(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()
        resposta = self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": self.colaborador_gestor.id,
                "motivo": "Carlos de férias",
                "nova_data_avaliacao": (
                    hoje() + timedelta(days=5)
                ).isoformat(),
            },
            format="json"
        )
        self.assertResposta(resposta, 200)
        self.concluir_avaliacao(orcamento_id)
        self.concluir_precificacao(orcamento_id)
        self.registrar_envio(orcamento_id, "EMAIL")
        self.reprovar(orcamento_id, "OUTRO", "Cliente adiou a obra")

        por_acao = {
            registro["acao"]: registro
            for registro in self.historico(orcamento_id)
        }

        reatribuicao = por_acao["REATRIBUICAO_AVALIADOR"]
        self.assertEqual(reatribuicao["motivo"], "Carlos de férias")
        self.assertEqual(reatribuicao["dados"], {
            "avaliador_anterior": self.colaborador_tecnico.id,
            "avaliador_novo": self.colaborador_gestor.id,
            "data_anterior": (hoje() + timedelta(days=2)).isoformat(),
            "data_nova": (hoje() + timedelta(days=5)).isoformat(),
        })
        self.assertEqual(por_acao["ENVIO"]["dados"], {
            "forma_envio": "EMAIL",
            "email_envio": "joao@exemplo.com",
        })
        self.assertEqual(por_acao["DECISAO"]["dados"], {
            "motivo_reprovacao": "OUTRO",
            "descricao_motivo_reprovacao": "Cliente adiou a obra",
        })

    def test_dados_da_reativacao(self):
        orcamento_id = self.criar_a_enviar()
        self.mudar_catalogo(self.servico_fixo, preco=Decimal("95.00"))
        antes = self.recarregar(orcamento_id)
        instante = instante_local(
            antes.data_validade + timedelta(days=1),
            time(9, 30)
        )

        with relogio_em(instante):
            self.assertResposta(self.reativar(orcamento_id), 200)

        reativacao = self.historico(orcamento_id)[-1]

        self.assertEqual(
            (
                reativacao["acao"],
                reativacao["status_anterior"],
                reativacao["status_novo"],
                reativacao["usuario_nome"],
                reativacao["motivo"],
            ),
            (
                "REATIVACAO",
                "A_ENVIAR",
                "A_ENVIAR",
                "Reativação",
                "Cliente pediu para retomar a proposta",
            )
        )
        self.assertEqual(reativacao["dados"], {
            "concluido_em_anterior": (
                timezone.localtime(antes.concluido_em).isoformat()
            ),
            "concluido_em_novo": timezone.localtime(instante).isoformat(),
            "data_validade_anterior": antes.data_validade.isoformat(),
            "data_validade_nova": (
                antes.data_validade + timedelta(days=11)
            ).isoformat(),
            "valor_total_anterior": "240.00",
            "valor_total_novo": "285.00",
            "itens_atualizados": [
                {
                    "id": self.item_id(orcamento_id, self.servico_fixo),
                    "servico": self.servico_fixo.id,
                    "nome_servico": "Instalação de tomada",
                    "preco_unitario_anterior": "80.00",
                    "preco_unitario_novo": "95.00",
                },
            ],
            "itens_mantidos": [],
        })
        self.assertTrue(
            reativacao["dados"]["concluido_em_novo"].endswith("-03:00")
        )

    def test_nome_do_usuario(self):
        com_colaborador = criar_usuario(
            "bia@prestserv.test", "Bia", ["add_orcamento"]
        )
        criar_colaborador(
            "Bia Atendente", "ATENDENTE", usuario=com_colaborador
        )

        casos = [
            ("nome do colaborador", com_colaborador, "Bia Atendente"),
            ("first_name", self.usuario_criacao, "Criação"),
            ("username", self.superusuario, "admin@prestserv.test"),
        ]

        for descricao, usuario, nome in casos:
            with self.subTest(descricao):
                resposta = self.como(usuario).post(
                    url("orcamentos-listar-criar"),
                    {
                        "cliente": self.cliente.id,
                        "motivo_rascunho": "PESQUISA",
                    },
                    format="json"
                )
                self.assertResposta(resposta, 201)

                registro, = self.historico(resposta.json()["id"])

                self.assertEqual(registro["usuario"], usuario.id)
                self.assertEqual(registro["usuario_nome"], nome)

    def test_so_registros_do_orcamento_pedido(self):
        rascunho = self.criar_rascunho()
        enviado = self.criar_aguardando_aprovacao()

        self.assertEqual(
            [registro["status_novo"] for registro in self.historico(rascunho)],
            ["RASCUNHO"]
        )
        self.assertEqual(
            [registro["status_novo"] for registro in self.historico(enviado)],
            ["A_ENVIAR", "AGUARDANDO_APROVACAO"]
        )

    def test_sem_historico_devolve_lista_vazia(self):
        # Como os orçamentos gravados antes de o histórico existir.
        orcamento_id = self.criar_rascunho()
        HistoricoOrcamento.objects.filter(
            orcamento_id=orcamento_id
        ).delete()

        self.assertEqual(self.historico(orcamento_id), [])

    def test_sem_view_orcamento_e_recusado_com_403(self):
        orcamento_id = self.criar_a_enviar()

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_criacao,
            self.usuario_decisao,
            self.usuario_reativacao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.listar_historico(orcamento_id, usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
                )

    def test_orcamento_inexistente(self):
        self.assertResposta(self.listar_historico(999999), 404, {
            "detail": "No Orcamento matches the given query."
        })

        # A permissão é checada antes da busca do orçamento.
        self.assertResposta(
            self.listar_historico(999999, self.usuario_sem_permissao),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_MODEL}
        )

    def test_exige_autenticacao(self):
        orcamento_id = self.criar_rascunho()

        resposta = self.como(None).get(
            url("orcamentos-historico", orcamento_id)
        )

        self.assertResposta(resposta, 401, {
            "detail": (
                "As credenciais de autenticação "
                "não foram fornecidas."
            )
        })

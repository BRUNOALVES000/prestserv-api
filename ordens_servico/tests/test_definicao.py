from datetime import time, timedelta
from unittest import mock

from django.utils import timezone

from colaboradores.models import Colaborador
from orcamentos.tests.base import hoje, instante_local, relogio_em, url

from ..models import HistoricoOrdemServico, OrdemServico
from .base import (
    MENSAGEM_SEM_PERMISSAO_DEFINICAO,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_tecnico,
)


MENSAGEM_STATUS = "A ordem de serviço não está em definição."

MENSAGEM_DATA_ANTERIOR = (
    "A data prevista não pode ser anterior à data atual."
)


class DefinirOrdemServicoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.nova_ordem_servico()

    def test_define_e_avanca_para_aguardando_execucao(self):
        data = hoje() + timedelta(days=3)
        instante = instante_local(hoje(), time(10, 0))

        with relogio_em(instante):
            resposta = self.definir(
                self.ordem_servico.id,
                self.dados_definicao_ordem_servico(
                    data=data,
                    prioridade="URGENTE",
                    observacoes_definicao="  Levar escada.  "
                )
            )

        self.assertResposta(resposta, 200, {
            "id": self.ordem_servico.id,
            "status": "AGUARDANDO_EXECUCAO",
            "detail": "Ordem de serviço definida com sucesso.",
        })

        detalhe = self.detalhar_ordem_servico(self.ordem_servico.id)
        esperado = {
            "status": "AGUARDANDO_EXECUCAO",
            "tecnico_responsavel": self.tecnico.id,
            "tecnico_responsavel_nome": "Rafael Técnico",
            "data_prevista": data.isoformat(),
            "prioridade": "URGENTE",
            "observacoes_definicao": "Levar escada.",
            "definido_em": timezone.localtime(instante).isoformat(),
        }

        self.assertEqual(
            {campo: detalhe[campo] for campo in esperado},
            esperado
        )
        self.assertTrue(detalhe["definido_em"].endswith("-03:00"))

    def test_prioridade_e_observacoes_sao_opcionais(self):
        resposta = self.definir(
            self.ordem_servico.id,
            self.dados_definicao_ordem_servico()
        )

        self.assertResposta(resposta, 200)
        ordem_servico = OrdemServico.objects.get(pk=self.ordem_servico.pk)
        self.assertEqual(
            (ordem_servico.prioridade, ordem_servico.observacoes_definicao),
            ("NORMAL", "")
        )

    def test_data_de_hoje_e_aceita(self):
        resposta = self.definir(
            self.ordem_servico.id,
            self.dados_definicao_ordem_servico(data=hoje())
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            OrdemServico.objects.get(pk=self.ordem_servico.pk).data_prevista,
            hoje()
        )

    def test_data_anterior_a_hoje_e_recusada(self):
        antes = self.estado(self.ordem_servico.id)

        resposta = self.definir(
            self.ordem_servico.id,
            self.dados_definicao_ordem_servico(data=hoje() - timedelta(days=1))
        )

        self.assertResposta(resposta, 400, {
            "data_prevista": [MENSAGEM_DATA_ANTERIOR]
        })
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_registra_a_definicao_no_historico(self):
        data = hoje() + timedelta(days=2)

        self.assertResposta(
            self.definir(
                self.ordem_servico.id,
                self.dados_definicao_ordem_servico(data=data)
            ),
            200
        )

        registro = HistoricoOrdemServico.objects.get(
            ordem_servico=self.ordem_servico
        )
        self.assertEqual(
            (
                registro.acao,
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
                registro.motivo_pausa,
                registro.descricao,
                registro.dados,
            ),
            (
                "DEFINICAO",
                "DEFINICAO",
                "AGUARDANDO_EXECUCAO",
                self.usuario_definicao_ordem_servico,
                "",
                "",
                {
                    "tecnico": self.tecnico.id,
                    "tecnico_nome": "Rafael Técnico",
                    "data_prevista": data.isoformat(),
                    "prioridade": "NORMAL",
                },
            )
        )

    def test_nome_do_tecnico_no_historico_e_o_do_momento_da_acao(self):
        self.assertResposta(
            self.definir(self.ordem_servico.id, self.dados_definicao_ordem_servico()),
            200
        )

        Colaborador.objects.filter(pk=self.tecnico.pk).update(
            nome="Rafael Renomeado"
        )

        registro, = self.historico_ordem_servico(self.ordem_servico.id)
        self.assertEqual(registro["dados"]["tecnico_nome"], "Rafael Técnico")
        # O detalhe mostra o cadastro atual.
        self.assertEqual(
            self.detalhar_ordem_servico(
                self.ordem_servico.id
            )["tecnico_responsavel_nome"],
            "Rafael Renomeado"
        )

    def test_cliente_inativado_depois_da_aprovacao_nao_impede_as_acoes(self):
        # A OS não confere o cliente: ela lê o snapshot do orçamento.
        ordem_servico = self.criar_ordem_servico_pela_aprovacao()
        self.desativar_cliente()

        self.assertResposta(
            self.definir(ordem_servico.id, self.dados_definicao_ordem_servico()),
            200
        )
        self.assertResposta(
            self.redefinir(ordem_servico.id, {
                "descricao": "Cliente pediu urgência.",
                "prioridade": "URGENTE",
            }),
            200
        )
        self.assertResposta(self.cancelar(ordem_servico.id), 200)

    def test_falha_no_historico_desfaz_a_definicao(self):
        # O registro no histórico é a última escrita; uma falha nele desfaz
        # o status e os campos da definição.
        antes = self.estado(self.ordem_servico.id)
        api = self.como(self.usuario_definicao_ordem_servico)
        api.raise_request_exception = False

        with (
            mock.patch.object(
                HistoricoOrdemServico.objects,
                "create",
                side_effect=RuntimeError("falha simulada")
            ),
            self.assertLogs("django.request", "ERROR"),
        ):
            resposta = api.post(
                url("ordens-servico-definir", self.ordem_servico.id),
                self.dados_definicao_ordem_servico(),
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_status_errado_vem_antes_da_permissao(self):
        for status in (
            "AGUARDANDO_EXECUCAO",
            "EM_EXECUCAO",
            "PAUSADA",
            "CONCLUIDA",
            "CANCELADA",
        ):
            ordem_servico = self.nova_ordem_servico(status=status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.usuario_definicao_ordem_servico,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.definir(
                        ordem_servico.id,
                        self.dados_definicao_ordem_servico(),
                        usuario=usuario
                    )

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_STATUS]
                    })
                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_permissao_vem_antes_das_regras(self):
        antes = self.estado(self.ordem_servico.id)
        atendente = criar_tecnico("Atendente", cargo="ATENDENTE")

        casos = [
            (
                "técnico inelegível",
                self.dados_definicao_ordem_servico(tecnico=atendente),
            ),
            (
                "técnico inexistente",
                {**self.dados_definicao_ordem_servico(), "tecnico_responsavel": 999999},
            ),
            (
                "data anterior a hoje",
                self.dados_definicao_ordem_servico(data=hoje() - timedelta(days=1)),
            ),
        ]

        for descricao, dados in casos:
            with self.subTest(descricao):
                resposta = self.definir(
                    self.ordem_servico.id,
                    dados,
                    usuario=self.usuario_sem_permissao
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_DEFINICAO
                })

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        ordem_servico = self.nova_ordem_servico(status="CONCLUIDA")
        dados = self.dados_definicao_ordem_servico()

        casos = [
            (
                "sem técnico",
                {"data_prevista": dados["data_prevista"]},
                {"tecnico_responsavel": ["Este campo é obrigatório."]},
            ),
            (
                "técnico que não é número",
                {**dados, "tecnico_responsavel": "abc"},
                {"tecnico_responsavel": ["Um número inteiro válido é exigido."]},
            ),
            (
                "sem data",
                {"tecnico_responsavel": self.tecnico.id},
                {"data_prevista": ["Este campo é obrigatório."]},
            ),
            (
                "prioridade inválida",
                {**dados, "prioridade": "ALTA"},
                {"prioridade": ['"ALTA" não é um escolha válida.']},
            ),
        ]

        for descricao, corpo, erro in casos:
            with self.subTest(descricao):
                resposta = self.definir(
                    ordem_servico.id,
                    corpo,
                    usuario=self.usuario_sem_permissao
                )

                self.assertResposta(resposta, 400, erro)

    def test_sem_permissao_e_recusado_com_403(self):
        antes = self.estado(self.ordem_servico.id)

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta_ordem_servico,
            self.usuario_cancelamento_ordem_servico,
            self.usuario_decisao,
        ):
            with self.subTest(usuario.username):
                resposta = self.definir(
                    self.ordem_servico.id,
                    self.dados_definicao_ordem_servico(),
                    usuario=usuario
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_DEFINICAO
                })

        # O técnico não vê a OS em definição, que ainda não tem técnico.
        self.assertResposta(
            self.definir(
                self.ordem_servico.id,
                self.dados_definicao_ordem_servico(),
                usuario=self.tecnico.usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

        self.assertNaoMudou(self.ordem_servico.id, antes)

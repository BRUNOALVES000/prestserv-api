from datetime import time, timedelta
from unittest import mock

from django.utils import timezone

from colaboradores.models import Colaborador
from orcamentos.models import Orcamento
from orcamentos.tests.base import hoje, instante_local, relogio_em, url

from ..models import ConclusaoOrdemServico, HistoricoOrdemServico, OrdemServico
from .base import (
    DESCRICAO_SOLUCAO,
    MENSAGEM_SEM_PERMISSAO_EXECUCAO,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_tecnico,
    permissoes_ordem_servico,
)
from .test_secao_conclusao import MENSAGEM_STATUS as MENSAGEM_STATUS_EDICAO


MENSAGEM_STATUS = (
    "Somente ordens de serviço com status Em execução podem ser concluídas."
)

MENSAGEM_PAUSADA = (
    "A ordem de serviço está pausada. Retome a execução antes de concluir."
)

MENSAGEM_NAO_RESPONSAVEL = (
    "Somente o técnico responsável pode concluir esta ordem de serviço."
)

MENSAGEM_SEM_DESCRICAO = (
    "Preencha a descrição da solução antes de concluir a ordem de serviço."
)


class ConcluirOrdemServicoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.ordem_servico_em("EM_EXECUCAO")

    def com_conclusao_salva(self, status="EM_EXECUCAO"):
        ordem_servico = self.ordem_servico_em(status)
        self.assertResposta(self.salvar_conclusao(ordem_servico.id), 200)

        return ordem_servico

    def test_conclui_e_registra_no_historico(self):
        dia = hoje() + timedelta(days=1)
        salvamento = instante_local(dia, time(9, 0))
        instante = instante_local(dia, time(10, 30))

        with relogio_em(salvamento):
            self.assertResposta(
                self.salvar_conclusao(self.ordem_servico.id, {
                    "descricao_solucao": "Troca do disjuntor.",
                    "observacoes": "Cliente acompanhou o serviço.",
                }),
                200
            )

        with relogio_em(instante):
            resposta = self.concluir(self.ordem_servico.id)

        self.assertResposta(resposta, 200, {
            "id": self.ordem_servico.id,
            "status": "CONCLUIDA",
            "detail": "Ordem de serviço concluída com sucesso.",
        })

        ordem_servico = OrdemServico.objects.get(pk=self.ordem_servico.pk)
        self.assertEqual(
            (ordem_servico.status, ordem_servico.concluido_em),
            ("CONCLUIDA", instante)
        )

        registro = HistoricoOrdemServico.objects.get(
            ordem_servico=ordem_servico,
            acao="CONCLUSAO"
        )
        self.assertEqual(
            (
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
                registro.registrado_em,
                registro.motivo_pausa,
                registro.descricao,
                registro.dados,
            ),
            (
                "EM_EXECUCAO",
                "CONCLUIDA",
                self.tecnico.usuario,
                instante,
                "",
                "",
                {},
            )
        )

        # A conclusão não mexe na Conclusão: o texto, a data e o autor são
        # os do último salvamento.
        self.assertEqual(
            self.conclusao_ordem_servico(ordem_servico.id),
            {
                "descricao_solucao": "Troca do disjuntor.",
                "observacoes": "Cliente acompanhou o serviço.",
                "atualizado_em": timezone.localtime(salvamento).isoformat(),
                "atualizado_por": self.tecnico.usuario.id,
                "atualizado_por_nome": "Rafael Técnico",
            }
        )

        detalhe = self.detalhar_ordem_servico(ordem_servico.id)
        self.assertEqual(
            (detalhe["status"], detalhe["concluido_em"]),
            ("CONCLUIDA", timezone.localtime(instante).isoformat())
        )
        self.assertTrue(detalhe["concluido_em"].endswith("-03:00"))

        ultimo = self.historico_ordem_servico(ordem_servico.id)[-1]
        self.assertEqual(
            (
                ultimo["acao"],
                ultimo["usuario"],
                ultimo["usuario_nome"],
                ultimo["dados"],
            ),
            ("CONCLUSAO", self.tecnico.usuario.id, "Rafael Técnico", {})
        )

    def test_corpo_da_requisicao_e_ignorado(self):
        # Conclui o texto já salvo: o que vier no corpo não muda a Conclusão
        # nem os dados da OS.
        self.assertResposta(self.salvar_conclusao(self.ordem_servico.id), 200)
        conclusao = self.conclusao_ordem_servico(self.ordem_servico.id)
        instante = instante_local(hoje() + timedelta(days=1), time(10, 0))

        with relogio_em(instante):
            resposta = self.como(self.tecnico.usuario).post(
                url("ordens-servico-concluir", self.ordem_servico.id),
                {
                    "descricao_solucao": "",
                    "observacoes": "Texto do corpo.",
                    "status": "CANCELADA",
                    "concluido_em": "2020-01-01T00:00:00Z",
                },
                format="json"
            )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.conclusao_ordem_servico(self.ordem_servico.id),
            conclusao
        )

        ordem_servico = OrdemServico.objects.get(pk=self.ordem_servico.pk)
        self.assertEqual(
            (ordem_servico.status, ordem_servico.concluido_em),
            ("CONCLUIDA", instante)
        )

    def test_sem_descricao_da_solucao_e_recusado(self):
        # Vale o texto salvo, sem os espaços das pontas. Pela API, o
        # salvamento já os apara; gravados direto no banco, a conclusão
        # também não os aceita como descrição.
        sem_salvamento = self.ordem_servico_em("EM_EXECUCAO")

        salva_com_espacos = self.ordem_servico_em("EM_EXECUCAO")
        self.assertResposta(
            self.salvar_conclusao(
                salva_com_espacos.id,
                {"descricao_solucao": "   "}
            ),
            200
        )

        so_observacoes = self.ordem_servico_em("EM_EXECUCAO")
        self.assertResposta(
            self.salvar_conclusao(
                so_observacoes.id,
                {"observacoes": "Cliente acompanhou o serviço."}
            ),
            200
        )

        espacos_no_banco = self.ordem_servico_em("EM_EXECUCAO")
        ConclusaoOrdemServico.objects.filter(
            ordem_servico=espacos_no_banco
        ).update(descricao_solucao=" \n\t ")

        for descricao, ordem_servico in (
            ("nunca salva", sem_salvamento),
            ("salva só com espaços", salva_com_espacos),
            ("só com as observações", so_observacoes),
            ("com espaços gravados no banco", espacos_no_banco),
        ):
            with self.subTest(descricao):
                antes = self.estado(ordem_servico.id)

                self.assertResposta(
                    self.concluir(ordem_servico.id),
                    400,
                    {"descricao_solucao": [MENSAGEM_SEM_DESCRICAO]}
                )
                self.assertNaoMudou(ordem_servico.id, antes)

    def test_pausada_precisa_ser_retomada_antes(self):
        # Mesmo com a Conclusão preenchida, que pode ser salva na pausa.
        ordem_servico = self.com_conclusao_salva("PAUSADA")
        antes = self.estado(ordem_servico.id)

        for usuario in (
            self.tecnico.usuario,
            self.usuario_sem_permissao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.concluir(ordem_servico.id, usuario=usuario),
                    400,
                    {"non_field_errors": [MENSAGEM_PAUSADA]}
                )
                self.assertNaoMudou(ordem_servico.id, antes)

        self.assertResposta(self.continuar(ordem_servico.id), 200)
        self.assertResposta(self.concluir(ordem_servico.id), 200)

    def test_status_errado_vem_antes_da_permissao(self):
        for status in (
            "DEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "CONCLUIDA",
            "CANCELADA",
        ):
            ordem_servico = self.ordem_servico_em(status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.tecnico.usuario,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.concluir(ordem_servico.id, usuario=usuario)

                    # Sem técnico, em definição ou cancelada antes da
                    # definição, a OS fica fora do que o técnico vê.
                    if (
                        usuario == self.tecnico.usuario
                        and ordem_servico.tecnico_responsavel_id is None
                    ):
                        self.assertResposta(
                            resposta,
                            404,
                            ORDEM_SERVICO_NAO_ENCONTRADA
                        )
                    else:
                        self.assertResposta(
                            resposta,
                            400,
                            {"non_field_errors": [MENSAGEM_STATUS]}
                        )

                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_sem_permissao_e_recusado_com_403(self):
        # Inclusive quem pode definir as ordens de serviço: a conclusão não
        # tem a exceção da pausa pelo gestor não responsável.
        self.assertResposta(self.salvar_conclusao(self.ordem_servico.id), 200)
        antes = self.estado(self.ordem_servico.id)

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta_ordem_servico,
            self.usuario_definicao_ordem_servico,
            self.usuario_cancelamento_ordem_servico,
            self.usuario_decisao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.concluir(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_com_a_permissao_sem_ser_o_tecnico_responsavel_e_recusado(self):
        self.assertResposta(self.salvar_conclusao(self.ordem_servico.id), 200)
        gestor = criar_tecnico("Gestor Não Responsável", cargo="GESTOR")
        gestor.usuario.user_permissions.add(
            *permissoes_ordem_servico("definir_ordem_servico")
        )
        antes = self.estado(self.ordem_servico.id)

        # Outro técnico nem vê a OS, que não está com ele, e recebe 404; o
        # 403 fica para quem a vê.
        self.assertResposta(
            self.concluir(
                self.ordem_servico.id,
                usuario=criar_tecnico("Outro Técnico").usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

        for usuario in (
            self.gestor_executor.usuario,
            gestor.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.concluir(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": MENSAGEM_NAO_RESPONSAVEL}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_tecnico_responsavel_sem_a_permissao_de_execucao_e_recusado(self):
        self.assertResposta(self.salvar_conclusao(self.ordem_servico.id), 200)
        self.usuario_do_tecnico(
            self.ordem_servico.id
        ).user_permissions.clear()
        antes = self.estado(self.ordem_servico.id)

        self.assertResposta(
            self.concluir(self.ordem_servico.id),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_depois_da_redefinicao_o_novo_tecnico_conclui_com_o_texto_salvo(
        self
    ):
        # O texto salvo pelo técnico anterior continua valendo: o autor do
        # salvamento fica na Conclusão, e quem concluiu, no registro.
        ordem_servico = self.com_conclusao_salva("PAUSADA")
        self.assertResposta(
            self.redefinir(ordem_servico.id, {
                "descricao": "Troca de técnico.",
                "tecnico_responsavel": self.gestor_executor.id,
            }),
            200
        )
        self.assertResposta(self.continuar(ordem_servico.id), 200)
        antes = self.estado(ordem_servico.id)

        # O técnico anterior deixa de ver a OS.
        self.assertResposta(
            self.concluir(ordem_servico.id, usuario=self.tecnico.usuario),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertNaoMudou(ordem_servico.id, antes)

        self.assertResposta(self.concluir(ordem_servico.id), 200)

        conclusao = ConclusaoOrdemServico.objects.get(
            ordem_servico=ordem_servico
        )
        self.assertEqual(
            (conclusao.descricao_solucao, conclusao.atualizado_por),
            (DESCRICAO_SOLUCAO, self.tecnico.usuario)
        )
        self.assertEqual(
            HistoricoOrdemServico.objects.get(
                ordem_servico=ordem_servico,
                acao="CONCLUSAO"
            ).usuario,
            self.gestor_executor.usuario
        )

    def test_permissao_e_tecnico_responsavel_vem_antes_das_regras(self):
        # Com o técnico inelegível e sem a descrição da solução, quem não pode
        # concluir recebe o 403.
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)
        antes = self.estado(self.ordem_servico.id)

        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_EXECUCAO),
            (self.gestor_executor.usuario, MENSAGEM_NAO_RESPONSAVEL),
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.concluir(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": mensagem}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_elegibilidade_vem_antes_da_descricao_da_solucao(self):
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)
        antes = self.estado(self.ordem_servico.id)

        self.assertResposta(
            self.concluir(self.ordem_servico.id),
            400,
            {"tecnico_responsavel": ["O técnico está inativo."]}
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_ordem_servico_sem_tecnico_e_recusada_sem_erro(self):
        # Pela API, a OS em execução sempre tem técnico. Sem ele, ninguém é o
        # técnico responsável: quem vê a OS e pode executar recebe 403, e não
        # 500. O técnico, que não a vê, recebe 404.
        ordem_servico = self.nova_ordem_servico(
            status="EM_EXECUCAO",
            data_prevista=hoje()
        )

        self.assertResposta(
            self.concluir(
                ordem_servico.id,
                usuario=self.gestor_executor.usuario
            ),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL}
        )
        self.assertResposta(
            self.concluir(ordem_servico.id, usuario=self.tecnico.usuario),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

    def test_ordem_servico_sem_conclusao_e_recusada_sem_erro(self):
        # Toda OS nasce com a Conclusão. Sem ela, um dado que a API não
        # produz, não há descrição salva: a resposta é 400, e não 500.
        ConclusaoOrdemServico.objects.filter(
            ordem_servico=self.ordem_servico
        ).delete()

        self.assertResposta(
            self.concluir(self.ordem_servico.id),
            400,
            {"descricao_solucao": [MENSAGEM_SEM_DESCRICAO]}
        )

    def test_falha_no_historico_desfaz_a_conclusao(self):
        # O registro no histórico é a última escrita; uma falha nele desfaz
        # o status e a data de conclusão.
        self.assertResposta(self.salvar_conclusao(self.ordem_servico.id), 200)
        antes = self.estado(self.ordem_servico.id)
        api = self.como(self.tecnico.usuario)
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
                url("ordens-servico-concluir", self.ordem_servico.id),
                format="json"
            )

        self.assertEqual(resposta.status_code, 500)
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_cliente_inativado_depois_da_aprovacao_nao_impede_a_conclusao(
        self
    ):
        # A OS não confere o cliente: ela lê o snapshot do orçamento, que
        # continua aprovado depois da conclusão.
        ordem_servico = self.criar_ordem_servico_pela_aprovacao()
        self.assertResposta(self.definir(ordem_servico.id), 200)
        self.assertResposta(self.iniciar(ordem_servico.id), 200)
        self.desativar_cliente()

        self.assertResposta(self.salvar_conclusao(ordem_servico.id), 200)
        self.assertResposta(self.concluir(ordem_servico.id), 200)

        self.assertEqual(
            Orcamento.objects.get(pk=ordem_servico.orcamento_id).status,
            "APROVADO"
        )


class DepoisDaConclusaoTests(OrdemServicoTestCase):
    """CONCLUIDA é final: nenhuma ação sai dela, e a Conclusão fica travada."""

    def setUp(self):
        self.ordem_servico = self.ordem_servico_em("CONCLUIDA")

    def test_conclusao_fica_travada(self):
        conclusao = self.conclusao_ordem_servico(self.ordem_servico.id)
        antes = self.estado(self.ordem_servico.id)

        for usuario in (
            self.tecnico.usuario,
            self.usuario_sem_permissao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.salvar_conclusao(
                        self.ordem_servico.id,
                        {"descricao_solucao": "Correção depois de concluir."},
                        usuario=usuario
                    ),
                    400,
                    {"non_field_errors": [MENSAGEM_STATUS_EDICAO]}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)
        self.assertEqual(
            self.conclusao_ordem_servico(self.ordem_servico.id),
            conclusao
        )
        self.assertEqual(conclusao["descricao_solucao"], DESCRICAO_SOLUCAO)

    def test_nenhuma_acao_sai_da_ordem_servico_concluida(self):
        antes = self.estado(self.ordem_servico.id)

        acoes = [
            (
                "iniciar",
                self.iniciar(self.ordem_servico.id),
                "Somente ordens de serviço com status Aguardando execução "
                "podem ser iniciadas.",
            ),
            (
                "pausar",
                self.pausar(self.ordem_servico.id),
                "Somente ordens de serviço com status Em execução podem ser "
                "pausadas.",
            ),
            (
                "continuar",
                self.continuar(self.ordem_servico.id),
                "Somente ordens de serviço com status Pausada podem ser "
                "retomadas.",
            ),
            (
                "redefinir",
                self.redefinir(self.ordem_servico.id, {
                    "descricao": "Troca de técnico.",
                    "tecnico_responsavel": self.gestor_executor.id,
                }),
                "Somente ordens de serviço com status Aguardando execução ou "
                "Pausada podem ser redefinidas.",
            ),
            (
                "cancelar",
                self.cancelar(self.ordem_servico.id),
                "Somente ordens de serviço em aberto podem ser canceladas.",
            ),
            (
                "concluir",
                self.concluir(self.ordem_servico.id),
                MENSAGEM_STATUS,
            ),
        ]

        for acao, resposta, mensagem in acoes:
            with self.subTest(acao):
                self.assertResposta(
                    resposta,
                    400,
                    {"non_field_errors": [mensagem]}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)


class ListaComOrdensServicoConcluidasTests(OrdemServicoTestCase):
    def test_concluida_fica_entre_as_encerradas_pela_data_de_conclusao(self):
        # As encerradas vêm da mais recente para a mais antiga, misturando
        # concluídas e canceladas, sem olhar a prioridade.
        dia = hoje() + timedelta(days=1)

        def relogio(hora):
            return relogio_em(instante_local(dia, hora))

        with relogio(time(7, 0)):
            em_execucao = self.ordem_servico_em("EM_EXECUCAO")
            urgente_concluida_cedo = self.ordem_servico_em(
                "EM_EXECUCAO",
                prioridade="URGENTE"
            )
            cancelada = self.ordem_servico_em("AGUARDANDO_EXECUCAO")
            concluida_tarde = self.ordem_servico_em("EM_EXECUCAO")

        with relogio(time(8, 0)):
            for ordem_servico in (urgente_concluida_cedo, concluida_tarde):
                self.assertResposta(
                    self.salvar_conclusao(ordem_servico.id),
                    200
                )

        with relogio(time(10, 0)):
            self.assertResposta(
                self.concluir(urgente_concluida_cedo.id),
                200
            )

        with relogio(time(11, 0)):
            self.assertResposta(self.cancelar(cancelada.id), 200)

        with relogio(time(12, 0)):
            self.assertResposta(self.concluir(concluida_tarde.id), 200)

        lista = self.listar_ordens_servico()

        self.assertEqual(
            [item["id"] for item in lista],
            [
                em_execucao.id,
                concluida_tarde.id,
                cancelada.id,
                urgente_concluida_cedo.id,
            ]
        )

        por_id = {
            item["id"]: item
            for item in lista
        }
        campos = ("status", "concluido_em", "cancelado_em")

        self.assertEqual(
            {
                ordem_servico.id: tuple(
                    por_id[ordem_servico.id][campo]
                    for campo in campos
                )
                for ordem_servico in (
                    em_execucao,
                    concluida_tarde,
                    cancelada,
                    urgente_concluida_cedo,
                )
            },
            {
                em_execucao.id: ("EM_EXECUCAO", None, None),
                concluida_tarde.id: (
                    "CONCLUIDA",
                    timezone.localtime(
                        instante_local(dia, time(12, 0))
                    ).isoformat(),
                    None,
                ),
                cancelada.id: (
                    "CANCELADA",
                    None,
                    timezone.localtime(
                        instante_local(dia, time(11, 0))
                    ).isoformat(),
                ),
                urgente_concluida_cedo.id: (
                    "CONCLUIDA",
                    timezone.localtime(
                        instante_local(dia, time(10, 0))
                    ).isoformat(),
                    None,
                ),
            }
        )
        self.assertTrue(
            por_id[concluida_tarde.id]["concluido_em"].endswith("-03:00")
        )

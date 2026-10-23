from datetime import time, timedelta

from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse

from orcamentos.models import HistoricoOrcamento
from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..admin import HistoricoOrdemServicoAdmin
from ..enums import AcaoHistoricoOrdemServicoEnum, StatusOrdemServicoEnum
from ..fluxo import (
    TRANSICOES_PERMITIDAS,
    TransicaoNaoPermitida,
    registrar_transicao,
)
from ..models import HistoricoOrdemServico, OrdemServico
from .base import OrdemServicoTestCase


class HistoricoOrdemServicoTestCase(OrdemServicoTestCase):
    """Atalho para gravar registros no histórico da OS."""

    def registrar(
        self,
        ordem_servico,
        acao="CRIACAO",
        status_anterior="",
        status_novo="DEFINICAO",
        **campos
    ):
        return HistoricoOrdemServico.objects.create(
            ordem_servico=ordem_servico,
            acao=acao,
            status_anterior=status_anterior,
            status_novo=status_novo,
            usuario=self.usuario_decisao,
            **campos
        )


class HistoricoOrdemServicoTests(HistoricoOrdemServicoTestCase):
    def test_ordem_cronologica_com_id_no_desempate(self):
        ordem_servico = self.nova_ordem_servico()
        dia = hoje()

        # O primeiro gravado é o mais recente, para a ordem por horário
        # não se confundir com a ordem por id.
        with relogio_em(instante_local(dia, time(11, 0))):
            inicio = self.registrar(
                ordem_servico,
                "INICIO",
                "AGUARDANDO_EXECUCAO",
                "EM_EXECUCAO"
            )

        with relogio_em(instante_local(dia, time(9, 0))):
            criacao = self.registrar(ordem_servico)
            definicao = self.registrar(
                ordem_servico,
                "DEFINICAO",
                "DEFINICAO",
                "AGUARDANDO_EXECUCAO"
            )

        self.assertEqual(
            list(
                HistoricoOrdemServico.objects.filter(
                    ordem_servico=ordem_servico
                )
            ),
            [criacao, definicao, inicio]
        )
        # No empate de horário, a ordem inversa também se inverte pelo id.
        self.assertEqual(
            HistoricoOrdemServico.objects.filter(
                registrado_em=criacao.registrado_em
            ).last(),
            definicao
        )

    def test_dados_guardam_datas_como_texto(self):
        data_anterior = hoje() + timedelta(days=1)
        data_nova = hoje() + timedelta(days=3)

        registro = self.registrar(
            self.nova_ordem_servico(),
            "REDEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "AGUARDANDO_EXECUCAO",
            descricao="Cliente pediu outra data",
            dados={
                "data_prevista_anterior": data_anterior,
                "data_prevista_nova": data_nova,
            }
        )
        registro.refresh_from_db()

        self.assertEqual(registro.dados, {
            "data_prevista_anterior": data_anterior.isoformat(),
            "data_prevista_nova": data_nova.isoformat(),
        })

    def test_nome_reverso_do_usuario_em_cada_historico(self):
        ordem_servico = self.nova_ordem_servico()
        registro_ordem_servico = self.registrar(ordem_servico)
        registro_orcamento = HistoricoOrcamento.objects.create(
            orcamento=ordem_servico.orcamento,
            status_anterior="AGUARDANDO_APROVACAO",
            status_novo="APROVADO",
            acao="DECISAO",
            usuario=self.usuario_decisao
        )

        self.assertEqual(
            list(self.usuario_decisao.historicos_ordens_servico.all()),
            [registro_ordem_servico]
        )
        self.assertEqual(
            list(self.usuario_decisao.historicos_orcamento.all()),
            [registro_orcamento]
        )


class RegistrarTransicaoTests(HistoricoOrdemServicoTestCase):
    def test_mapa_tem_as_transicoes_do_fluxo_da_ordem_servico(self):
        transicoes = {
            (
                origem.value if origem is not None else None,
                destino.value,
                acao.value,
            ): permissao
            for (origem, destino, acao), permissao
            in TRANSICOES_PERMITIDAS.items()
        }

        definir = "ordens_servico.definir_ordem_servico"
        executar = "ordens_servico.executar_ordem_servico"
        cancelar = "ordens_servico.cancelar_ordem_servico"

        self.assertEqual(transicoes, {
            (None, "DEFINICAO", "CRIACAO"): "orcamentos.decidir_orcamento",
            ("DEFINICAO", "AGUARDANDO_EXECUCAO", "DEFINICAO"): definir,
            (
                "AGUARDANDO_EXECUCAO",
                "AGUARDANDO_EXECUCAO",
                "REDEFINICAO",
            ): definir,
            ("PAUSADA", "PAUSADA", "REDEFINICAO"): definir,
            ("AGUARDANDO_EXECUCAO", "EM_EXECUCAO", "INICIO"): executar,
            ("EM_EXECUCAO", "PAUSADA", "PAUSA"): executar,
            ("PAUSADA", "EM_EXECUCAO", "RETOMADA"): executar,
            ("EM_EXECUCAO", "CONCLUIDA", "CONCLUSAO"): executar,
            ("DEFINICAO", "CANCELADA", "CANCELAMENTO"): cancelar,
            ("AGUARDANDO_EXECUCAO", "CANCELADA", "CANCELAMENTO"): cancelar,
            ("EM_EXECUCAO", "CANCELADA", "CANCELAMENTO"): cancelar,
            ("PAUSADA", "CANCELADA", "CANCELAMENTO"): cancelar,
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
        ordem_servico = self.nova_ordem_servico(status="EM_EXECUCAO")

        pausa = registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.PAUSADA,
            AcaoHistoricoOrdemServicoEnum.PAUSA,
            self.usuario_avaliador,
            motivo_pausa="FALTA_MATERIAL"
        )

        ordem_servico.prioridade = "URGENTE"

        redefinicao = registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.PAUSADA,
            AcaoHistoricoOrdemServicoEnum.REDEFINICAO,
            self.usuario_avaliador_gestor,
            campos_alterados=["prioridade"],
            descricao="Cliente pediu urgência",
            dados={"data_prevista_anterior": hoje()}
        )

        ordem_servico = OrdemServico.objects.get(pk=ordem_servico.pk)
        self.assertEqual(ordem_servico.status, "PAUSADA")
        self.assertEqual(ordem_servico.prioridade, "URGENTE")

        pausa.refresh_from_db()
        self.assertEqual(
            (
                pausa.ordem_servico_id,
                pausa.status_anterior,
                pausa.status_novo,
                pausa.acao,
                pausa.usuario,
                pausa.motivo_pausa,
                pausa.descricao,
                pausa.dados,
            ),
            (
                ordem_servico.id,
                "EM_EXECUCAO",
                "PAUSADA",
                "PAUSA",
                self.usuario_avaliador,
                "FALTA_MATERIAL",
                "",
                {},
            )
        )

        redefinicao.refresh_from_db()
        self.assertEqual(
            (
                redefinicao.status_anterior,
                redefinicao.status_novo,
                redefinicao.acao,
                redefinicao.usuario,
                redefinicao.motivo_pausa,
                redefinicao.descricao,
                redefinicao.dados,
            ),
            (
                "PAUSADA",
                "PAUSADA",
                "REDEFINICAO",
                self.usuario_avaliador_gestor,
                "",
                "Cliente pediu urgência",
                {"data_prevista_anterior": hoje().isoformat()},
            )
        )

    def test_transicao_fora_do_mapa_e_barrada(self):
        casos = [
            (
                "a partir de um estado final",
                "CONCLUIDA",
                StatusOrdemServicoEnum.EM_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.RETOMADA,
                "CONCLUIDA -> EM_EXECUCAO (RETOMADA)",
            ),
            (
                "início sem a definição",
                "DEFINICAO",
                StatusOrdemServicoEnum.EM_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.INICIO,
                "DEFINICAO -> EM_EXECUCAO (INICIO)",
            ),
            (
                "redefinição em execução",
                "EM_EXECUCAO",
                StatusOrdemServicoEnum.EM_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.REDEFINICAO,
                "EM_EXECUCAO -> EM_EXECUCAO (REDEFINICAO)",
            ),
            (
                "ação que não é a da transição",
                "AGUARDANDO_EXECUCAO",
                StatusOrdemServicoEnum.EM_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.RETOMADA,
                "AGUARDANDO_EXECUCAO -> EM_EXECUCAO (RETOMADA)",
            ),
            (
                "criação em outro status",
                "DEFINICAO",
                StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
                AcaoHistoricoOrdemServicoEnum.CRIACAO,
                "- -> AGUARDANDO_EXECUCAO (CRIACAO)",
            ),
            (
                "cancelamento depois da conclusão",
                "CONCLUIDA",
                StatusOrdemServicoEnum.CANCELADA,
                AcaoHistoricoOrdemServicoEnum.CANCELAMENTO,
                "CONCLUIDA -> CANCELADA (CANCELAMENTO)",
            ),
        ]

        for descricao, status_atual, status_novo, acao, mensagem in casos:
            with self.subTest(descricao):
                ordem_servico = self.nova_ordem_servico(status=status_atual)

                with self.assertRaisesMessage(
                    TransicaoNaoPermitida,
                    "Transição não permitida na ordem de serviço "
                    f"#{ordem_servico.pk}: {mensagem}."
                ):
                    registrar_transicao(
                        ordem_servico,
                        status_novo,
                        acao,
                        self.superusuario
                    )

                self.assertEqual(ordem_servico.status, status_atual)
                self.assertEqual(
                    OrdemServico.objects.get(pk=ordem_servico.pk).status,
                    status_atual
                )
                self.assertFalse(
                    HistoricoOrdemServico.objects.filter(
                        ordem_servico=ordem_servico
                    ).exists()
                )


class HistoricoAdminTests(HistoricoOrdemServicoTestCase):
    """No admin, o histórico é somente leitura, até para o superusuário."""

    def setUp(self):
        self.navegador = Client()
        self.navegador.force_login(self.superusuario)
        self.ordem_servico = self.nova_ordem_servico()
        self.registro = self.registrar(self.ordem_servico)

    def url_admin(self, nome, *args):
        return reverse(
            f"admin:ordens_servico_historicoordemservico_{nome}",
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
                    {"descricao": "Alterada"}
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
        self.assertEqual(self.registro.descricao, "")

    def test_lista_ordena_por_qualquer_coluna(self):
        # A coluna da OS leva a ordem de atendimento para o histórico.
        self.registrar(self.nova_ordem_servico(prioridade="URGENTE"))

        for indice in range(len(HistoricoOrdemServicoAdmin.list_display)):
            for ordem in (f"{indice}", f"-{indice}"):
                with self.subTest(ordem=ordem):
                    resposta = self.navegador.get(
                        self.url_admin("changelist"),
                        {"o": ordem}
                    )

                    self.assertEqual(resposta.status_code, 200)

    def test_ordem_servico_com_historico_nao_e_excluida(self):
        # A exclusão apagaria o histórico em cascata.
        resposta = self.navegador.post(
            reverse(
                "admin:ordens_servico_ordemservico_delete",
                args=[self.ordem_servico.id]
            ),
            {"post": "yes"}
        )

        self.assertEqual(resposta.status_code, 403)
        self.assertTrue(
            OrdemServico.objects.filter(pk=self.ordem_servico.id).exists()
        )

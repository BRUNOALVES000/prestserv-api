from datetime import date, time, timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext

from .base import (
    HOJE,
    MENSAGEM_SEM_PERMISSAO_RELATORIOS,
    RelatoriosTestCase,
    chaves_com_texto,
)


ROTA = "relatorios-ordens-servico"

MENSAGEM_TECNICO_NAO_ENCONTRADO = "Técnico não encontrado."


def linha_tecnico(
    tecnico,
    concluidas=0,
    em_aberto=0,
    atrasadas=0,
    canceladas=0,
    tempo=None
):
    return {
        "tecnico_responsavel": tecnico.id if tecnico else None,
        "tecnico_responsavel_nome": tecnico.nome if tecnico else None,
        "concluidas": concluidas,
        "em_aberto": em_aberto,
        "atrasadas": atrasadas,
        "canceladas": canceladas,
        "tempo_efetivo_medio_segundos": tempo,
    }


def totais(concluidas=0, em_aberto=0, atrasadas=0, canceladas=0, tempo=None):
    return {
        "concluidas": concluidas,
        "em_aberto": em_aberto,
        "atrasadas": atrasadas,
        "canceladas": canceladas,
        "tempo_efetivo_medio_segundos": tempo,
    }


class RelatorioOrdensServicoTestCase(RelatoriosTestCase):
    def concluida(self, dia, inicio, fim, tecnico=None):
        """
        OS criada e definida às 7h do dia, iniciada e concluída nas horas
        dadas, sem pausas.
        """
        with self.em(dia, time(7, 0)):
            ordem_servico = self.ordem_servico_em(
                "AGUARDANDO_EXECUCAO",
                tecnico=tecnico or self.tecnico
            )

        with self.em(dia, inicio):
            self.assertResposta(self.iniciar(ordem_servico.id), 200)

        with self.em(dia, fim):
            self.assertResposta(self.salvar_conclusao(ordem_servico.id), 200)
            self.assertResposta(self.concluir(ordem_servico.id), 200)

        return ordem_servico

    def cancelada(self, dia=HOJE, tecnico=None):
        ordem_servico = self.os_em(
            "AGUARDANDO_EXECUCAO",
            dia,
            tecnico=tecnico or self.tecnico
        )

        with self.em(dia):
            self.assertResposta(self.cancelar(ordem_servico.id), 200)

        return ordem_servico


class RelatorioOrdensServicoPermissaoTests(RelatorioOrdensServicoTestCase):
    def test_sem_login_recebe_401(self):
        self.assertResposta(self.obter(ROTA), 401)

    def test_atendente_e_tecnico_recebem_403(self):
        for colaborador in (self.atendente_do_grupo, self.tecnico_do_grupo):
            with self.subTest(colaborador.nome):
                self.assertResposta(
                    self.pedir_relatorio(
                        ROTA,
                        colaborador.usuario,
                        tecnico="abc"
                    ),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_RELATORIOS}
                )

    def test_superusuario_recebe_o_relatorio(self):
        self.assertEqual(
            self.relatorio(ROTA, self.superusuario)["totais"],
            totais()
        )


class RelatorioOrdensServicoFiltrosTests(RelatorioOrdensServicoTestCase):
    def test_tecnico_inexistente_ou_nao_numerico_e_recusado(self):
        for valor in ("999999", "abc", "1.5"):
            with self.subTest(valor):
                self.assertResposta(
                    self.pedir_relatorio(ROTA, tecnico=valor),
                    400,
                    {"tecnico": [MENSAGEM_TECNICO_NAO_ENCONTRADO]}
                )

    def test_status_fora_da_lista_e_recusado(self):
        self.assertResposta(
            self.pedir_relatorio(ROTA, status="VENCIDO"),
            400,
            {"status": ["\"VENCIDO\" não é um escolha válida."]}
        )

    def test_tecnico_filtra_pelo_tecnico_atual(self):
        ordem_servico = self.os_em("AGUARDANDO_EXECUCAO")
        self.os_em("EM_EXECUCAO")

        # A redefinição leva a OS para a Gabriela.
        with self.em(HOJE):
            self.assertResposta(
                self.redefinir(ordem_servico.id, {
                    "descricao": "Troca de técnico.",
                    "tecnico_responsavel": self.gestor_executor.id,
                }),
                200
            )

        dados = self.relatorio(
            ROTA,
            modo="ANALITICO",
            tecnico=str(self.gestor_executor.id)
        )

        self.assertEqual(
            dados["filtros"],
            {"tecnico": self.gestor_executor.id, "status": None}
        )
        self.assertEqual(
            [linha["id"] for linha in dados["ordens_servico"]],
            [ordem_servico.id]
        )

    def test_tecnico_inativo_tambem_e_aceito(self):
        self.tecnico.ativo = False
        self.tecnico.save()

        dados = self.relatorio(ROTA, tecnico=str(self.tecnico.id))

        self.assertEqual(dados["filtros"]["tecnico"], self.tecnico.id)

    def test_status_filtra(self):
        self.os_em("AGUARDANDO_EXECUCAO")
        pausada = self.os_em("PAUSADA")

        dados = self.relatorio(ROTA, modo="ANALITICO", status="PAUSADA")

        self.assertEqual(
            dados["filtros"],
            {"tecnico": None, "status": "PAUSADA"}
        )
        self.assertEqual(
            [linha["id"] for linha in dados["ordens_servico"]],
            [pausada.id]
        )

    def test_os_criada_as_23_59_do_ultimo_dia_entra_e_a_do_dia_seguinte_nao(
        self
    ):
        entra = self.os_em("DEFINICAO", date(2026, 11, 10), time(23, 59))
        self.os_em("DEFINICAO", date(2026, 11, 11), time(0, 0, 30))

        dados = self.relatorio(
            ROTA,
            modo="ANALITICO",
            data_inicio="2026-11-01",
            data_fim="2026-11-10"
        )

        self.assertEqual(
            [linha["id"] for linha in dados["ordens_servico"]],
            [entra.id]
        )


class RelatorioOrdensServicoSinteticoTests(RelatorioOrdensServicoTestCase):
    def preparar(self):
        rafael = self.tecnico
        gabriela = self.gestor_executor

        self.concluida(date(2026, 11, 5), time(8, 0), time(10, 0), gabriela)
        self.os_em("AGUARDANDO_EXECUCAO", tecnico=gabriela)

        self.concluida(date(2026, 11, 6), time(8, 0), time(9, 0), rafael)
        self.concluida(date(2026, 11, 7), time(8, 0), time(9, 30), rafael)
        self.os_em(
            "AGUARDANDO_EXECUCAO",
            date(2026, 11, 10),
            tecnico=rafael,
            data=date(2026, 11, 12)
        )
        self.cancelada(tecnico=rafael)

        self.os_em("DEFINICAO")

    def test_colunas_por_tecnico_na_ordem_do_nome_e_os_totais(self):
        self.preparar()

        dados = self.relatorio(ROTA)

        self.assertEqual(dados, {
            "modo": "SINTETICO",
            "periodo": {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"},
            "filtros": {"tecnico": None, "status": None},
            "tecnicos": [
                linha_tecnico(
                    self.gestor_executor,
                    concluidas=1,
                    em_aberto=1,
                    tempo=7200
                ),
                linha_tecnico(
                    self.tecnico,
                    concluidas=2,
                    em_aberto=1,
                    atrasadas=1,
                    canceladas=1,
                    tempo=4500
                ),
                # As OS ainda em definição, por último.
                linha_tecnico(None, em_aberto=1),
            ],
            # A média de todas as concluídas: (7200 + 3600 + 5400) / 3.
            "totais": totais(
                concluidas=3,
                em_aberto=3,
                atrasadas=1,
                canceladas=1,
                tempo=5400
            ),
        })

        # Concluídas, em aberto e canceladas somam todas as 7 OS do período.
        self.assertEqual(
            sum(
                linha["concluidas"] + linha["em_aberto"] + linha["canceladas"]
                for linha in dados["tecnicos"]
            ),
            7
        )
        self.assertEqual(
            len(self.relatorio(ROTA, modo="ANALITICO")["ordens_servico"]),
            7
        )

    def test_filtro_de_tecnico_tira_a_linha_sem_tecnico(self):
        self.preparar()

        dados = self.relatorio(ROTA, tecnico=str(self.gestor_executor.id))

        self.assertEqual(dados["tecnicos"], [
            linha_tecnico(
                self.gestor_executor,
                concluidas=1,
                em_aberto=1,
                tempo=7200
            ),
        ])
        self.assertEqual(
            dados["totais"],
            totais(concluidas=1, em_aberto=1, tempo=7200)
        )

    def test_tempo_medio_e_so_das_concluidas(self):
        self.concluida(date(2026, 11, 5), time(8, 0), time(10, 0))
        self.concluida(date(2026, 11, 6), time(8, 0), time(9, 30))

        # Em execução desde as 8h: não entra na média.
        ordem_servico = self.os_em("AGUARDANDO_EXECUCAO", date(2026, 11, 17))

        with self.em(date(2026, 11, 17), time(8, 0)):
            self.assertResposta(self.iniciar(ordem_servico.id), 200)

        # 2 h e 1 h 30 min.
        self.assertEqual(
            self.relatorio(ROTA)["tecnicos"],
            [
                linha_tecnico(
                    self.tecnico,
                    concluidas=2,
                    em_aberto=1,
                    tempo=6300
                ),
            ]
        )

    def test_tempo_medio_e_truncado(self):
        self.concluida(date(2026, 11, 5), time(8, 0), time(9, 15))
        self.concluida(date(2026, 11, 6), time(8, 0), time(9, 15, 1))

        # 4500 s e 4501 s: a média de 4500,5 s vira 4500.
        dados = self.relatorio(ROTA)

        self.assertEqual(
            dados["tecnicos"][0]["tempo_efetivo_medio_segundos"],
            4500
        )
        self.assertEqual(
            dados["totais"]["tempo_efetivo_medio_segundos"],
            4500
        )

    def test_sem_concluida_o_tempo_medio_e_nulo(self):
        self.os_em("EM_EXECUCAO")

        dados = self.relatorio(ROTA)

        self.assertIsNone(dados["tecnicos"][0]["tempo_efetivo_medio_segundos"])
        self.assertIsNone(dados["totais"]["tempo_efetivo_medio_segundos"])

    def test_periodo_vazio(self):
        self.os_em("EM_EXECUCAO", date(2026, 10, 20))

        dados = self.relatorio(ROTA)

        self.assertEqual(dados["tecnicos"], [])
        self.assertEqual(dados["totais"], totais())


class RelatorioOrdensServicoAtrasadaTests(RelatorioOrdensServicoTestCase):
    def test_data_prevista_de_ontem_atrasa_e_a_de_hoje_nao(self):
        ontem = HOJE - timedelta(days=1)

        atrasada = self.os_em("AGUARDANDO_EXECUCAO", ontem, data=ontem)
        no_prazo = self.os_em("AGUARDANDO_EXECUCAO", ontem, data=HOJE)

        for hora in (time(12, 0), time(23, 30)):
            with self.subTest(hora=hora):
                linhas = self.relatorio(ROTA, modo="ANALITICO", hora=hora)[
                    "ordens_servico"
                ]

                self.assertEqual(
                    {linha["id"]: linha["atrasada"] for linha in linhas},
                    {atrasada.id: True, no_prazo.id: False}
                )

    def test_em_execucao_e_pausada_com_a_data_passada_nao_estao_atrasadas(
        self
    ):
        # A data prevista é o dia agendado para começar: a OS já iniciada
        # não está atrasada, mesmo depois dele.
        dia = HOJE - timedelta(days=5)

        em_execucao = self.os_em("EM_EXECUCAO", dia, data=dia)
        pausada = self.os_em("PAUSADA", dia, data=dia)

        linhas = self.relatorio(ROTA, modo="ANALITICO")["ordens_servico"]

        self.assertEqual(
            {linha["id"]: linha["atrasada"] for linha in linhas},
            {em_execucao.id: False, pausada.id: False}
        )
        self.assertEqual(
            self.relatorio(ROTA)["tecnicos"],
            [linha_tecnico(self.tecnico, em_aberto=2)]
        )

    def test_concluida_com_a_data_passada_nao_esta_atrasada(self):
        dia = HOJE - timedelta(days=5)

        concluida = self.os_em("CONCLUIDA", dia, data=dia)

        dados = self.relatorio(ROTA, modo="ANALITICO")

        self.assertEqual(
            [
                (linha["id"], linha["atrasada"])
                for linha in dados["ordens_servico"]
            ],
            [(concluida.id, False)]
        )
        self.assertEqual(self.relatorio(ROTA)["totais"]["atrasadas"], 0)


class RelatorioOrdensServicoAnaliticoTests(RelatorioOrdensServicoTestCase):
    def test_campos_e_ordem_pela_criacao(self):
        concluida = self.os_do_cliente_em(
            "AGUARDANDO_EXECUCAO",
            date(2026, 11, 2),
            time(9, 0),
            data=date(2026, 11, 4)
        )

        with self.em(date(2026, 11, 4), time(15, 30)):
            self.assertResposta(self.iniciar(concluida.id), 200)

        with self.em(date(2026, 11, 4), time(16, 30)):
            self.assertResposta(self.salvar_conclusao(concluida.id), 200)
            self.assertResposta(self.concluir(concluida.id), 200)

        em_definicao = self.os_do_cliente_em(
            "DEFINICAO",
            date(2026, 11, 1),
            time(8, 0)
        )

        self.assertEqual(self.relatorio(ROTA, modo="ANALITICO"), {
            "modo": "ANALITICO",
            "periodo": {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"},
            "filtros": {"tecnico": None, "status": None},
            "ordens_servico": [
                {
                    "id": em_definicao.id,
                    "orcamento": em_definicao.orcamento_id,
                    "cliente_nome": "João da Silva",
                    "tecnico_responsavel": None,
                    "tecnico_responsavel_nome": None,
                    "status": "DEFINICAO",
                    "criado_em": "2026-11-01T08:00:00-03:00",
                    "data_prevista": None,
                    "concluido_em": None,
                    "tempo_efetivo_segundos": None,
                    "atrasada": False,
                },
                {
                    "id": concluida.id,
                    "orcamento": concluida.orcamento_id,
                    "cliente_nome": "João da Silva",
                    "tecnico_responsavel": self.tecnico.id,
                    "tecnico_responsavel_nome": "Rafael Técnico",
                    "status": "CONCLUIDA",
                    "criado_em": "2026-11-02T09:00:00-03:00",
                    "data_prevista": "2026-11-04",
                    "concluido_em": "2026-11-04T16:30:00-03:00",
                    "tempo_efetivo_segundos": 3600,
                    "atrasada": False,
                },
            ],
        })

    def test_em_execucao_conta_o_tempo_ate_a_requisicao(self):
        ordem_servico = self.os_em(
            "AGUARDANDO_EXECUCAO",
            HOJE,
            time(7, 0)
        )

        with self.em(HOJE, time(8, 0)):
            self.assertResposta(self.iniciar(ordem_servico.id), 200)

        dados = self.relatorio(ROTA, modo="ANALITICO", hora=time(10, 15, 30))

        self.assertEqual(
            dados["ordens_servico"][0]["tempo_efetivo_segundos"],
            2 * 3600 + 15 * 60 + 30
        )

    def test_os_nunca_iniciada_tem_o_tempo_nulo(self):
        aguardando = self.os_em("AGUARDANDO_EXECUCAO", HOJE, time(7, 0))
        cancelada_antes = self.os_em("AGUARDANDO_EXECUCAO", HOJE, time(7, 0))
        cancelada_depois = self.os_em("AGUARDANDO_EXECUCAO", HOJE, time(7, 0))

        with self.em(HOJE, time(8, 0)):
            self.assertResposta(self.cancelar(cancelada_antes.id), 200)
            self.assertResposta(self.iniciar(cancelada_depois.id), 200)

        with self.em(HOJE, time(8, 45)):
            self.assertResposta(self.cancelar(cancelada_depois.id), 200)

        linhas = self.relatorio(ROTA, modo="ANALITICO")["ordens_servico"]

        # A cancelada depois de iniciar guarda o tempo em execução.
        self.assertEqual(
            {
                linha["id"]: linha["tempo_efetivo_segundos"]
                for linha in linhas
            },
            {
                aguardando.id: None,
                cancelada_antes.id: None,
                cancelada_depois.id: 45 * 60,
            }
        )

    def test_os_nunca_iniciada_nao_entra_no_tempo_medio(self):
        # Só as concluídas entram na média, e toda concluída foi iniciada.
        self.os_em("AGUARDANDO_EXECUCAO")

        dados = self.relatorio(ROTA)

        self.assertIsNone(dados["tecnicos"][0]["tempo_efetivo_medio_segundos"])
        self.assertIsNone(dados["totais"]["tempo_efetivo_medio_segundos"])

    def test_relatorio_nao_tem_valores(self):
        self.os_do_cliente_em("CONCLUIDA")

        for modo in ("SINTETICO", "ANALITICO"):
            with self.subTest(modo):
                dados = self.relatorio(ROTA, modo=modo)

                self.assertEqual(chaves_com_texto(dados, "valor"), set())
                self.assertEqual(chaves_com_texto(dados, "preco"), set())

    def test_periodo_vazio_tem_a_lista_vazia(self):
        self.os_em("EM_EXECUCAO", date(2026, 12, 1))

        self.assertEqual(
            self.relatorio(ROTA, modo="ANALITICO")["ordens_servico"],
            []
        )


class RelatorioOrdensServicoConsultasTests(RelatorioOrdensServicoTestCase):
    def contar_consultas(self, modo):
        usuario = self.gestor_do_grupo.usuario

        # Uma leitura antes, para as permissões do usuário ficarem em
        # cache e não entrarem na conta.
        self.relatorio(ROTA, usuario, modo=modo)

        with CaptureQueriesContext(connection) as consultas:
            self.relatorio(ROTA, usuario, modo=modo)

        return len(consultas)

    def test_numero_de_consultas_nao_cresce_com_o_numero_de_os(self):
        for status in ("EM_EXECUCAO", "CONCLUIDA"):
            self.os_em(status)

        com_duas = {
            modo: self.contar_consultas(modo)
            for modo in ("SINTETICO", "ANALITICO")
        }

        for status in ("EM_EXECUCAO", "PAUSADA", "CONCLUIDA", "DEFINICAO"):
            self.os_em(status, tecnico=self.gestor_executor)

        com_seis = {
            modo: self.contar_consultas(modo)
            for modo in ("SINTETICO", "ANALITICO")
        }

        self.assertEqual(com_seis, com_duas)

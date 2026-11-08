from datetime import date, time, timedelta

from orcamentos.tests.base import criar_usuario, url

from .base import HOJE, RelatoriosTestCase, chaves_com_texto


ETAPAS = (
    "RASCUNHO",
    "DEFINICAO_TECNICA",
    "AVALIACAO_TECNICA",
    "PRECIFICACAO",
    "A_ENVIAR",
    "AGUARDANDO_APROVACAO",
)

MESES_ATE_NOVEMBRO = (
    "2026-06",
    "2026-07",
    "2026-08",
    "2026-09",
    "2026-10",
    "2026-11",
)


def etapas(**quantidades):
    return [
        {"status": status, "quantidade": quantidades.get(status, 0)}
        for status in ETAPAS
    ]


def serie(meses=MESES_ATE_NOVEMBRO, **decisoes):
    """
    A série de decisões por mês, com zeros. Cada mês com decisão vem como
    m_AAAA_MM=(aprovados, reprovados).
    """
    linhas = []

    for mes in meses:
        aprovados, reprovados = decisoes.get(
            f"m_{mes.replace('-', '_')}",
            (0, 0)
        )

        linhas.append({
            "mes": mes,
            "aprovados": aprovados,
            "reprovados": reprovados,
        })

    return linhas


def decisoes(aprovados=0, valor_aprovado="0.00", reprovados=0, taxa=None):
    return {
        "aprovados": aprovados,
        "valor_aprovado": valor_aprovado,
        "reprovados": reprovados,
        "taxa_aprovacao": taxa,
    }


class InicioPerfisTests(RelatoriosTestCase):
    def test_sem_login_recebe_401(self):
        resposta = self.obter("inicio-painel")

        self.assertResposta(resposta, 401, {
            "detail": "As credenciais de autenticação não foram fornecidas."
        })

    def test_gestor_atendente_e_superusuario_recebem_o_painel_geral(self):
        self.aprovado_em(HOJE)

        for usuario in (
            self.gestor_do_grupo.usuario,
            self.atendente_do_grupo.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario=usuario.username):
                dados = self.inicio(usuario)

                self.assertEqual(dados["painel"], "GERAL")
                self.assertEqual(dados["hoje"], "2026-11-18")
                self.assertEqual(
                    dados["mes"],
                    {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
                )
                self.assertEqual(
                    set(dados["orcamentos"]),
                    {"por_etapa", "vencidos", "decisoes_mes", "decisoes_por_mes"}
                )
                self.assertEqual(
                    dados["orcamentos"]["decisoes_mes"],
                    decisoes(1, "240.00", 0, "100.00")
                )

    def test_tecnico_recebe_o_painel_proprio_sem_valores(self):
        self.aprovado_em(HOJE)

        dados = self.inicio(self.tecnico_do_grupo.usuario)

        self.assertEqual(dados, {
            "painel": "TECNICO",
            "hoje": "2026-11-18",
            "orcamentos": {"avaliacoes_pendentes": 0},
        })
        self.assertEqual(chaves_com_texto(dados, "valor"), set())

    def test_rota_so_aceita_get(self):
        resposta = self.como(self.gestor_do_grupo.usuario).post(
            url("inicio-painel"),
            {},
            format="json"
        )

        self.assertResposta(resposta, 405, {
            "detail": "Método \"POST\" não é permitido."
        })


class InicioEtapasTests(RelatoriosTestCase):
    def test_por_etapa_conta_cada_status_e_deixa_de_fora_as_decisoes(self):
        with self.em(HOJE):
            self.criar_rascunho()
            self.criar_em_definicao_tecnica()
            self.criar_em_avaliacao_tecnica()
            self.criar_em_precificacao()
            self.criar_a_enviar()

        self.aguardando_em(HOJE)
        self.aguardando_em(HOJE)
        self.aprovado_em(HOJE)
        self.reprovado_em(HOJE)

        orcamentos = self.inicio()["orcamentos"]

        self.assertEqual(
            orcamentos["por_etapa"],
            etapas(
                RASCUNHO=1,
                DEFINICAO_TECNICA=1,
                AVALIACAO_TECNICA=1,
                PRECIFICACAO=1,
                A_ENVIAR=1,
                AGUARDANDO_APROVACAO=2,
            )
        )
        self.assertEqual(orcamentos["vencidos"], 0)

    def test_vencidos_ficam_a_parte_e_fora_das_etapas(self):
        # Concluídos em 01/11: a validade vai até 11/11.
        self.a_enviar_em(date(2026, 11, 1))
        self.aguardando_em(date(2026, 11, 1))
        self.a_enviar_em(HOJE)

        orcamentos = self.inicio()["orcamentos"]

        self.assertEqual(orcamentos["por_etapa"], etapas(A_ENVIAR=1))
        self.assertEqual(orcamentos["vencidos"], 2)

    def test_no_ultimo_dia_da_validade_o_orcamento_ainda_nao_esta_vencido(
        self
    ):
        orcamento_id = self.a_enviar_em(date(2026, 11, 8))
        validade = self.recarregar(orcamento_id).data_validade

        orcamentos = self.inicio(dia=validade, hora=time(23, 30))[
            "orcamentos"
        ]

        self.assertEqual(orcamentos["por_etapa"], etapas(A_ENVIAR=1))
        self.assertEqual(orcamentos["vencidos"], 0)

        orcamentos = self.inicio(
            dia=validade + timedelta(days=1),
            hora=time(0, 0, 30)
        )["orcamentos"]

        self.assertEqual(orcamentos["por_etapa"], etapas())
        self.assertEqual(orcamentos["vencidos"], 1)


class InicioDecisoesTests(RelatoriosTestCase):
    def test_decisoes_do_mes_somam_aprovados_reprovados_e_taxa(self):
        self.aprovado_em(date(2026, 11, 3))
        self.aprovado_em(date(2026, 11, 10), quantidade="2")
        self.reprovado_em(date(2026, 11, 12))

        # 240,00 + 160,00; 2 de 3 decididos.
        self.assertEqual(
            self.inicio()["orcamentos"]["decisoes_mes"],
            decisoes(2, "400.00", 1, "66.67")
        )

    def test_sem_decisoes_no_mes(self):
        self.aguardando_em(HOJE)

        self.assertEqual(
            self.inicio()["orcamentos"]["decisoes_mes"],
            decisoes()
        )

    def test_decisao_do_mes_anterior_fica_fora_do_mes(self):
        self.aprovado_em(date(2026, 10, 20))
        self.reprovado_em(date(2026, 11, 5))

        self.assertEqual(
            self.inicio()["orcamentos"]["decisoes_mes"],
            decisoes(0, "0.00", 1, "0.00")
        )

    def test_decisao_as_23_59_do_ultimo_dia_do_mes_anterior_conta_nele(self):
        # No UTC, 23:59 de 31/10 já é 01/11.
        self.aprovado_em(date(2026, 10, 31), time(23, 59))

        orcamentos = self.inicio()["orcamentos"]

        self.assertEqual(orcamentos["decisoes_mes"], decisoes())
        self.assertEqual(
            orcamentos["decisoes_por_mes"],
            serie(m_2026_10=(1, 0))
        )

    def test_decisao_as_00_00_30_do_dia_1_conta_no_mes_atual(self):
        self.reprovado_em(date(2026, 11, 1), time(0, 0, 30))

        orcamentos = self.inicio()["orcamentos"]

        self.assertEqual(
            orcamentos["decisoes_mes"],
            decisoes(0, "0.00", 1, "0.00")
        )
        self.assertEqual(
            orcamentos["decisoes_por_mes"],
            serie(m_2026_11=(0, 1))
        )

    def test_as_23_30_do_ultimo_dia_do_mes_o_mes_ainda_e_o_local(self):
        # No UTC, 23:30 de 30/11 já é 01/12.
        self.aprovado_em(date(2026, 11, 30), time(23, 0))

        dados = self.inicio(dia=date(2026, 11, 30), hora=time(23, 30))

        self.assertEqual(dados["hoje"], "2026-11-30")
        self.assertEqual(
            dados["mes"],
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
        )
        self.assertEqual(
            dados["orcamentos"]["decisoes_mes"],
            decisoes(1, "240.00", 0, "100.00")
        )
        self.assertEqual(
            dados["orcamentos"]["decisoes_por_mes"][-1],
            {"mes": "2026-11", "aprovados": 1, "reprovados": 0}
        )

    def test_reprovado_aprovado_depois_conta_como_aprovado_na_nova_data(self):
        orcamento_id = self.reprovado_em(date(2026, 10, 28))

        # Dentro da validade, que vai até 07/11.
        self.aprovar_reprovado_em(orcamento_id, date(2026, 11, 2))

        orcamentos = self.inicio()["orcamentos"]

        self.assertEqual(
            orcamentos["decisoes_mes"],
            decisoes(1, "240.00", 0, "100.00")
        )
        self.assertEqual(
            orcamentos["decisoes_por_mes"],
            serie(m_2026_11=(1, 0))
        )


class InicioSerieTests(RelatoriosTestCase):
    def test_serie_tem_os_seis_ultimos_meses_com_zeros(self):
        # Sete meses antes fica fora da série.
        self.aprovado_em(date(2026, 5, 31))
        self.aprovado_em(date(2026, 6, 1))
        self.reprovado_em(date(2026, 8, 15))
        self.aprovado_em(date(2026, 9, 10))
        self.aprovado_em(date(2026, 9, 20))
        self.reprovado_em(date(2026, 11, 2))

        self.assertEqual(
            self.inicio()["orcamentos"]["decisoes_por_mes"],
            serie(
                m_2026_06=(1, 0),
                m_2026_08=(0, 1),
                m_2026_09=(2, 0),
                m_2026_11=(0, 1),
            )
        )

    def test_serie_na_virada_do_ano(self):
        self.reprovado_em(date(2026, 8, 3))
        self.aprovado_em(date(2026, 12, 31), time(23, 59))
        self.aprovado_em(date(2027, 1, 2))

        self.assertEqual(
            self.inicio(dia=date(2027, 1, 15))["orcamentos"][
                "decisoes_por_mes"
            ],
            serie(
                (
                    "2026-08",
                    "2026-09",
                    "2026-10",
                    "2026-11",
                    "2026-12",
                    "2027-01",
                ),
                m_2026_08=(0, 1),
                m_2026_12=(1, 0),
                m_2027_01=(1, 0),
            )
        )


class InicioTecnicoTests(RelatoriosTestCase):
    def em_avaliacao_com(self, avaliador):
        with self.em(HOJE):
            orcamento_id = self.criar_em_definicao_tecnica()
            self.concluir_definicao(orcamento_id, avaliador=avaliador)

        return orcamento_id

    def test_avaliacoes_pendentes_contam_so_as_do_tecnico(self):
        self.em_avaliacao_com(self.tecnico_do_grupo)
        self.em_avaliacao_com(self.tecnico_do_grupo)
        self.em_avaliacao_com(self.colaborador_tecnico)
        self.a_enviar_em(HOJE)

        self.assertEqual(
            self.inicio(self.tecnico_do_grupo.usuario)["orcamentos"],
            {"avaliacoes_pendentes": 2}
        )

    def test_avaliacao_concluida_sai_da_conta(self):
        orcamento_id = self.em_avaliacao_com(self.tecnico_do_grupo)
        self.em_avaliacao_com(self.tecnico_do_grupo)

        with self.em(HOJE):
            self.concluir_avaliacao(orcamento_id)

        self.assertEqual(
            self.inicio(self.tecnico_do_grupo.usuario)["orcamentos"],
            {"avaliacoes_pendentes": 1}
        )


class InicioValoresEBlocosTests(RelatoriosTestCase):
    def test_sem_ver_valores_o_painel_geral_vem_sem_o_valor_aprovado(self):
        usuario = criar_usuario(
            "sem.valores@prestserv.test",
            permissoes=("view_orcamento", "ver_todos_orcamentos"),
            ver_todos=False
        )
        self.aprovado_em(HOJE)

        dados = self.inicio(usuario)

        self.assertEqual(dados["painel"], "GERAL")
        self.assertEqual(dados["orcamentos"]["decisoes_mes"], {
            "aprovados": 1,
            "reprovados": 0,
            "taxa_aprovacao": "100.00",
        })
        self.assertEqual(chaves_com_texto(dados, "valor"), set())

    def test_sem_ver_os_orcamentos_nao_recebe_o_bloco_de_orcamentos(self):
        usuario = criar_usuario(
            "sem.view@prestserv.test",
            permissoes=("ver_todos_orcamentos", "ver_valores_orcamento"),
            ver_todos=False
        )

        dados = self.inicio(usuario)

        self.assertEqual(dados["painel"], "GERAL")
        self.assertNotIn("orcamentos", dados)

    def test_usuario_sem_colaborador_e_sem_permissoes_recebe_o_painel_vazio(
        self
    ):
        usuario = criar_usuario(
            "sem.nada@prestserv.test",
            ver_todos=False
        )
        self.aprovado_em(HOJE)

        self.assertEqual(self.inicio(usuario), {
            "painel": "TECNICO",
            "hoje": "2026-11-18",
        })

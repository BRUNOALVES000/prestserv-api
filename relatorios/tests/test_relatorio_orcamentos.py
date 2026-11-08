from datetime import date, time

from orcamentos.tests.base import criar_usuario, url

from .base import (
    HOJE,
    MENSAGEM_DATA_INVALIDA,
    MENSAGEM_SEM_PERMISSAO_RELATORIOS,
    RelatoriosTestCase,
    chaves_com_texto,
    criar_usuario_relatorios,
)


ROTA = "relatorios-orcamentos"

SITUACOES = (
    "A_ENVIAR",
    "AGUARDANDO_APROVACAO",
    "VENCIDO",
    "APROVADO",
    "REPROVADO",
)

MOTIVOS = (
    "PRECO",
    "PRAZO",
    "CONCORRENTE",
    "DESISTENCIA",
    "OUTRO",
)


def por_status(**quantidades):
    return [
        {"status": status, "quantidade": quantidades.get(status, 0)}
        for status in SITUACOES
    ]


def motivos(**quantidades):
    return [
        {"motivo": motivo, "quantidade": quantidades.get(motivo, 0)}
        for motivo in MOTIVOS
    ]


def sintetico(
    periodo=("2026-11-01", "2026-11-30"),
    status=None,
    quantidade=0,
    situacoes=None,
    valor_aprovado="0.00",
    taxa=None,
    reprovacoes=None
):
    return {
        "modo": "SINTETICO",
        "periodo": {"data_inicio": periodo[0], "data_fim": periodo[1]},
        "filtros": {"status": status},
        "quantidade": quantidade,
        "por_status": situacoes or por_status(),
        "valor_aprovado": valor_aprovado,
        "taxa_aprovacao": taxa,
        "motivos_reprovacao": reprovacoes or motivos(),
    }


class RelatorioOrcamentosTestCase(RelatoriosTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.usuario_reativacao_relatorio = criar_usuario(
            "reativacao.relatorio@prestserv.test",
            "Reativação",
            ["reativar_orcamento"]
        )

    def reativar_em(self, orcamento_id, dia, hora=time(12, 0)):
        with self.em(dia, hora):
            resposta = self.como(self.usuario_reativacao_relatorio).post(
                url("orcamentos-reativar", orcamento_id),
                {"motivo": "Cliente pediu para retomar a proposta"},
                format="json"
            )

        self.assertResposta(resposta, 200)


class RelatorioOrcamentosPermissaoTests(RelatorioOrcamentosTestCase):
    def test_sem_login_recebe_401(self):
        self.assertResposta(self.obter(ROTA), 401)

    def test_atendente_e_tecnico_recebem_403(self):
        for colaborador in (self.atendente_do_grupo, self.tecnico_do_grupo):
            with self.subTest(colaborador.nome):
                self.assertResposta(
                    self.pedir_relatorio(ROTA, colaborador.usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_RELATORIOS}
                )

    def test_permissao_vem_antes_dos_filtros(self):
        self.assertResposta(
            self.pedir_relatorio(
                ROTA,
                self.atendente_do_grupo.usuario,
                data_inicio="01/11/2026"
            ),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_RELATORIOS}
        )

    def test_gestor_e_superusuario_recebem_o_relatorio(self):
        for usuario in (self.gestor_do_grupo.usuario, self.superusuario):
            with self.subTest(usuario.username):
                self.assertEqual(
                    self.relatorio(ROTA, usuario),
                    sintetico(situacoes=por_status())
                )

    def test_rota_so_aceita_get_e_a_permissao_vem_antes_do_metodo(self):
        casos = (
            (self.gestor_do_grupo.usuario, 405),
            (self.atendente_do_grupo.usuario, 403),
        )

        for usuario, esperado in casos:
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.como(usuario).post(url(ROTA), {}, format="json"),
                    esperado
                )

    def test_data_invalida_para_quem_tem_a_permissao_recebe_400(self):
        self.assertResposta(
            self.pedir_relatorio(
                ROTA,
                data_inicio="2026-02-30",
                data_fim="2026-03-01"
            ),
            400,
            {"data_inicio": [MENSAGEM_DATA_INVALIDA]}
        )


class RelatorioOrcamentosBordaTests(RelatorioOrcamentosTestCase):
    PERIODO = {"data_inicio": "2026-11-01", "data_fim": "2026-11-10"}

    def quantidade_no_periodo(self):
        return self.relatorio(ROTA, **self.PERIODO)["quantidade"]

    def test_concluido_as_23_59_do_ultimo_dia_entra(self):
        # No UTC, já é 11/11.
        self.a_enviar_em(date(2026, 11, 10), time(23, 59))

        self.assertEqual(self.quantidade_no_periodo(), 1)

    def test_concluido_as_00_00_30_do_dia_seguinte_fica_fora(self):
        self.a_enviar_em(date(2026, 11, 11), time(0, 0, 30))

        self.assertEqual(self.quantidade_no_periodo(), 0)

    def test_concluido_as_00_00_30_do_primeiro_dia_entra(self):
        self.a_enviar_em(date(2026, 11, 1), time(0, 0, 30))

        self.assertEqual(self.quantidade_no_periodo(), 1)

    def test_concluido_as_23_59_da_vespera_do_inicio_fica_fora(self):
        # No UTC, já é 01/11.
        self.a_enviar_em(date(2026, 10, 31), time(23, 59))

        self.assertEqual(self.quantidade_no_periodo(), 0)


class RelatorioOrcamentosSituacoesTests(RelatorioOrcamentosTestCase):
    def test_cinco_situacoes_com_os_vencidos_a_parte(self):
        # Concluídos em 02/11: a validade vai até 12/11.
        self.a_enviar_em(date(2026, 11, 2))
        self.aguardando_em(date(2026, 11, 2))
        self.aguardando_em(date(2026, 11, 2))
        self.a_enviar_em(date(2026, 11, 15))
        self.aguardando_em(date(2026, 11, 15))
        self.aprovado_em(date(2026, 11, 3))
        self.reprovado_em(date(2026, 11, 4))

        # O rascunho e as etapas técnicas não têm data da proposta.
        with self.em(date(2026, 11, 5)):
            self.criar_rascunho()
            self.criar_em_definicao_tecnica()
            self.criar_em_avaliacao_tecnica()
            self.criar_em_precificacao()

        dados = self.relatorio(ROTA)

        self.assertEqual(
            dados["por_status"],
            por_status(
                A_ENVIAR=1,
                AGUARDANDO_APROVACAO=1,
                VENCIDO=3,
                APROVADO=1,
                REPROVADO=1,
            )
        )
        self.assertEqual(dados["quantidade"], 7)
        self.assertEqual(
            sum(linha["quantidade"] for linha in dados["por_status"]),
            dados["quantidade"]
        )

    def test_valor_aprovado_taxa_e_motivos(self):
        self.aprovado_em(date(2026, 11, 2))
        self.aprovado_em(date(2026, 11, 3), quantidade="2")
        self.aprovado_em(date(2026, 11, 4))
        self.reprovado_em(date(2026, 11, 5), motivo="PRECO")
        self.reprovado_em(
            date(2026, 11, 6),
            motivo="CONCORRENTE",
            descricao=""
        )
        # Na validade até 20/11.
        self.aguardando_em(date(2026, 11, 10))

        # 240,00 + 160,00 + 240,00; 3 de 5 decididos.
        self.assertEqual(self.relatorio(ROTA), sintetico(
            quantidade=6,
            situacoes=por_status(
                AGUARDANDO_APROVACAO=1,
                APROVADO=3,
                REPROVADO=2,
            ),
            valor_aprovado="640.00",
            taxa="60.00",
            reprovacoes=motivos(PRECO=1, CONCORRENTE=1),
        ))

    def test_periodo_sem_propostas(self):
        self.aprovado_em(date(2026, 10, 20))

        self.assertEqual(self.relatorio(ROTA), sintetico())

    def test_propostas_sem_decisao_tem_a_taxa_nula(self):
        self.a_enviar_em(date(2026, 11, 10))

        dados = self.relatorio(ROTA)

        self.assertEqual(dados["valor_aprovado"], "0.00")
        self.assertIsNone(dados["taxa_aprovacao"])

    def test_proposta_conta_pela_conclusao_e_nao_pela_decisao(self):
        # Concluída em outubro e aprovada em novembro: fica em outubro.
        orcamento_id = self.aguardando_em(date(2026, 10, 30))

        with self.em(date(2026, 11, 2)):
            self.aprovar(orcamento_id)

        self.assertEqual(self.relatorio(ROTA)["quantidade"], 0)
        self.assertEqual(
            self.relatorio(
                ROTA,
                data_inicio="2026-10-01",
                data_fim="2026-10-31"
            )["por_status"],
            por_status(APROVADO=1)
        )

    def test_vencido_reativado_sai_do_periodo_antigo_e_entra_no_novo(self):
        orcamento_id = self.a_enviar_em(date(2026, 10, 5))

        outubro = {"data_inicio": "2026-10-01", "data_fim": "2026-10-31"}

        self.assertEqual(
            self.relatorio(ROTA, **outubro)["por_status"],
            por_status(VENCIDO=1)
        )

        self.reativar_em(orcamento_id, date(2026, 11, 3))

        # Consultado em 05/11, dentro da nova validade.
        dia = date(2026, 11, 5)

        self.assertEqual(
            self.relatorio(ROTA, dia=dia, **outubro)["quantidade"],
            0
        )
        self.assertEqual(
            self.relatorio(ROTA, dia=dia)["por_status"],
            por_status(A_ENVIAR=1)
        )


class RelatorioOrcamentosFiltroStatusTests(RelatorioOrcamentosTestCase):
    def preparar(self):
        self.a_enviar_em(date(2026, 11, 2))
        self.aguardando_em(date(2026, 11, 2))
        self.a_enviar_em(date(2026, 11, 15))
        self.aprovado_em(date(2026, 11, 3))
        self.aprovado_em(date(2026, 11, 4), quantidade="2")
        self.reprovado_em(date(2026, 11, 5), motivo="PRAZO")

    def test_filtro_vencido(self):
        self.preparar()

        self.assertEqual(
            self.relatorio(ROTA, status="VENCIDO"),
            sintetico(
                status="VENCIDO",
                quantidade=2,
                situacoes=por_status(VENCIDO=2),
            )
        )

    def test_filtro_a_enviar_deixa_de_fora_os_vencidos(self):
        self.preparar()

        self.assertEqual(
            self.relatorio(ROTA, status="A_ENVIAR"),
            sintetico(
                status="A_ENVIAR",
                quantidade=1,
                situacoes=por_status(A_ENVIAR=1),
            )
        )

    def test_filtro_aprovado_tem_a_taxa_de_100(self):
        self.preparar()

        self.assertEqual(
            self.relatorio(ROTA, status="APROVADO"),
            sintetico(
                status="APROVADO",
                quantidade=2,
                situacoes=por_status(APROVADO=2),
                valor_aprovado="400.00",
                taxa="100.00",
            )
        )

    def test_filtro_reprovado_conta_os_motivos(self):
        self.preparar()

        dados = self.relatorio(ROTA, status="REPROVADO")

        self.assertEqual(dados["taxa_aprovacao"], "0.00")
        self.assertEqual(dados["motivos_reprovacao"], motivos(PRAZO=1))


class RelatorioOrcamentosValoresTests(RelatorioOrcamentosTestCase):
    def test_sem_ver_valores_o_valor_aprovado_nao_vem(self):
        usuario = criar_usuario_relatorios(
            "relatorios.sem.valores@prestserv.test",
            permissoes=("ver_todos_orcamentos",)
        )
        self.aprovado_em(date(2026, 11, 3))

        dados = self.relatorio(ROTA, usuario)

        self.assertEqual(chaves_com_texto(dados, "valor"), set())
        self.assertEqual(dados["por_status"], por_status(APROVADO=1))
        self.assertEqual(dados["taxa_aprovacao"], "100.00")

    def test_numeros_seguem_o_filtro_de_visibilidade(self):
        # Sem a permissão de ver todos, o usuário só veria os orçamentos
        # em avaliação técnica dele, que não têm data da proposta.
        usuario = criar_usuario_relatorios(
            "relatorios.sem.ver.todos@prestserv.test",
            permissoes=("ver_valores_orcamento",)
        )
        self.aprovado_em(date(2026, 11, 3))

        self.assertEqual(self.relatorio(ROTA, usuario), sintetico())


class RelatorioOrcamentosHojeTests(RelatorioOrcamentosTestCase):
    def test_vencido_e_a_situacao_de_hoje_mesmo_num_periodo_passado(self):
        self.a_enviar_em(date(2026, 10, 5))

        outubro = {"data_inicio": "2026-10-01", "data_fim": "2026-10-31"}

        # No dia 10/10, a proposta ainda estava na validade.
        self.assertEqual(
            self.relatorio(ROTA, dia=date(2026, 10, 10), **outubro)[
                "por_status"
            ],
            por_status(A_ENVIAR=1)
        )
        self.assertEqual(
            self.relatorio(ROTA, dia=HOJE, **outubro)["por_status"],
            por_status(VENCIDO=1)
        )


def linha_analitica(orcamento_id, concluido_em, status, **campos):
    return {
        "id": orcamento_id,
        "cliente_nome": "João da Silva",
        "concluido_em": concluido_em,
        "status": status,
        "esta_vencido": False,
        "valor_total": "240.00",
        "decisao_em": None,
        "motivo_reprovacao": "",
        "descricao_motivo_reprovacao": "",
        **campos,
    }


class RelatorioOrcamentosModoTests(RelatorioOrcamentosTestCase):
    def test_modo_fora_da_lista_e_recusado(self):
        self.assertResposta(
            self.pedir_relatorio(ROTA, modo="DETALHADO"),
            400,
            {"modo": ["\"DETALHADO\" não é um escolha válida."]}
        )

    def test_sem_o_modo_vale_o_sintetico(self):
        self.aprovado_em(date(2026, 11, 3))

        self.assertEqual(
            self.relatorio(ROTA),
            self.relatorio(ROTA, modo="SINTETICO")
        )
        self.assertEqual(self.relatorio(ROTA)["modo"], "SINTETICO")


class RelatorioOrcamentosAnaliticoTests(RelatorioOrcamentosTestCase):
    def analitico(self, usuario=None, **parametros):
        return self.relatorio(ROTA, usuario, modo="ANALITICO", **parametros)

    def test_uma_linha_por_proposta_na_ordem_da_conclusao(self):
        # A proposta concluída antes vem antes, mesmo com o id maior.
        depois = self.aprovado_em(date(2026, 11, 5), time(9, 30))
        antes = self.a_enviar_em(date(2026, 11, 3), time(15, 0))
        mesmo_instante = self.a_enviar_em(date(2026, 11, 5), time(9, 30))

        # Consultado em 06/11, com as propostas ainda na validade.
        self.assertEqual(self.analitico(dia=date(2026, 11, 6)), {
            "modo": "ANALITICO",
            "periodo": {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"},
            "filtros": {"status": None},
            "orcamentos": [
                linha_analitica(
                    antes,
                    "2026-11-03T15:00:00-03:00",
                    "A_ENVIAR"
                ),
                linha_analitica(
                    depois,
                    "2026-11-05T09:30:00-03:00",
                    "APROVADO",
                    decisao_em="2026-11-05T09:30:00-03:00"
                ),
                linha_analitica(
                    mesmo_instante,
                    "2026-11-05T09:30:00-03:00",
                    "A_ENVIAR"
                ),
            ],
        })

    def test_vencido_vem_com_o_status_e_a_marca_de_vencido(self):
        orcamento_id = self.aguardando_em(date(2026, 11, 2))

        self.assertEqual(self.analitico()["orcamentos"], [
            linha_analitica(
                orcamento_id,
                "2026-11-02T12:00:00-03:00",
                "AGUARDANDO_APROVACAO",
                esta_vencido=True
            ),
        ])

    def test_reprovacao_traz_a_data_da_decisao_o_motivo_e_a_descricao(self):
        orcamento_id = self.aguardando_em(date(2026, 11, 2))

        # 23:59 locais, que no UTC já é o dia seguinte.
        with self.em(date(2026, 11, 6), time(23, 59)):
            self.reprovar(orcamento_id, "OUTRO", "Cliente adiou a obra")

        self.assertEqual(self.analitico()["orcamentos"], [
            linha_analitica(
                orcamento_id,
                "2026-11-02T12:00:00-03:00",
                "REPROVADO",
                decisao_em="2026-11-06T23:59:00-03:00",
                motivo_reprovacao="OUTRO",
                descricao_motivo_reprovacao="Cliente adiou a obra"
            ),
        ])

    def test_filtro_status_vale_no_analitico(self):
        self.a_enviar_em(date(2026, 11, 2))
        recente = self.a_enviar_em(date(2026, 11, 15))
        self.aprovado_em(date(2026, 11, 3))

        dados = self.analitico(status="A_ENVIAR")

        self.assertEqual(dados["filtros"], {"status": "A_ENVIAR"})
        self.assertEqual(
            [linha["id"] for linha in dados["orcamentos"]],
            [recente]
        )

    def test_mesmo_periodo_e_filtros_do_sintetico(self):
        self.aprovado_em(date(2026, 10, 30))
        dentro = self.aprovado_em(date(2026, 11, 1), time(0, 0, 30))
        self.aprovado_em(date(2026, 11, 10), time(23, 59))

        dados = self.analitico(
            data_inicio="2026-11-01",
            data_fim="2026-11-09"
        )

        self.assertEqual(
            [linha["id"] for linha in dados["orcamentos"]],
            [dentro]
        )

    def test_sem_ver_valores_o_valor_total_nao_vem(self):
        usuario = criar_usuario_relatorios(
            "analitico.sem.valores@prestserv.test",
            permissoes=("ver_todos_orcamentos",)
        )
        self.aprovado_em(date(2026, 11, 3))

        dados = self.analitico(usuario)

        self.assertEqual(len(dados["orcamentos"]), 1)
        self.assertEqual(chaves_com_texto(dados, "valor"), set())

    def test_periodo_vazio_tem_a_lista_vazia(self):
        self.aprovado_em(date(2026, 10, 3))

        self.assertEqual(self.analitico()["orcamentos"], [])

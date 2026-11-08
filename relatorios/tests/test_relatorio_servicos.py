from datetime import date, time
from decimal import Decimal

from servicos.models import Servico

from .base import (
    HOJE,
    MENSAGEM_SEM_PERMISSAO_RELATORIOS,
    RelatoriosTestCase,
    chaves_com_texto,
    criar_usuario_relatorios,
)


ROTA = "relatorios-servicos"

MENSAGEM_SERVICO_NAO_ENCONTRADO = "Serviço não encontrado."


class RelatorioServicosTestCase(RelatoriosTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.servico_aterramento = Servico.objects.create(
            nome="Aterramento",
            tipo_preco="FIXO",
            preco=Decimal("50.00"),
            unidade_medida="UNIDADE",
        )

    def orcamento_com(self, itens):
        return self.criar_orcamento([
            {"servico": servico.id, "quantidade": quantidade}
            for servico, quantidade in itens
        ])

    def aprovado_com(self, dia, itens, hora=time(12, 0)):
        """
        Orçamento só com itens fixos, concluído, enviado e aprovado no
        instante. Cada item é (serviço, quantidade).
        """
        with self.em(dia, hora):
            orcamento_id = self.orcamento_com(itens)
            self.registrar_envio(orcamento_id)
            self.aprovar(orcamento_id)

        return orcamento_id

    def preparar_ranking(self):
        # Tomada: 240,00 + 160,00. Cabo: 0,33 m x 12,50 = 4,125, que
        # arredonda para 4,13 em cada item. Aterramento: 50,00.
        primeiro = self.aprovado_com(date(2026, 11, 3), [
            (self.servico_fixo, "3"),
            (self.servico_fixo_metro, "0.33"),
        ])
        segundo = self.aprovado_com(date(2026, 11, 5), [
            (self.servico_fixo, "2"),
            (self.servico_aterramento, "1"),
        ])
        terceiro = self.aprovado_com(date(2026, 11, 6), [
            (self.servico_fixo_metro, "0.33"),
        ])

        return primeiro, segundo, terceiro


class RelatorioServicosPermissaoTests(RelatorioServicosTestCase):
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


class RelatorioServicosFiltroTests(RelatorioServicosTestCase):
    def test_servico_inexistente_ou_nao_numerico_e_recusado(self):
        for valor in ("999999", "tomada"):
            with self.subTest(valor):
                self.assertResposta(
                    self.pedir_relatorio(ROTA, servico=valor),
                    400,
                    {"servico": [MENSAGEM_SERVICO_NAO_ENCONTRADO]}
                )

    def test_servico_filtra_e_vem_no_eco(self):
        self.preparar_ranking()

        dados = self.relatorio(ROTA, servico=str(self.servico_fixo_metro.id))

        self.assertEqual(
            dados["filtros"],
            {"servico": self.servico_fixo_metro.id}
        )
        self.assertEqual(dados["servicos"], [
            {
                "servico": self.servico_fixo_metro.id,
                "servico_nome": "Passagem de cabo",
                "quantidade_itens": 2,
                "valor_total": "8.26",
            },
        ])
        self.assertEqual(
            dados["totais"],
            {"quantidade_itens": 2, "valor_total": "8.26"}
        )

    def test_servico_inativo_tambem_e_aceito(self):
        dados = self.relatorio(ROTA, servico=str(self.servico_inativo.id))

        self.assertEqual(
            dados["filtros"],
            {"servico": self.servico_inativo.id}
        )
        self.assertEqual(dados["servicos"], [])


class RelatorioServicosEscopoTests(RelatorioServicosTestCase):
    def quantidade_de_itens(self, **parametros):
        return self.relatorio(ROTA, **parametros)["totais"][
            "quantidade_itens"
        ]

    def test_so_os_orcamentos_aprovados_entram(self):
        self.aprovado_com(date(2026, 11, 3), [(self.servico_fixo, "1")])
        self.reprovado_em(date(2026, 11, 4))
        self.aguardando_em(date(2026, 11, 5))
        self.a_enviar_em(date(2026, 11, 6))

        self.assertEqual(self.quantidade_de_itens(), 1)

    def test_aprovacao_as_23_59_do_ultimo_dia_entra_e_a_do_dia_seguinte_nao(
        self
    ):
        periodo = {"data_inicio": "2026-11-01", "data_fim": "2026-11-10"}

        self.aprovado_com(
            date(2026, 11, 10),
            [(self.servico_fixo, "1")],
            time(23, 59)
        )
        self.aprovado_com(
            date(2026, 11, 11),
            [(self.servico_fixo, "1")],
            time(0, 0, 30)
        )

        self.assertEqual(self.quantidade_de_itens(**periodo), 1)

    def test_aprovacao_de_reprovado_conta_na_data_nova(self):
        orcamento_id = self.reprovado_em(date(2026, 10, 28))

        self.aprovar_reprovado_em(orcamento_id, date(2026, 11, 2))

        self.assertEqual(self.quantidade_de_itens(), 1)
        self.assertEqual(
            self.quantidade_de_itens(
                data_inicio="2026-10-01",
                data_fim="2026-10-31"
            ),
            0
        )


class RelatorioServicosSinteticoTests(RelatorioServicosTestCase):
    def test_ranking_pela_quantidade_e_no_empate_pelo_nome(self):
        self.preparar_ranking()

        self.assertEqual(self.relatorio(ROTA), {
            "modo": "SINTETICO",
            "periodo": {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"},
            "filtros": {"servico": None},
            "servicos": [
                {
                    "servico": self.servico_fixo.id,
                    "servico_nome": "Instalação de tomada",
                    "quantidade_itens": 2,
                    "valor_total": "400.00",
                },
                # A soma dos subtotais: 4,13 + 4,13, e não 8,25.
                {
                    "servico": self.servico_fixo_metro.id,
                    "servico_nome": "Passagem de cabo",
                    "quantidade_itens": 2,
                    "valor_total": "8.26",
                },
                {
                    "servico": self.servico_aterramento.id,
                    "servico_nome": "Aterramento",
                    "quantidade_itens": 1,
                    "valor_total": "50.00",
                },
            ],
            "totais": {"quantidade_itens": 5, "valor_total": "458.26"},
        })

    def test_periodo_vazio(self):
        self.aprovado_com(date(2026, 10, 3), [(self.servico_fixo, "1")])

        dados = self.relatorio(ROTA)

        self.assertEqual(dados["servicos"], [])
        self.assertEqual(
            dados["totais"],
            {"quantidade_itens": 0, "valor_total": "0.00"}
        )


class RelatorioServicosAnaliticoTests(RelatorioServicosTestCase):
    def analitico(self, usuario=None, **parametros):
        return self.relatorio(ROTA, usuario, modo="ANALITICO", **parametros)

    def linha(self, servico, nome, orcamento_id, decisao_em, quantidade,
              unidade, valor):
        return {
            "servico": servico.id,
            "servico_nome": nome,
            "orcamento": orcamento_id,
            "cliente_nome": "João da Silva",
            "decisao_em": decisao_em,
            "quantidade": quantidade,
            "unidade_medida": unidade,
            "valor": valor,
        }

    def test_uma_linha_por_item_na_ordem_do_servico_e_da_aprovacao(self):
        primeiro, segundo, terceiro = self.preparar_ranking()

        self.assertEqual(self.analitico(), {
            "modo": "ANALITICO",
            "periodo": {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"},
            "filtros": {"servico": None},
            "itens": [
                self.linha(
                    self.servico_aterramento, "Aterramento", segundo,
                    "2026-11-05T12:00:00-03:00", "1.00", "UNIDADE", "50.00"
                ),
                self.linha(
                    self.servico_fixo, "Instalação de tomada", primeiro,
                    "2026-11-03T12:00:00-03:00", "3.00", "UNIDADE", "240.00"
                ),
                self.linha(
                    self.servico_fixo, "Instalação de tomada", segundo,
                    "2026-11-05T12:00:00-03:00", "2.00", "UNIDADE", "160.00"
                ),
                self.linha(
                    self.servico_fixo_metro, "Passagem de cabo", primeiro,
                    "2026-11-03T12:00:00-03:00", "0.33", "METRO", "4.13"
                ),
                self.linha(
                    self.servico_fixo_metro, "Passagem de cabo", terceiro,
                    "2026-11-06T12:00:00-03:00", "0.33", "METRO", "4.13"
                ),
            ],
        })

    def test_nome_atual_do_catalogo_mesmo_depois_de_renomeado(self):
        self.aprovado_com(date(2026, 11, 3), [(self.servico_fixo, "1")])

        Servico.objects.filter(pk=self.servico_fixo.pk).update(
            nome="Tomada 20A"
        )

        self.assertEqual(
            self.analitico()["itens"][0]["servico_nome"],
            "Tomada 20A"
        )
        self.assertEqual(
            self.relatorio(ROTA)["servicos"][0]["servico_nome"],
            "Tomada 20A"
        )

    def test_item_avaliado_tem_a_unidade_da_precificacao(self):
        with self.em(date(2026, 11, 3)):
            orcamento_id = self.criar_em_precificacao()
            self.concluir_precificacao(orcamento_id)
            self.registrar_envio(orcamento_id)
            self.aprovar(orcamento_id)

        itens = self.analitico(servico=str(self.servico_avaliacao.id))[
            "itens"
        ]

        self.assertEqual(itens, [
            self.linha(
                self.servico_avaliacao, "Revisão do quadro", orcamento_id,
                "2026-11-03T12:00:00-03:00", "1.00", "SERVICO_COMPLETO",
                "1000.00"
            ),
        ])

    def test_periodo_vazio_tem_a_lista_vazia(self):
        self.assertEqual(self.analitico()["itens"], [])


class RelatorioServicosValoresTests(RelatorioServicosTestCase):
    def test_sem_ver_valores_nenhuma_chave_de_valor_vem(self):
        usuario = criar_usuario_relatorios(
            "servicos.sem.valores@prestserv.test",
            permissoes=("ver_todos_orcamentos",)
        )
        self.preparar_ranking()

        sintetico = self.relatorio(ROTA, usuario)
        analitico = self.relatorio(ROTA, usuario, modo="ANALITICO")

        self.assertEqual(chaves_com_texto(sintetico, "valor"), set())
        self.assertEqual(chaves_com_texto(analitico, "valor"), set())
        self.assertEqual(sintetico["totais"], {"quantidade_itens": 5})
        self.assertEqual(
            [linha["quantidade_itens"] for linha in sintetico["servicos"]],
            [2, 2, 1]
        )
        self.assertEqual(len(analitico["itens"]), 5)
        self.assertEqual(analitico["itens"][0]["quantidade"], "1.00")

    def test_numeros_seguem_o_filtro_de_visibilidade(self):
        usuario = criar_usuario_relatorios(
            "servicos.sem.ver.todos@prestserv.test",
            permissoes=("ver_valores_orcamento",)
        )
        self.preparar_ranking()

        self.assertEqual(
            self.relatorio(ROTA, usuario)["totais"],
            {"quantidade_itens": 0, "valor_total": "0.00"}
        )


class RelatorioServicosHojeTests(RelatorioServicosTestCase):
    def test_periodo_padrao_e_o_mes_atual(self):
        self.aprovado_com(date(2026, 11, 30), [(self.servico_fixo, "1")])

        self.assertEqual(
            self.relatorio(ROTA, dia=HOJE)["periodo"],
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-30"}
        )
        self.assertEqual(
            self.relatorio(ROTA, dia=HOJE)["totais"]["quantidade_itens"],
            1
        )

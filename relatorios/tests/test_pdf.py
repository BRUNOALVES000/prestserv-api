import tempfile
from datetime import date, time
from pathlib import Path

from django.test import override_settings

from orcamentos.tests.base import url
from orcamentos.tests.test_pdf import (
    EMPRESA_TESTE,
    NOME_EMPRESA,
    contar_imagens,
    ler_autor,
    ler_paginas,
    normalizar_espacos,
    png_com_transparencia,
)

from ..pdfs import formatar_tempo
from .base import (
    MENSAGEM_DATA_INVALIDA,
    MENSAGEM_SEM_PERMISSAO_RELATORIOS,
    RelatoriosTestCase,
    criar_usuario_relatorios,
)


SEM_REGISTROS = "Nenhum registro no período."


@override_settings(**EMPRESA_TESTE)
class PdfRelatorioTestCase(RelatoriosTestCase):
    """Atalhos para pedir e ler o PDF de um relatório."""

    rota_pdf = None

    def pedir_pdf(self, usuario=None, dia=date(2026, 11, 18), **parametros):
        return self.pedir_relatorio(
            self.rota_pdf,
            usuario,
            dia,
            **parametros
        )

    def pdf(self, usuario=None, **parametros):
        resposta = self.pedir_pdf(usuario, **parametros)

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta["Content-Type"], "application/pdf")

        return resposta.content

    def texto(self, usuario=None, **parametros):
        """O texto de todas as páginas, com os espaços normalizados."""
        return normalizar_espacos(
            " ".join(ler_paginas(self.pdf(usuario, **parametros)))
        )

    def gravar_logo(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)

        caminho = Path(pasta.name) / "logo.png"
        caminho.write_bytes(png_com_transparencia())

        return caminho

    def assertDisposicao(self, parametros, disposicao, nome_arquivo):
        resposta = self.pedir_pdf(**parametros)

        self.assertResposta(resposta, 200)
        self.assertEqual(
            resposta["Content-Disposition"],
            f'{disposicao}; filename="{nome_arquivo}"'
        )


class PdfRelatorioOrcamentosTests(PdfRelatorioTestCase):
    rota_pdf = "relatorios-orcamentos-pdf"

    def preparar(self):
        # 800,00 + 240,00 + 160,00 aprovados; 3 de 5 decididos.
        self.aprovado_em(date(2026, 11, 3), quantidade="10")
        self.aprovado_em(date(2026, 11, 4))
        self.aprovado_em(date(2026, 11, 5), quantidade="2")
        self.reprovado_em(date(2026, 11, 6), motivo="PRECO")
        self.reprovado_em(
            date(2026, 11, 7),
            motivo="OUTRO",
            descricao="Cliente adiou a obra"
        )

    # Acesso

    def test_sem_login_recebe_401(self):
        self.assertResposta(self.obter(self.rota_pdf), 401)

    def test_atendente_recebe_403_mesmo_com_filtro_invalido(self):
        self.assertResposta(
            self.pedir_pdf(
                self.atendente_do_grupo.usuario,
                data_inicio="01/11/2026"
            ),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_RELATORIOS}
        )

    def test_filtro_invalido_recebe_o_mesmo_400_da_rota_de_dados(self):
        parametros = {"data_inicio": "2026-02-30", "data_fim": "2026-03-01"}
        corpo = {"data_inicio": [MENSAGEM_DATA_INVALIDA]}

        self.assertResposta(self.pedir_pdf(**parametros), 400, corpo)
        self.assertResposta(
            self.pedir_relatorio("relatorios-orcamentos", **parametros),
            400,
            corpo
        )

    def test_superusuario_recebe_o_pdf(self):
        self.assertTrue(self.pdf(self.superusuario).startswith(b"%PDF"))

    # Disposição e nome do arquivo

    def test_inline_por_padrao_e_anexo_com_download(self):
        mes = "sintetico_2026-11-01_2026-11-30"

        casos = (
            ({}, "inline", mes),
            ({"download": "nao"}, "inline", mes),
            ({"download": "1"}, "attachment", mes),
            ({"download": "true"}, "attachment", mes),
            ({"download": "SIM"}, "attachment", mes),
            (
                {
                    "modo": "ANALITICO",
                    "data_inicio": "2026-10-01",
                    "data_fim": "2026-10-15",
                },
                "inline",
                "analitico_2026-10-01_2026-10-15",
            ),
        )

        for parametros, disposicao, sufixo in casos:
            with self.subTest(parametros=parametros):
                self.assertDisposicao(
                    parametros,
                    disposicao,
                    f"relatorio_orcamentos_{sufixo}.pdf"
                )

    # Conteúdo

    def test_sintetico_com_titulo_periodo_filtros_e_numeros(self):
        self.preparar()

        texto = self.texto()

        for trecho in (
            "RELATÓRIO DE ORÇAMENTOS",
            "Sintético",
            "Período: 01/11/2026 a 30/11/2026",
            "Situação: Todas",
            "Emitido em 18/11/2026 às 12:00",
            "Situação Quantidade",
            "Aguardando aprovação 0",
            "Vencido 0",
            "Aprovado 3",
            "Reprovado 2",
            "Total 5",
            "Valor aprovado R$ 1.200,00",
            "Taxa de aprovação 60,00%",
            "Motivo de reprovação Quantidade",
            "Preço 1",
            "Desistência 0",
            "Outro 1",
        ):
            with self.subTest(trecho):
                self.assertIn(trecho, texto)

        # O filtro dos orçamentos é a situação, como na tela.
        self.assertNotIn("Status", texto)

    def test_filtro_de_status_aparece_com_o_rotulo(self):
        self.preparar()

        texto = self.texto(status="APROVADO")

        self.assertIn("Situação: Aprovado", texto)
        self.assertIn("Total 3", texto)
        self.assertIn("Taxa de aprovação 100,00%", texto)

    def test_taxa_sem_decisao_aparece_como_traco(self):
        self.a_enviar_em(date(2026, 11, 15))

        self.assertIn("Taxa de aprovação —", self.texto())

    def test_analitico_com_as_colunas_e_os_valores(self):
        self.preparar()
        self.aguardando_em(date(2026, 11, 2))

        texto = self.texto(modo="ANALITICO")

        for trecho in (
            "RELATÓRIO DE ORÇAMENTOS",
            "Analítico",
            "Nº Cliente Data da proposta Situação Valor Decisão Motivo",
            "João da Silva",
            "03/11/2026 12:00",
            "R$ 800,00",
            "Vencido",
            "Aprovado",
            "Outro — Cliente adiou a obra",
        ):
            with self.subTest(trecho):
                self.assertIn(trecho, texto)

    def test_sem_ver_valores_o_pdf_nao_mostra_valores(self):
        usuario = criar_usuario_relatorios(
            "pdf.sem.valores@prestserv.test",
            permissoes=("ver_todos_orcamentos",)
        )
        self.preparar()

        for modo in ("SINTETICO", "ANALITICO"):
            with self.subTest(modo):
                texto = self.texto(usuario, modo=modo)

                self.assertNotIn("R$", texto)
                self.assertNotIn("Valor", texto)
                self.assertIn("Aprovado", texto)

    def test_analitico_longo_continua_com_os_titulos_na_pagina_seguinte(self):
        with self.em(date(2026, 11, 10)):
            for _ in range(60):
                self.criar_a_enviar()

        paginas = ler_paginas(self.pdf(modo="ANALITICO"))

        self.assertGreaterEqual(len(paginas), 2)

        for numero, pagina in enumerate(paginas, start=1):
            with self.subTest(pagina=numero):
                self.assertIn(
                    "Nº Cliente Data da proposta Situação Valor Decisão Motivo",
                    normalizar_espacos(pagina)
                )
                self.assertIn(f"Página {numero}", pagina)

    def test_periodo_vazio_mostra_a_mensagem(self):
        self.aprovado_em(date(2026, 10, 3))

        for modo in ("SINTETICO", "ANALITICO"):
            with self.subTest(modo):
                texto = self.texto(modo=modo)

                self.assertIn(SEM_REGISTROS, texto)
                self.assertNotIn("Quantidade", texto)

    # Cabeçalho e rodapé

    def test_cabecalho_com_o_logo_e_rodape_com_o_sistema(self):
        with self.settings(EMPRESA_LOGO=self.gravar_logo()):
            pdf = self.pdf()

        self.assertEqual(contar_imagens(pdf), [1])
        self.assertEqual(ler_autor(pdf), NOME_EMPRESA)

        texto = normalizar_espacos(ler_paginas(pdf)[0])

        self.assertIn("CNPJ: 11.222.333/0001-81", texto)
        self.assertIn("PrestServ", texto)
        self.assertIn("Página 1", texto)

    def test_sem_logo_o_cabecalho_mostra_o_nome_da_empresa(self):
        pdf = self.pdf()

        self.assertEqual(contar_imagens(pdf), [0])
        self.assertIn(NOME_EMPRESA, normalizar_espacos(ler_paginas(pdf)[0]))

    def test_rota_so_aceita_get(self):
        self.assertResposta(
            self.como(self.gestor_do_grupo.usuario).post(
                url(self.rota_pdf),
                {},
                format="json"
            ),
            405
        )


@override_settings(**EMPRESA_TESTE)
class PdfRelatorioHorarioTests(PdfRelatorioTestCase):
    rota_pdf = "relatorios-orcamentos-pdf"

    def test_emitido_em_usa_a_hora_local(self):
        # No UTC, já é 01/12.
        resposta = self.pedir_relatorio(
            self.rota_pdf,
            dia=date(2026, 11, 30),
            hora=time(23, 30)
        )

        self.assertResposta(resposta, 200)

        texto = normalizar_espacos(" ".join(ler_paginas(resposta.content)))

        self.assertIn("Emitido em 30/11/2026 às 23:30", texto)
        self.assertIn("Período: 01/11/2026 a 30/11/2026", texto)


class PdfRelatorioOrdensServicoTests(PdfRelatorioTestCase):
    rota_pdf = "relatorios-ordens-servico-pdf"

    def concluida_em_uma_hora_e_meia(self):
        dia = date(2026, 11, 5)

        with self.em(dia, time(7, 0)):
            ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")

        with self.em(dia, time(8, 0)):
            self.assertResposta(self.iniciar(ordem_servico.id), 200)

        with self.em(dia, time(9, 30)):
            self.assertResposta(self.salvar_conclusao(ordem_servico.id), 200)
            self.assertResposta(self.concluir(ordem_servico.id), 200)

        return ordem_servico

    def preparar(self):
        # Rafael: uma concluída em 1 h 30 min e uma atrasada, que aguarda a
        # execução desde 12/11. Sem técnico: uma em definição.
        self.concluida_em_uma_hora_e_meia()
        self.os_em(
            "AGUARDANDO_EXECUCAO",
            date(2026, 11, 10),
            data=date(2026, 11, 12)
        )
        self.os_em("DEFINICAO")

    def test_acesso_e_o_mesmo_da_rota_de_dados(self):
        self.assertResposta(self.obter(self.rota_pdf), 401)
        self.assertResposta(
            self.pedir_pdf(self.tecnico_do_grupo.usuario),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_RELATORIOS}
        )
        self.assertResposta(
            self.pedir_pdf(tecnico="999999"),
            400,
            {"tecnico": ["Técnico não encontrado."]}
        )

    def test_nome_do_arquivo(self):
        self.assertDisposicao(
            {"modo": "ANALITICO", "download": "1"},
            "attachment",
            "relatorio_ordens_servico_analitico_2026-11-01_2026-11-30.pdf"
        )

    def test_sintetico_com_a_linha_sem_tecnico_e_os_totais(self):
        self.preparar()

        texto = self.texto()

        for trecho in (
            "RELATÓRIO DE ORDENS DE SERVIÇO POR TÉCNICO",
            "Sintético",
            "Técnico: Todos",
            "Status: Todos",
            (
                "Técnico Concluídas Em aberto Atrasadas Canceladas "
                "Tempo efetivo médio"
            ),
            "Rafael Técnico 1 1 1 0 1 h 30 min",
            "Sem técnico definido 0 1 0 0 —",
            "Total 1 2 1 0 1 h 30 min",
        ):
            with self.subTest(trecho):
                self.assertIn(trecho, texto)

        self.assertNotIn("R$", texto)

    def test_filtros_aparecem_com_o_nome_e_o_rotulo(self):
        self.preparar()

        texto = self.texto(tecnico=str(self.tecnico.id), status="CONCLUIDA")

        self.assertIn("Técnico: Rafael Técnico", texto)
        self.assertIn("Status: Concluída", texto)
        self.assertNotIn("Sem técnico definido", texto)

    def test_analitico_com_o_tempo_e_o_atrasada(self):
        self.preparar()

        texto = self.texto(modo="ANALITICO")

        for trecho in (
            "Analítico",
            (
                "Nº Orç. Cliente Técnico Status Criada Prevista Concluída "
                "Tempo Atrasada"
            ),
            "Aguardando execução",
            "Definição",
            "Sim",
            "Não",
            "12/11/2026",
        ):
            with self.subTest(trecho):
                self.assertIn(trecho, texto)

    def test_os_nunca_iniciada_mostra_o_tempo_como_traco(self):
        iniciada = self.os_do_cliente_em(
            "AGUARDANDO_EXECUCAO",
            date(2026, 11, 17),
            time(7, 0)
        )

        with self.em(date(2026, 11, 17), time(8, 0)):
            self.assertResposta(self.iniciar(iniciada.id), 200)

        # Iniciada: o tempo conta, e só a conclusão vem com o traço.
        texto = self.texto(modo="ANALITICO")

        self.assertIn("28 h", texto)
        self.assertEqual(texto.count("—"), 1)

        self.os_do_cliente_em("AGUARDANDO_EXECUCAO", date(2026, 11, 17))

        # Nunca iniciada: a conclusão e o tempo vêm com o traço.
        texto = self.texto(modo="ANALITICO")

        self.assertNotIn("0 min", texto)
        self.assertEqual(texto.count("—"), 3)

    def test_em_execucao_com_a_data_passada_nao_esta_atrasada(self):
        dia = date(2026, 11, 10)

        self.os_em("EM_EXECUCAO", dia, data=dia)

        texto = self.texto(modo="ANALITICO")

        self.assertIn("Não", texto)
        self.assertNotIn("Sim", texto)
        self.assertIn("Total 0 1 0 0 —", self.texto())

    def test_formato_do_tempo(self):
        for segundos, esperado in (
            (None, "—"),
            (0, "0 min"),
            (59, "0 min"),
            (45 * 60, "45 min"),
            (2 * 3600, "2 h"),
            (5400, "1 h 30 min"),
            (26 * 3600 + 5 * 60 + 59, "26 h 5 min"),
        ):
            with self.subTest(segundos=segundos):
                self.assertEqual(formatar_tempo(segundos), esperado)

    def test_analitico_longo_continua_com_os_titulos(self):
        for _ in range(60):
            self.os_em("DEFINICAO", date(2026, 11, 10))

        paginas = ler_paginas(self.pdf(modo="ANALITICO"))

        self.assertGreaterEqual(len(paginas), 2)

        for pagina in paginas:
            self.assertIn(
                "Nº Orç. Cliente Técnico Status",
                normalizar_espacos(pagina)
            )

    def test_periodo_vazio_mostra_a_mensagem(self):
        for modo in ("SINTETICO", "ANALITICO"):
            with self.subTest(modo):
                self.assertIn(SEM_REGISTROS, self.texto(modo=modo))


class PdfRelatorioServicosTests(PdfRelatorioTestCase):
    rota_pdf = "relatorios-servicos-pdf"

    def preparar(self):
        # Tomada: 10 x 80,00 e 2 x 80,00. Cabo: 0,33 m x 12,50 = 4,13.
        for dia, itens in (
            (
                date(2026, 11, 3),
                [(self.servico_fixo, "10"), (self.servico_fixo_metro, "0.33")],
            ),
            (date(2026, 11, 5), [(self.servico_fixo, "2")]),
        ):
            with self.em(dia):
                orcamento_id = self.criar_orcamento([
                    {"servico": servico.id, "quantidade": quantidade}
                    for servico, quantidade in itens
                ])
                self.registrar_envio(orcamento_id)
                self.aprovar(orcamento_id)

    def test_acesso_e_o_mesmo_da_rota_de_dados(self):
        self.assertResposta(self.obter(self.rota_pdf), 401)
        self.assertResposta(
            self.pedir_pdf(self.atendente_do_grupo.usuario),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_RELATORIOS}
        )
        self.assertResposta(
            self.pedir_pdf(servico="tomada"),
            400,
            {"servico": ["Serviço não encontrado."]}
        )

    def test_nome_do_arquivo(self):
        self.assertDisposicao(
            {"data_inicio": "2026-11-01", "data_fim": "2026-11-15"},
            "inline",
            "relatorio_servicos_sintetico_2026-11-01_2026-11-15.pdf"
        )

    def test_ranking_com_os_totais(self):
        self.preparar()

        texto = self.texto()

        for trecho in (
            "RELATÓRIO DE SERVIÇOS MAIS ORÇADOS",
            "Sintético",
            "Serviço: Todos",
            "Posição Serviço Itens Valor",
            "1º Instalação de tomada 2 R$ 960,00",
            "2º Passagem de cabo 1 R$ 4,13",
            "Total 3 R$ 964,13",
        ):
            with self.subTest(trecho):
                self.assertIn(trecho, texto)

        self.assertNotIn("Valor total", texto)

    def test_filtro_aparece_com_o_nome_do_servico(self):
        self.preparar()

        texto = self.texto(servico=str(self.servico_fixo_metro.id))

        self.assertIn("Serviço: Passagem de cabo", texto)
        self.assertIn("Total 1 R$ 4,13", texto)

    def test_analitico_com_a_quantidade_e_a_unidade(self):
        self.preparar()

        texto = self.texto(modo="ANALITICO")

        for trecho in (
            "Analítico",
            "Serviço Orç. Cliente Aprovado em Quantidade Unidade Valor",
            "João da Silva",
            "03/11/2026 12:00",
            "10 Unidade R$ 800,00",
            "0,33 Metro R$ 4,13",
        ):
            with self.subTest(trecho):
                self.assertIn(trecho, texto)

    def test_sem_ver_valores_o_pdf_nao_mostra_valores(self):
        usuario = criar_usuario_relatorios(
            "pdf.servicos.sem.valores@prestserv.test",
            permissoes=("ver_todos_orcamentos",)
        )
        self.preparar()

        for modo in ("SINTETICO", "ANALITICO"):
            with self.subTest(modo):
                texto = self.texto(usuario, modo=modo)

                self.assertNotIn("R$", texto)
                self.assertNotIn("Valor", texto)
                self.assertIn("Instalação de tomada", texto)

        self.assertIn("Total 3", self.texto(usuario))

    def test_periodo_vazio_mostra_a_mensagem(self):
        for modo in ("SINTETICO", "ANALITICO"):
            with self.subTest(modo):
                self.assertIn(SEM_REGISTROS, self.texto(modo=modo))

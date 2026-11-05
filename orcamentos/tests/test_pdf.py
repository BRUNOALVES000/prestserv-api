import tempfile
from datetime import time, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from django.test import override_settings
from PIL import Image
from pypdf import PdfReader

from clientes.models import Cliente, EnderecoCliente
from servicos.models import Servico

from ..models import ItemOrcamento, Orcamento
from .base import (
    OrcamentoAPITestCase,
    hoje,
    instante_local,
    relogio_em,
    url,
)


NOME_EMPRESA = "Elétrica Exemplo Instalações"

ENDERECO_EMPRESA = "Rua Exemplo, 100, Centro, Goianésia/GO, CEP 76380-000"

# Os testes do PDF fixam os dados da empresa, sem depender do .env, e um
# caminho de logo que não existe, fora do repositório.
EMPRESA_TESTE = {
    "EMPRESA_NOME": NOME_EMPRESA,
    "EMPRESA_CNPJ": "11222333000181",
    "EMPRESA_ENDERECO": ENDERECO_EMPRESA,
    "EMPRESA_TELEFONE": "62987654321",
    "EMPRESA_EMAIL": "contato@example.com",
    "EMPRESA_LOGO": (
        Path(tempfile.gettempdir()) / "prestserv-testes" / "sem-logo.png"
    ),
}

# As linhas que o cabeçalho mostra com esses dados.
LINHAS_EMPRESA = (
    "CNPJ: 11.222.333/0001-81",
    ENDERECO_EMPRESA,
    "Telefone/WhatsApp: (62) 98765-4321",
    "E-mail: contato@example.com",
)

# Os textos fixos do aceite, na ordem. Entre a declaração e a data, embaixo
# da linha da assinatura, vêm o nome e o documento do cliente. O "Data:",
# em negrito, e a máscara, na mesma linha, são conferidos à parte.
TEXTOS_ACEITE = (
    "ACEITE DA PROPOSTA",
    "Declaro estar de acordo com esta proposta.",
    "Data:",
    "____/____/______",
)

# O nome e o CPF do cliente dos testes do conteúdo, como o aceite os mostra.
CLIENTE_ACEITE_CPF = "Fernanda Lopes Ribeiro — CPF 529.982.247-25"


def ler_paginas(conteudo):
    """Texto de cada página do PDF, na ordem das páginas."""
    return [
        pagina.extract_text()
        for pagina in PdfReader(BytesIO(conteudo)).pages
    ]


def contar_imagens(conteudo):
    """Quantidade de imagens de cada página do PDF, na ordem das páginas."""
    return [
        len(pagina.images)
        for pagina in PdfReader(BytesIO(conteudo)).pages
    ]


def ler_autor(conteudo):
    """Autor gravado nas propriedades do PDF."""
    return PdfReader(BytesIO(conteudo)).metadata.author


def normalizar_espacos(texto):
    """Troca as quebras de linha e os espaços repetidos por um espaço só."""
    return " ".join(texto.split())


def png_com_transparencia():
    """PNG com o fundo transparente e um retângulo opaco no meio."""
    imagem = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
    imagem.paste((31, 41, 55, 255), (20, 20, 280, 100))

    arquivo = BytesIO()
    imagem.save(arquivo, format="PNG")

    return arquivo.getvalue()


@override_settings(**EMPRESA_TESTE)
class ConteudoPdfOrcamentoTests(OrcamentoAPITestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        # Gravados só com os dígitos, como a API grava.
        cls.cliente_pdf = Cliente.objects.create(
            nome="Fernanda Lopes Ribeiro",
            documento="52998224725",
            email="fernanda.ribeiro@example.com",
            telefone="62981234567",
        )
        cls.endereco_pdf = EnderecoCliente.objects.create(
            cliente=cls.cliente_pdf,
            tipo="RES",
            cep="76380000",
            logradouro="Rua 15",
            numero="230",
            complemento="Casa 2",
            bairro="Setor Universitário",
            cidade="Goianésia",
            estado="GO",
        )

    def iniciar_proposta(self):
        """
        Cria o orçamento, que avança direto para a definição técnica e
        copia os dados do cliente.
        """
        return self.criar_orcamento(
            [
                {"servico": self.servico_fixo.id, "quantidade": "2"},
                {"servico": self.servico_avaliacao.id},
            ],
            cliente=self.cliente_pdf,
            endereco=self.endereco_pdf,
        )

    def concluir_proposta(self, orcamento_id, observacoes=None):
        """Leva o orçamento da definição técnica até A_ENVIAR."""
        self.concluir_definicao(orcamento_id)
        self.concluir_avaliacao(orcamento_id)

        dados = self.dados_precificacao(orcamento_id)

        if observacoes is not None:
            dados["observacoes"] = observacoes

        resposta = self.como(self.usuario_precificacao).post(
            url("orcamentos-concluir-precificacao", orcamento_id),
            dados,
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")

    def criar_proposta(self, observacoes=None):
        orcamento_id = self.iniciar_proposta()
        self.concluir_proposta(orcamento_id, observacoes)
        return orcamento_id

    def paginas_do_pdf(self, orcamento_id):
        resposta = self.como(self.usuario_consulta).get(
            url("orcamentos-pdf", orcamento_id)
        )

        self.assertResposta(resposta, 200)

        return ler_paginas(resposta.content)

    def texto_do_pdf(self, orcamento_id):
        return "\n".join(self.paginas_do_pdf(orcamento_id))

    def assertAceiteInteiroNaUltimaPagina(self, paginas, cliente):
        """
        Os textos do aceite estão na última página, na ordem, e em nenhuma
        outra, com o nome e o documento do cliente entre a declaração e a
        data.
        """
        titulo, declaracao, data, mascara_data = TEXTOS_ACEITE
        textos = (titulo, declaracao, cliente, data, mascara_data)

        for texto in textos:
            self.assertIn(texto, paginas[-1])

            for pagina in paginas[:-1]:
                self.assertNotIn(texto, pagina)

        posicoes = [paginas[-1].index(texto) for texto in textos]

        self.assertEqual(posicoes, sorted(posicoes))

    def test_titulo_numero_data_e_validade(self):
        # Às 22:30 do horário local, no UTC já é o dia seguinte.
        dia = hoje()

        with relogio_em(instante_local(dia, time(22, 30))):
            orcamento_id = self.criar_proposta()
            texto = self.texto_do_pdf(orcamento_id)

        orcamento = self.recarregar(orcamento_id)

        self.assertEqual(
            orcamento.concluido_em.astimezone(dt_timezone.utc).date(),
            dia + timedelta(days=1)
        )

        self.assertIn("PROPOSTA COMERCIAL", texto)
        self.assertIn(f"Orçamento nº {orcamento_id}", texto)
        self.assertIn("Data da proposta", texto)
        self.assertIn(dia.strftime("%d/%m/%Y"), texto)
        self.assertIn("Validade", texto)
        self.assertIn(orcamento.data_validade.strftime("%d/%m/%Y"), texto)

    def test_dados_do_cliente_formatados_pelo_snapshot(self):
        orcamento_id = self.iniciar_proposta()

        # O cadastro muda depois do avanço, que já copiou os dados do cliente.
        Cliente.objects.filter(pk=self.cliente_pdf.pk).update(
            nome="Nome Alterado no Cadastro"
        )

        self.concluir_proposta(orcamento_id)

        texto = normalizar_espacos(self.texto_do_pdf(orcamento_id))

        self.assertIn("Fernanda Lopes Ribeiro", texto)
        self.assertNotIn("Nome Alterado no Cadastro", texto)
        self.assertIn("529.982.247-25", texto)
        self.assertIn("(62) 98123-4567", texto)
        self.assertIn("fernanda.ribeiro@example.com", texto)
        self.assertIn(
            "Rua 15, 230 - Casa 2 - Setor Universitário - Goianésia/GO"
            " - CEP: 76380-000",
            texto
        )

    def test_itens_com_descricao_comercial_e_total(self):
        texto = normalizar_espacos(self.texto_do_pdf(self.criar_proposta()))

        self.assertIn("Instalação de tomada", texto)
        self.assertIn("Tomada 10A", texto)
        self.assertIn("R$ 80,00", texto)
        self.assertIn("R$ 160,00", texto)

        # O nome do item e a descrição comercial, que o repete.
        self.assertEqual(texto.count("Revisão do quadro"), 2)
        self.assertIn("Execução: Revisão do quadro", texto)
        self.assertNotIn("Revisão completa do quadro de distribuição", texto)
        self.assertIn("Serviço completo", texto)
        self.assertIn("R$ 1.000,00", texto)

        self.assertIn("TOTAL DA PROPOSTA", texto)
        self.assertIn("R$ 1.160,00", texto)

    def test_parecer_tecnico_nao_aparece(self):
        orcamento_id = self.criar_proposta()

        self.assertEqual(
            ItemOrcamento.objects.get(
                orcamento_id=orcamento_id,
                servico=self.servico_avaliacao
            ).parecer_tecnico,
            "Parecer técnico: Revisão do quadro"
        )

        texto = normalizar_espacos(self.texto_do_pdf(orcamento_id))

        self.assertIn("Revisão do quadro", texto)
        self.assertNotIn("Parecer técnico", texto)

    def test_observacoes_com_quebras_de_linha(self):
        texto = self.texto_do_pdf(
            self.criar_proposta(
                observacoes=(
                    "Material não incluso.\n"
                    "Pagamento: 50% na aprovação & 50% na conclusão."
                )
            )
        )

        linhas = [linha.strip() for linha in texto.splitlines()]

        self.assertIn("OBSERVAÇÕES", linhas)
        self.assertEqual(
            linhas.index("Material não incluso.") + 1,
            linhas.index("Pagamento: 50% na aprovação & 50% na conclusão.")
        )
        self.assertLess(
            texto.index("TOTAL DA PROPOSTA"),
            texto.index("OBSERVAÇÕES")
        )
        self.assertLess(
            texto.index("OBSERVAÇÕES"),
            texto.index("Material não incluso.")
        )

    def test_sem_observacoes_o_titulo_nao_aparece(self):
        texto = self.texto_do_pdf(self.criar_proposta())

        self.assertIn("TOTAL DA PROPOSTA", texto)
        self.assertNotIn("OBSERVAÇÕES", texto)

    def test_observacoes_so_com_espacos_nao_mostram_o_bloco(self):
        orcamento_id = self.criar_proposta()
        espacos = "  \r\n\t \n  "

        # Gravadas direto no banco, sem passar pela API, que apara os espaços.
        Orcamento.objects.filter(pk=orcamento_id).update(observacoes=espacos)

        self.assertEqual(self.recarregar(orcamento_id).observacoes, espacos)

        texto = self.texto_do_pdf(orcamento_id)

        self.assertIn("TOTAL DA PROPOSTA", texto)
        self.assertNotIn("OBSERVAÇÕES", texto)

    def test_observacoes_longas_continuam_na_pagina_seguinte(self):
        linhas_texto = [f"Linha {numero:02d}." for numero in range(1, 81)]
        observacoes = "\n".join(linhas_texto)

        # O texto fica dentro do limite de 1000 caracteres, com mais linhas
        # do que cabem numa página.
        self.assertLessEqual(len(observacoes), 1000)

        # Gravadas pela API, na conclusão da precificação.
        orcamento_id = self.criar_proposta(observacoes=observacoes)

        self.assertEqual(
            self.recarregar(orcamento_id).observacoes,
            observacoes
        )

        paginas = self.paginas_do_pdf(orcamento_id)
        texto = "\n".join(paginas)

        self.assertEqual(texto.count("OBSERVAÇÕES"), 1)

        # Todas as linhas, cada uma uma vez, na ordem: nenhuma se perde ou se
        # repete na quebra de página.
        self.assertEqual(
            [
                linha.strip()
                for linha in texto.splitlines()
                if linha.strip().startswith("Linha ")
            ],
            linhas_texto
        )

        # O bloco começa logo depois do total e continua na página seguinte.
        pagina_do_total = next(
            pagina
            for pagina in paginas
            if "TOTAL DA PROPOSTA" in pagina
        )

        self.assertIn("Linha 01.", pagina_do_total)
        self.assertNotIn("Linha 80.", pagina_do_total)

        self.assertAceiteInteiroNaUltimaPagina(paginas, CLIENTE_ACEITE_CPF)
        self.assertLess(
            texto.index("Linha 80."),
            texto.index("ACEITE DA PROPOSTA")
        )

    def test_aceite_na_ultima_pagina_depois_do_total_e_das_observacoes(self):
        paginas = self.paginas_do_pdf(
            self.criar_proposta(observacoes="Material não incluso.")
        )

        self.assertAceiteInteiroNaUltimaPagina(paginas, CLIENTE_ACEITE_CPF)

        texto = "\n".join(paginas)

        self.assertLess(
            texto.index("TOTAL DA PROPOSTA"),
            texto.index("OBSERVAÇÕES")
        )
        self.assertLess(
            texto.index("Material não incluso."),
            texto.index("ACEITE DA PROPOSTA")
        )

        # O nome do cliente vem embaixo da linha da assinatura, e o selo da
        # assinatura digital já traz o nome de quem assina.
        self.assertNotIn("Assinatura do cliente", texto)
        self.assertNotIn("Nome:", texto)

    def test_aceite_tambem_sem_observacoes(self):
        paginas = self.paginas_do_pdf(self.criar_proposta())

        self.assertAceiteInteiroNaUltimaPagina(paginas, CLIENTE_ACEITE_CPF)

        texto = "\n".join(paginas)

        self.assertNotIn("OBSERVAÇÕES", texto)
        self.assertLess(
            texto.index("TOTAL DA PROPOSTA"),
            texto.index("ACEITE DA PROPOSTA")
        )

    def test_aceite_com_o_nome_e_o_cnpj_do_cliente_pelo_snapshot(self):
        cliente = Cliente.objects.create(
            nome="Silva & Filhos Instalações Ltda",
            documento="11444777000161",
            email="contato@silvaefilhos.example.com",
            telefone="6232221100",
        )
        endereco = EnderecoCliente.objects.create(
            cliente=cliente,
            tipo="RES",
            cep="76380000",
            logradouro="Avenida Brasil",
            numero="1500",
            complemento="Sala 3",
            bairro="Centro",
            cidade="Goianésia",
            estado="GO",
        )

        # Só com o item fixo, o orçamento vai direto para A_ENVIAR e copia
        # os dados do cliente.
        orcamento_id = self.criar_a_enviar(cliente=cliente, endereco=endereco)

        # O cadastro muda depois do avanço.
        Cliente.objects.filter(pk=cliente.pk).update(
            nome="Nome Alterado no Cadastro"
        )

        paginas = self.paginas_do_pdf(orcamento_id)

        self.assertAceiteInteiroNaUltimaPagina(
            paginas,
            "Silva & Filhos Instalações Ltda — CNPJ 11.444.777/0001-61"
        )
        self.assertNotIn("Nome Alterado no Cadastro", "\n".join(paginas))

    def test_aceite_so_com_o_nome_quando_o_documento_nao_e_cpf_nem_cnpj(self):
        orcamento_id = self.criar_proposta()

        # Gravado direto no banco, sem passar pela API, que só aceita CPF e
        # CNPJ válidos.
        Orcamento.objects.filter(pk=orcamento_id).update(
            cliente_documento="12345"
        )

        linhas = [
            linha.strip()
            for linha in self.paginas_do_pdf(orcamento_id)[-1].splitlines()
        ]

        declaracao = linhas.index("Declaro estar de acordo com esta proposta.")

        self.assertEqual(linhas[declaracao + 1], "Fernanda Lopes Ribeiro")

    def test_aceite_fica_inteiro_numa_so_pagina(self):
        servicos = [
            Servico.objects.create(
                nome=f"Ponto de iluminação {numero:02d}",
                tipo_preco="FIXO",
                preco=Decimal("50.00"),
                unidade_medida="UNIDADE",
            )
            for numero in range(1, 41)
        ]

        # Só com itens fixos, o orçamento vai direto para A_ENVIAR.
        orcamento_id = self.criar_orcamento(
            [
                {"servico": servico.id, "quantidade": "1"}
                for servico in servicos
            ],
            cliente=self.cliente_pdf,
            endereco=self.endereco_pdf,
        )

        self.assertEqual(self.recarregar(orcamento_id).status, "A_ENVIAR")

        # O aceite fica na última página, e o número dela é o total de
        # páginas.
        paginas_do_aceite = set()

        # A cada volta, as observações ganham 6 linhas, gravadas direto no
        # banco, e empurram o aceite para baixo. Em alguma volta, ele deixa
        # de caber no fim da página e passa inteiro para a seguinte.
        for quantidade_linhas in range(0, 55, 6):
            Orcamento.objects.filter(pk=orcamento_id).update(
                observacoes="\n".join(
                    f"Observação {numero}."
                    for numero in range(1, quantidade_linhas + 1)
                )
            )

            paginas = self.paginas_do_pdf(orcamento_id)

            with self.subTest(linhas=quantidade_linhas):
                # Os itens passam da primeira página.
                self.assertNotIn("Ponto de iluminação 40", paginas[0])
                self.assertAceiteInteiroNaUltimaPagina(
                    paginas, CLIENTE_ACEITE_CPF
                )

                if quantidade_linhas == 0:
                    # Sem observações, o aceite cabe na página do total.
                    self.assertIn("TOTAL DA PROPOSTA", paginas[-1])

            paginas_do_aceite.add(len(paginas))

        self.assertGreater(len(paginas_do_aceite), 1)


@override_settings(**EMPRESA_TESTE)
class CabecalhoEmpresaPdfTests(OrcamentoAPITestCase):
    def gerar_pdf(self):
        """PDF, pela rota, de um orçamento só com item fixo, já em A_ENVIAR."""
        resposta = self.como(self.usuario_consulta).get(
            url("orcamentos-pdf", self.criar_a_enviar())
        )

        self.assertResposta(resposta, 200)

        return resposta.content

    def gravar_logo(self, conteudo):
        """Grava o logo numa pasta temporária, apagada no fim do teste."""
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)

        caminho = Path(pasta.name) / "logo.png"
        caminho.write_bytes(conteudo)

        return caminho

    def assertLogoIlegivelTrocadoPeloNome(self, conteudo):
        caminho = self.gravar_logo(conteudo)

        with self.settings(EMPRESA_LOGO=caminho):
            with self.assertLogs("orcamentos.pdfs", "WARNING") as registros:
                pdf = self.gerar_pdf()

        self.assertIn(str(caminho), registros.output[0])
        self.assertIn(NOME_EMPRESA, normalizar_espacos(ler_paginas(pdf)[0]))
        self.assertEqual(sum(contar_imagens(pdf)), 0)

    def test_sem_logo_mostra_o_nome_e_os_dados_da_empresa(self):
        # Sem o arquivo do logo, nada vai para o log: o logo é opcional.
        with self.assertNoLogs("orcamentos.pdfs", "WARNING"):
            pdf = self.gerar_pdf()

        texto = normalizar_espacos(ler_paginas(pdf)[0])

        self.assertIn(NOME_EMPRESA, texto)
        # O rodapé continua com o nome do sistema.
        self.assertEqual(texto.count("PrestServ"), 1)

        for linha in LINHAS_EMPRESA:
            self.assertIn(linha, texto)

        self.assertEqual(sum(contar_imagens(pdf)), 0)
        self.assertEqual(ler_autor(pdf), NOME_EMPRESA)

    def test_com_logo_mostra_a_imagem_no_lugar_do_nome(self):
        caminho = self.gravar_logo(png_com_transparencia())

        with self.settings(EMPRESA_LOGO=caminho):
            pdf = self.gerar_pdf()

        self.assertEqual(contar_imagens(pdf)[0], 1)

        # A transparência do PNG chega ao PDF.
        self.assertEqual(
            PdfReader(BytesIO(pdf)).pages[0].images[0].image.mode,
            "RGBA"
        )

        texto = normalizar_espacos(ler_paginas(pdf)[0])

        self.assertNotIn(NOME_EMPRESA, texto)
        self.assertEqual(texto.count("PrestServ"), 1)

        for linha in LINHAS_EMPRESA:
            self.assertIn(linha, texto)

    def test_arquivo_que_nao_e_imagem_no_logo_mostra_o_nome(self):
        self.assertLogoIlegivelTrocadoPeloNome(
            "Este arquivo não é uma imagem.".encode()
        )

    def test_logo_corrompido_mostra_o_nome(self):
        conteudo = png_com_transparencia()
        cortado = conteudo[:len(conteudo) // 2]

        # Cortado ao meio, o PNG ainda abre pelo cabeçalho, e a falha só
        # aparece ao decodificar a imagem inteira.
        with Image.open(BytesIO(cortado)) as imagem:
            self.assertEqual(imagem.size, (300, 120))

            with self.assertRaises(OSError):
                imagem.load()

        self.assertLogoIlegivelTrocadoPeloNome(cortado)

    @override_settings(
        EMPRESA_NOME="",
        EMPRESA_CNPJ="",
        EMPRESA_ENDERECO="",
        EMPRESA_TELEFONE="",
        EMPRESA_EMAIL="",
    )
    def test_sem_os_dados_da_empresa_mostra_prestserv(self):
        pdf = self.gerar_pdf()
        texto = normalizar_espacos(ler_paginas(pdf)[0])

        # No cabeçalho e no rodapé.
        self.assertEqual(texto.count("PrestServ"), 2)

        for trecho in (
            "CNPJ",
            "Telefone/WhatsApp",
            "E-mail:",
            ENDERECO_EMPRESA,
        ):
            self.assertNotIn(trecho, texto)

        self.assertEqual(sum(contar_imagens(pdf)), 0)
        self.assertEqual(ler_autor(pdf), "PrestServ")

    @override_settings(EMPRESA_NOME="", EMPRESA_CNPJ="", EMPRESA_EMAIL="")
    def test_so_as_linhas_dos_dados_preenchidos(self):
        texto = normalizar_espacos(ler_paginas(self.gerar_pdf())[0])

        # Sem o nome, o cabeçalho mostra o nome do sistema.
        self.assertEqual(texto.count("PrestServ"), 2)
        self.assertIn(ENDERECO_EMPRESA, texto)
        self.assertIn("Telefone/WhatsApp: (62) 98765-4321", texto)
        self.assertNotIn("CNPJ", texto)
        self.assertNotIn("E-mail:", texto)

    def test_cnpj_e_telefone_com_ou_sem_mascara_e_nome_com_e_comercial(self):
        nome = "Luz & Força Instalações"

        for cnpj, telefone in (
            ("11222333000181", "62987654321"),
            ("11.222.333/0001-81", "(62) 98765-4321"),
        ):
            with self.subTest(cnpj=cnpj, telefone=telefone):
                with self.settings(
                    EMPRESA_NOME=nome,
                    EMPRESA_CNPJ=cnpj,
                    EMPRESA_TELEFONE=telefone,
                ):
                    pdf = self.gerar_pdf()

                texto = normalizar_espacos(ler_paginas(pdf)[0])

                self.assertIn(nome, texto)
                self.assertIn("CNPJ: 11.222.333/0001-81", texto)
                self.assertIn("Telefone/WhatsApp: (62) 98765-4321", texto)
                self.assertEqual(ler_autor(pdf), nome)

    def test_cep_desce_junto_com_o_numero_quando_a_linha_nao_cabe(self):
        # Na coluna dos dados da empresa, o endereço não cabe numa linha só,
        # e a quebra cairia entre o "CEP" e o número.
        inicio = "Rua Exemplo, 100, Centro, Goianésia/GO,"

        for cep, linha_do_cep in (
            ("CEP 76380-000", "CEP 76380-000"),
            ("CEP: 76380-000", "CEP: 76380-000"),
            ("Cep  76380-000", "Cep 76380-000"),
        ):
            with self.subTest(cep=cep):
                with self.settings(EMPRESA_ENDERECO=f"{inicio} {cep}"):
                    pdf = self.gerar_pdf()

                # O espaço não separável conta como um espaço comum.
                linhas = [
                    linha.replace("\xa0", " ").strip()
                    for linha in ler_paginas(pdf)[0].splitlines()
                ]

                self.assertIn(inicio, linhas)
                self.assertIn(linha_do_cep, linhas)

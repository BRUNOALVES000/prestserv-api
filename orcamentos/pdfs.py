import logging
import re
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    ParagraphStyle,
    getSampleStyleSheet,
)
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .enums import (
    StatusOrcamentoEnum,
    TipoPrecoItemOrcamentoEnum,
    UnidadeMedidaEnum,
)

logger = logging.getLogger(__name__)

STATUS_PDF_DISPONIVEL = frozenset({
    StatusOrcamentoEnum.A_ENVIAR.value,
    StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
    StatusOrcamentoEnum.APROVADO.value,
    StatusOrcamentoEnum.REPROVADO.value,
})

# Fica no rodapé e substitui o nome da empresa quando ele não está
# configurado.
NOME_SISTEMA = "PrestServ"

# O "CEP" seguido do número no endereço da empresa, com ou sem os
# dois-pontos, em maiúsculas ou minúsculas.
CEP_SEGUIDO_DO_NUMERO = re.compile(
    r"\b(CEP:?)\s+(?=\d)",
    re.IGNORECASE
)


COR_PRINCIPAL = colors.HexColor(
    "#1F2937"
)

COR_SECUNDARIA = colors.HexColor(
    "#F3F4F6"
)

COR_BORDA = colors.HexColor(
    "#D1D5DB"
)

COR_TEXTO_SECUNDARIO = colors.HexColor(
    "#6B7280"
)


UNIDADES_MEDIDA_LABEL = {
    UnidadeMedidaEnum.UNIDADE.value: "Unidade",
    UnidadeMedidaEnum.METRO.value: "Metro",
    UnidadeMedidaEnum.METRO_QUADRADO.value: "Metro²",
    UnidadeMedidaEnum.QUILOMETRO.value: "Quilômetro",
    UnidadeMedidaEnum.HORA.value: "Hora",
    UnidadeMedidaEnum.DIA.value: "Dia",
    UnidadeMedidaEnum.SERVICO_COMPLETO.value: "Serviço completo",
}

# O tipo do documento do cliente pela quantidade de dígitos.
TIPOS_DOCUMENTO = {
    11: "CPF",
    14: "CNPJ",
}


def _formatar_moeda(
    valor
):
    if valor is None:
        return "-"

    valor_formatado = (
        f"{valor:,.2f}"
        .replace(",", "_")
        .replace(".", ",")
        .replace("_", ".")
    )

    return f"R$ {valor_formatado}"


def _formatar_quantidade(
    valor
):
    if valor is None:
        return "-"

    if valor == valor.to_integral():
        return str(
            int(valor)
        )

    return (
        f"{valor:.2f}"
        .replace(".", ",")
    )


def _formatar_unidade_medida(
    unidade
):
    if not unidade:
        return "-"

    return UNIDADES_MEDIDA_LABEL.get(
        unidade,
        unidade
    )


def _formatar_documento(
    documento
):
    if not documento:
        return "-"

    digitos = "".join(
        caractere
        for caractere in documento
        if caractere.isdigit()
    )

    if len(digitos) == 11:
        return (
            f"{digitos[0:3]}."
            f"{digitos[3:6]}."
            f"{digitos[6:9]}-"
            f"{digitos[9:11]}"
        )

    if len(digitos) == 14:
        return (
            f"{digitos[0:2]}."
            f"{digitos[2:5]}."
            f"{digitos[5:8]}/"
            f"{digitos[8:12]}-"
            f"{digitos[12:14]}"
        )

    return documento


def _formatar_telefone(
    telefone
):
    if not telefone:
        return "-"

    digitos = "".join(
        caractere
        for caractere in telefone
        if caractere.isdigit()
    )

    if len(digitos) == 11:
        return (
            f"({digitos[0:2]}) "
            f"{digitos[2:7]}-"
            f"{digitos[7:11]}"
        )

    if len(digitos) == 10:
        return (
            f"({digitos[0:2]}) "
            f"{digitos[2:6]}-"
            f"{digitos[6:10]}"
        )

    return telefone


def _formatar_cep(
    cep
):
    if not cep:
        return "-"

    digitos = "".join(
        caractere
        for caractere in cep
        if caractere.isdigit()
    )

    if len(digitos) == 8:
        return (
            f"{digitos[0:5]}-"
            f"{digitos[5:8]}"
        )

    return cep


def _formatar_texto_paragrafo(
    texto
):
    if not texto:
        return ""

    texto = (
        texto
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )

    return (
        escape(texto)
        .replace("\n", "<br/>")
    )


def _obter_descricao_exibida(
    item
):
    if (
        item.tipo_preco
        == TipoPrecoItemOrcamentoEnum.AVALIACAO.value
    ):
        descricao_comercial = (
            item.descricao_comercial
        )

        if (
            not descricao_comercial
            or not descricao_comercial.strip()
        ):
            raise ValueError(
                "Item de orçamento por avaliação "
                "sem descrição comercial definida."
            )

        return descricao_comercial.strip()

    return item.descricao_servico or ""


def _identificar_cliente(
    orcamento
):
    # O nome e o documento do cliente, do snapshot do orçamento, como em
    # "Nome — CPF 000.000.000-00". O documento que não tem o tamanho de um
    # CPF ou de um CNPJ fica de fora.
    documento = (
        orcamento.cliente_documento
        or ""
    )

    digitos = "".join(
        caractere
        for caractere in documento
        if caractere.isdigit()
    )

    tipo_documento = TIPOS_DOCUMENTO.get(
        len(digitos)
    )

    if tipo_documento is None:
        return orcamento.cliente_nome

    return (
        f"{orcamento.cliente_nome} — "
        f"{tipo_documento} "
        f"{_formatar_documento(documento)}"
    )


def _manter_cep_junto_do_numero(
    endereco
):
    # Troca os espaços entre o "CEP" e o número por um espaço não
    # separável: quando a linha não cabe, os dois descem juntos para a
    # linha de baixo.
    return CEP_SEGUIDO_DO_NUMERO.sub(
        "\\1\u00a0",
        endereco
    )


def _linhas_empresa():
    linhas = []

    if settings.EMPRESA_CNPJ:
        linhas.append(
            "CNPJ: "
            f"{_formatar_documento(settings.EMPRESA_CNPJ)}"
        )

    if settings.EMPRESA_ENDERECO:
        linhas.append(
            _manter_cep_junto_do_numero(
                settings.EMPRESA_ENDERECO
            )
        )

    if settings.EMPRESA_TELEFONE:
        linhas.append(
            "Telefone/WhatsApp: "
            f"{_formatar_telefone(settings.EMPRESA_TELEFONE)}"
        )

    if settings.EMPRESA_EMAIL:
        linhas.append(
            "E-mail: "
            f"{settings.EMPRESA_EMAIL}"
        )

    return linhas


def _ler_logo_empresa():
    caminho = settings.EMPRESA_LOGO

    if (
        not caminho
        or not Path(caminho).is_file()
    ):
        return None

    # A imagem é decodificada por inteiro aqui, como o ReportLab fará ao
    # desenhá-la: um arquivo ilegível falha agora, e não na geração do PDF.
    try:
        conteudo = Path(
            caminho
        ).read_bytes()

        ImageReader(
            BytesIO(
                conteudo
            )
        ).getRGBData()
    except Exception:
        logger.warning(
            "Não foi possível ler o logo da empresa em %s; "
            "o cabeçalho usa o nome no lugar dele.",
            caminho,
            exc_info=True,
        )

        return None

    return conteudo


def montar_cabecalho_empresa(
    identificacao_documento
):
    """
    O cabeçalho dos PDFs: o logo da empresa, ou o nome quando não há logo,
    os dados da empresa e, à direita, a identificação do documento, em
    texto com a marcação do ReportLab.
    """
    nome_empresa = (
        settings.EMPRESA_NOME
        or NOME_SISTEMA
    )

    estilos = getSampleStyleSheet()

    estilo_marca = ParagraphStyle(
        "MarcaEmpresa",
        parent=estilos["Title"],
        fontSize=14,
        leading=17,
        alignment=TA_LEFT,
        textColor=COR_PRINCIPAL,
    )

    estilo_empresa = ParagraphStyle(
        "DadosEmpresa",
        parent=estilos["BodyText"],
        fontSize=7.5,
        leading=9.5,
        textColor=COR_PRINCIPAL,
    )

    estilo_documento = ParagraphStyle(
        "IdentificacaoDocumento",
        parent=estilos["BodyText"],
        fontSize=10,
        leading=14,
        alignment=TA_RIGHT,
        textColor=COR_PRINCIPAL,
    )

    logo = _ler_logo_empresa()

    if logo is None:
        identificacao_empresa = Paragraph(
            f"<b>{escape(nome_empresa)}</b>",
            estilo_marca
        )
    else:
        identificacao_empresa = Image(
            BytesIO(
                logo
            ),
            width=45 * mm,
            height=22 * mm,
            kind="proportional",
        )

    cabecalho = Table(
        [
            [
                identificacao_empresa,
                Paragraph(
                    "<br/>".join(
                        escape(linha)
                        for linha in _linhas_empresa()
                    ),
                    estilo_empresa
                ),
                Paragraph(
                    identificacao_documento,
                    estilo_documento
                ),
            ]
        ],
        colWidths=[
            50 * mm,
            70 * mm,
            60 * mm,
        ],
    )

    cabecalho.setStyle(
        TableStyle([
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "MIDDLE",
            ),
            (
                "LINEBELOW",
                (0, 0),
                (-1, -1),
                1,
                COR_PRINCIPAL,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
        ])
    )

    return cabecalho


def desenhar_rodape(
    canvas,
    documento
):
    canvas.saveState()

    canvas.setFont(
        "Helvetica",
        7
    )

    canvas.setFillColor(
        COR_TEXTO_SECUNDARIO
    )

    canvas.drawString(
        documento.leftMargin,
        8 * mm,
        NOME_SISTEMA
    )

    canvas.drawRightString(
        A4[0] - documento.rightMargin,
        8 * mm,
        f"Página {documento.page}"
    )

    canvas.restoreState()


def gerar_pdf_orcamento(
    orcamento
):
    if (
        orcamento.status
        not in STATUS_PDF_DISPONIVEL
    ):
        raise ValueError(
            "O orçamento ainda não possui "
            "uma proposta comercial disponível "
            "para geração do PDF."
        )

    if orcamento.valor_total is None:
        raise ValueError(
            "O orçamento não possui "
            "valor total definido."
        )

    if orcamento.concluido_em is None:
        raise ValueError(
            "O orçamento ainda não foi "
            "concluído comercialmente."
        )

    if orcamento.data_validade is None:
        raise ValueError(
            "O orçamento não possui "
            "data de validade definida."
        )

    itens = list(
        orcamento.itens.all()
    )

    if not itens:
        raise ValueError(
            "O orçamento não possui itens."
        )

    for item in itens:
        if (
            not item.unidade_medida
            or item.quantidade is None
            or item.preco_unitario is None
            or item.subtotal is None
        ):
            raise ValueError(
                f"O item {item.id} não possui "
                "precificação comercial completa."
            )

        _obter_descricao_exibida(
            item
        )

    valor_total_itens = sum(
        (
            item.subtotal
            for item in itens
        ),
        Decimal("0.00")
    )

    if (
        valor_total_itens
        != orcamento.valor_total
    ):
        raise ValueError(
            "O valor total do orçamento "
            "não corresponde à soma dos itens."
        )

    nome_empresa = (
        settings.EMPRESA_NOME
        or NOME_SISTEMA
    )

    buffer = BytesIO()

    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
        title=(
            f"Orçamento #{orcamento.id}"
        ),
        author=nome_empresa,
    )

    estilos = getSampleStyleSheet()

    estilo_normal = estilos["BodyText"]

    estilo_secao = ParagraphStyle(
        "TituloSecao",
        parent=estilos["Heading3"],
        fontSize=9,
        leading=12,
        textColor=COR_PRINCIPAL,
        spaceBefore=12,
        spaceAfter=5,
    )

    estilo_item = ParagraphStyle(
        "ItemOrcamento",
        parent=estilos["BodyText"],
        fontSize=9,
        leading=11,
    )

    estilo_identificacao = ParagraphStyle(
        "IdentificacaoCliente",
        parent=estilos["BodyText"],
        fontSize=8,
        leading=10,
        alignment=TA_CENTER,
    )

    estilo_data_aceite = ParagraphStyle(
        "DataAceite",
        parent=estilos["BodyText"],
        fontSize=9,
        leading=11,
        alignment=TA_CENTER,
    )

    elementos = []

    # Cabeçalho

    elementos.append(
        montar_cabecalho_empresa(
            (
                "<b>PROPOSTA COMERCIAL</b>"
                f"<br/>Orçamento nº {orcamento.id}"
            )
        )
    )

    elementos.append(
        Spacer(
            1,
            10
        )
    )

    # Data da proposta e validade

    dados_datas = [
        [
            Paragraph(
                (
                    "<b>Data da proposta</b>"
                    "<br/>"
                    #f"{orcamento.concluido_em.strftime('%d/%m/%Y')}"
                    f"{timezone.localtime(orcamento.concluido_em).strftime('%d/%m/%Y')}"
                ),
                estilo_normal
            ),
            Paragraph(
                (
                    "<b>Validade</b>"
                    "<br/>"
                    f"{orcamento.data_validade.strftime('%d/%m/%Y')}"
                ),
                estilo_normal
            ),
        ]
    ]

    tabela_datas = Table(
        dados_datas,
        colWidths=[
            90 * mm,
            90 * mm,
        ],
    )

    tabela_datas.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, -1),
                COR_SECUNDARIA,
            ),
            (
                "BOX",
                (0, 0),
                (-1, -1),
                0.5,
                COR_BORDA,
            ),
            (
                "INNERGRID",
                (0, 0),
                (-1, -1),
                0.5,
                COR_BORDA,
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                6,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                6,
            ),
        ])
    )

    elementos.append(
        tabela_datas
    )

    # Dados do cliente

    elementos.append(
        Paragraph(
            "DADOS DO CLIENTE",
            estilo_secao
        )
    )

    dados_cliente = [
        [
            "Cliente",
            Paragraph(
                escape(
                    orcamento.cliente_nome
                ),
                estilo_normal
            ),
            "Documento",
            _formatar_documento(
                orcamento.cliente_documento
            ),
        ],
        [
            "Telefone",
            _formatar_telefone(
                orcamento.cliente_telefone
            ),
            "E-mail",
            Paragraph(
                escape(
                    orcamento.cliente_email or "-"
                ),
                estilo_normal
            ),
        ],
    ]

    tabela_cliente = Table(
        dados_cliente,
        colWidths=[
            20 * mm,
            70 * mm,
            22 * mm,
            68 * mm,
        ],
    )

    tabela_cliente.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, -1),
                COR_SECUNDARIA,
            ),
            (
                "BOX",
                (0, 0),
                (-1, -1),
                0.5,
                COR_BORDA,
            ),
            (
                "FONTNAME",
                (0, 0),
                (0, -1),
                "Helvetica-Bold",
            ),
            (
                "FONTNAME",
                (2, 0),
                (2, -1),
                "Helvetica-Bold",
            ),
            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "MIDDLE",
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                6,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                6,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                5,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                5,
            ),
        ])
    )

    elementos.append(
        tabela_cliente
    )

    # Local de execução

    elementos.append(
        Paragraph(
            "LOCAL DE EXECUÇÃO",
            estilo_secao
        )
    )

    endereco = (
        f"{orcamento.logradouro_execucao}, "
        f"{orcamento.numero_execucao}"
    )

    if orcamento.complemento_execucao:
        endereco += (
            f" - "
            f"{orcamento.complemento_execucao}"
        )

    endereco += (
        f" - {orcamento.bairro_execucao}"
        f" - {orcamento.cidade_execucao}/"
        f"{orcamento.estado_execucao}"
        f" - CEP: "
        f"{_formatar_cep(orcamento.cep_execucao)}"
    )

    tabela_endereco = Table(
        [
            [
                Paragraph(
                    escape(
                        endereco
                    ),
                    estilo_normal
                )
            ]
        ],
        colWidths=[
            180 * mm
        ],
    )

    tabela_endereco.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, -1),
                COR_SECUNDARIA,
            ),
            (
                "BOX",
                (0, 0),
                (-1, -1),
                0.5,
                COR_BORDA,
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                6,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                6,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                5,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                5,
            ),
        ])
    )

    elementos.append(
        tabela_endereco
    )

    # Serviços

    elementos.append(
        Paragraph(
            "SERVIÇOS",
            estilo_secao
        )
    )

    dados_itens = [
        [
            "Serviço",
            "Unidade",
            "Qtd.",
            "Valor unitário",
            "Subtotal",
        ]
    ]

    for item in itens:
        nome_servico = escape(
            item.nome_servico
        )

        descricao_exibida = (
            _formatar_texto_paragrafo(
                _obter_descricao_exibida(
                    item
                )
            )
        )

        descricao_valor_zero = escape(
            item.descricao_valor_zero or ""
        )

        descricao_item = (
            f"<b>{nome_servico}</b>"
        )

        if descricao_exibida:
            descricao_item += (
                f"<br/>"
                f'<font size="7">'
                f"{descricao_exibida}"
                f"</font>"
            )

        if (
            item.preco_unitario == 0
            and descricao_valor_zero
        ):
            descricao_item += (
                f"<br/>"
                f'<font size="7">'
                f"<b>Sem cobrança:</b> "
                f"{descricao_valor_zero}"
                f"</font>"
            )

        dados_itens.append([
            Paragraph(
                descricao_item,
                estilo_item
            ),
            _formatar_unidade_medida(
                item.unidade_medida
            ),
            _formatar_quantidade(
                item.quantidade
            ),
            _formatar_moeda(
                item.preco_unitario
            ),
            _formatar_moeda(
                item.subtotal
            ),
        ])

    tabela_itens = Table(
        dados_itens,
        colWidths=[
            72 * mm,
            32 * mm,
            14 * mm,
            30 * mm,
            32 * mm,
        ],
        repeatRows=1,
    )

    tabela_itens.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, 0),
                COR_PRINCIPAL,
            ),
            (
                "TEXTCOLOR",
                (0, 0),
                (-1, 0),
                colors.white,
            ),
            (
                "FONTNAME",
                (0, 0),
                (-1, 0),
                "Helvetica-Bold",
            ),
            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "FONTSIZE",
                (0, 0),
                (-1, 0),
                7.5,
            ),
            (
                "GRID",
                (0, 0),
                (-1, -1),
                0.35,
                COR_BORDA,
            ),
            (
                "VALIGN",
                (0, 0),
                (-1, -1),
                "TOP",
            ),
            (
                "ALIGN",
                (1, 1),
                (2, -1),
                "CENTER",
            ),
            (
                "ALIGN",
                (3, 1),
                (-1, -1),
                "RIGHT",
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                4,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                4,
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                4,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                4,
            ),
        ])
    )

    elementos.append(
        tabela_itens
    )

    # Total

    elementos.append(
        Spacer(
            1,
            8
        )
    )

    tabela_total = Table(
        [
            [
                "TOTAL DA PROPOSTA",
                _formatar_moeda(
                    orcamento.valor_total
                ),
            ]
        ],
        colWidths=[
            120 * mm,
            60 * mm,
        ],
    )

    tabela_total.setStyle(
        TableStyle([
            (
                "BACKGROUND",
                (0, 0),
                (-1, -1),
                COR_SECUNDARIA,
            ),
            (
                "BOX",
                (0, 0),
                (-1, -1),
                0.8,
                COR_PRINCIPAL,
            ),
            (
                "FONTNAME",
                (0, 0),
                (-1, -1),
                "Helvetica-Bold",
            ),
            (
                "FONTSIZE",
                (0, 0),
                (-1, -1),
                11,
            ),
            (
                "ALIGN",
                (1, 0),
                (1, 0),
                "RIGHT",
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                8,
            ),
        ])
    )

    elementos.append(
        tabela_total
    )

    # Observações
    if (
        orcamento.observacoes
        and orcamento.observacoes.strip()
    ):
        elementos.append(
            Paragraph(
                "OBSERVAÇÕES",
                estilo_secao
            )
        )

        # A caixa pode continuar na página seguinte: um texto com muitas
        # linhas passaria da altura de uma página.
        tabela_observacoes = Table(
            [
                [
                    Paragraph(
                        _formatar_texto_paragrafo(
                            orcamento.observacoes
                        ),
                        estilo_normal
                    )
                ]
            ],
            colWidths=[
                180 * mm
            ],
            splitInRow=1,
        )

        tabela_observacoes.setStyle(
            TableStyle([
                (
                    "BOX",
                    (0, 0),
                    (-1, -1),
                    0.5,
                    COR_BORDA,
                ),
                (
                    "LEFTPADDING",
                    (0, 0),
                    (-1, -1),
                    6,
                ),
                (
                    "RIGHTPADDING",
                    (0, 0),
                    (-1, -1),
                    6,
                ),
                (
                    "TOPPADDING",
                    (0, 0),
                    (-1, -1),
                    6,
                ),
                (
                    "BOTTOMPADDING",
                    (0, 0),
                    (-1, -1),
                    6,
                ),
            ])
        )

        elementos.append(
            tabela_observacoes
        )

    # Aceite

    tabela_assinatura = Table(
        [
            [
                Paragraph(
                    escape(
                        _identificar_cliente(
                            orcamento
                        )
                    ),
                    estilo_identificacao
                ),
            ],
            [
                Paragraph(
                    "<b>Data:</b> ____/____/______",
                    estilo_data_aceite
                ),
            ],
        ],
        colWidths=[
            120 * mm,
        ],
        hAlign="CENTER",
    )

    tabela_assinatura.setStyle(
        TableStyle([
            (
                "LINEABOVE",
                (0, 0),
                (0, 0),
                0.8,
                COR_PRINCIPAL,
            ),
            (
                "LEFTPADDING",
                (0, 0),
                (-1, -1),
                0,
            ),
            (
                "RIGHTPADDING",
                (0, 0),
                (-1, -1),
                0,
            ),
            (
                "TOPPADDING",
                (0, 0),
                (-1, 0),
                3,
            ),
            (
                "TOPPADDING",
                (0, 1),
                (-1, -1),
                16,
            ),
            (
                "BOTTOMPADDING",
                (0, 0),
                (-1, -1),
                2,
            ),
        ])
    )

    # O aceite não se divide entre páginas: se não couber, vai inteiro
    # para a seguinte.
    elementos.append(
        KeepTogether([
            Paragraph(
                "ACEITE DA PROPOSTA",
                estilo_secao
            ),
            Paragraph(
                "Declaro estar de acordo com esta proposta.",
                estilo_normal
            ),
            # Espaço livre para o selo da assinatura digital do gov.br.
            Spacer(
                1,
                25 * mm
            ),
            tabela_assinatura,
        ])
    )

    # Geração do PDF

    documento.build(
        elementos,
        onFirstPage=desenhar_rodape,
        onLaterPages=desenhar_rodape,
    )

    pdf = buffer.getvalue()

    buffer.close()

    return pdf
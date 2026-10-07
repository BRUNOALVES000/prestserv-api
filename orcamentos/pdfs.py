from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import (
    ParagraphStyle,
    getSampleStyleSheet,
)
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .enums import (
    StatusOrcamentoEnum,
    TipoPrecoItemOrcamentoEnum,
)

STATUS_PDF_DISPONIVEL = frozenset({
    StatusOrcamentoEnum.A_ENVIAR.value,
    StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
    StatusOrcamentoEnum.APROVADO.value,
    StatusOrcamentoEnum.REPROVADO.value,
})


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
    "UNIDADE": "Unidade",
    "METRO": "Metro",
    "METRO_QUADRADO": "Metro²",
    "QUILOMETRO": "Quilômetro",
    "HORA": "Hora",
    "DIA": "Dia",
    "SERVICO_COMPLETO": "Serviço completo",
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


def _desenhar_rodape(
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
        "PrestServ"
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
        author="PrestServ",
    )

    estilos = getSampleStyleSheet()

    estilo_normal = estilos["BodyText"]

    estilo_marca = ParagraphStyle(
        "MarcaPrestServ",
        parent=estilos["Title"],
        fontSize=20,
        leading=24,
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

    elementos = []

    # Cabeçalho

    cabecalho = Table(
        [
            [
                Paragraph(
                    "<b>PrestServ</b>",
                    estilo_marca
                ),
                Paragraph(
                    (
                        "<b>PROPOSTA COMERCIAL</b>"
                        f"<br/>Orçamento nº {orcamento.id}"
                    ),
                    estilo_documento
                ),
            ]
        ],
        colWidths=[
            100 * mm,
            80 * mm,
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

    elementos.append(
        cabecalho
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
    if orcamento.observacoes:
        elementos.append(
            Paragraph(
                "OBSERVAÇÕES",
                estilo_secao
            )
        )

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

    # Geração do PDF

    documento.build(
        elementos,
        onFirstPage=_desenhar_rodape,
        onLaterPages=_desenhar_rodape,
    )

    pdf = buffer.getvalue()

    buffer.close()

    return pdf
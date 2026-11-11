"""
PDF dos relatórios gerenciais. Os dados são os mesmos da rota JSON, já sem
as chaves de valor para quem não pode vê-las: a coluna que não veio não
aparece no PDF.
"""

from collections import namedtuple
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone

from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from colaboradores.models import Colaborador
from orcamentos.enums import MotivoReprovacaoEnum
from orcamentos.pdfs import (
    COR_BORDA,
    COR_PRINCIPAL,
    COR_SECUNDARIA,
    COR_TEXTO_SECUNDARIO,
    NOME_SISTEMA,
    UNIDADES_MEDIDA_LABEL,
    desenhar_rodape,
    montar_cabecalho_empresa,
)
from ordens_servico.enums import StatusOrdemServicoEnum
from servicos.models import Servico

from .enums import ModoRelatorioEnum, StatusRelatorioOrcamentoEnum


# A largura útil da página, com as margens da proposta.
LARGURA_UTIL = A4[0] - 30 * mm

TRACO = "—"

SEM_REGISTROS = "Nenhum registro no período."

TODOS = "Todos"

TODAS = "Todas"

ROTULOS_MODO = {
    ModoRelatorioEnum.SINTETICO.value: "Sintético",
    ModoRelatorioEnum.ANALITICO.value: "Analítico",
}

ROTULOS_SITUACAO_ORCAMENTO = {
    StatusRelatorioOrcamentoEnum.A_ENVIAR.value: "A enviar",
    StatusRelatorioOrcamentoEnum.AGUARDANDO_APROVACAO.value: (
        "Aguardando aprovação"
    ),
    StatusRelatorioOrcamentoEnum.VENCIDO.value: "Vencido",
    StatusRelatorioOrcamentoEnum.APROVADO.value: "Aprovado",
    StatusRelatorioOrcamentoEnum.REPROVADO.value: "Reprovado",
}

ROTULOS_MOTIVO_REPROVACAO = {
    MotivoReprovacaoEnum.PRECO.value: "Preço",
    MotivoReprovacaoEnum.PRAZO.value: "Prazo",
    MotivoReprovacaoEnum.CONCORRENTE.value: "Concorrente",
    MotivoReprovacaoEnum.DESISTENCIA.value: "Desistência",
    MotivoReprovacaoEnum.OUTRO.value: "Outro",
}

ROTULOS_STATUS_ORDEM_SERVICO = {
    StatusOrdemServicoEnum.DEFINICAO.value: "Definição",
    StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value: "Aguardando execução",
    StatusOrdemServicoEnum.EM_EXECUCAO.value: "Em execução",
    StatusOrdemServicoEnum.PAUSADA.value: "Pausada",
    StatusOrdemServicoEnum.CONCLUIDA.value: "Concluída",
    StatusOrdemServicoEnum.CANCELADA.value: "Cancelada",
}

SEM_TECNICO = "Sem técnico definido"

# Uma coluna da tabela: o título, o peso na largura, a função que tira o
# texto da linha e o alinhamento.
Coluna = namedtuple(
    "Coluna",
    ["titulo", "peso", "texto", "a_direita"],
    defaults=[False]
)


# Formatos

def formatar_moeda(valor):
    if valor is None:
        return TRACO

    valor_formatado = (
        f"{Decimal(valor):,.2f}"
        .replace(",", "_")
        .replace(".", ",")
        .replace("_", ".")
    )

    return f"R$ {valor_formatado}"


def formatar_taxa(valor):
    if valor is None:
        return TRACO

    return f"{Decimal(valor):.2f}".replace(".", ",") + "%"


def formatar_data(valor):
    if valor is None:
        return TRACO

    return date.fromisoformat(valor).strftime("%d/%m/%Y")


def formatar_data_hora(valor):
    # A data e a hora no fuso da API, como nas respostas.
    if valor is None:
        return TRACO

    return timezone.localtime(
        datetime.fromisoformat(valor)
    ).strftime("%d/%m/%Y %H:%M")


def formatar_rotulo(rotulos, valor):
    if not valor:
        return TRACO

    return rotulos.get(valor, valor)


def formatar_tempo(segundos):
    """O tempo em horas e minutos, como "1 h 30 min", sem os segundos."""
    if segundos is None:
        return TRACO

    horas, minutos = divmod(segundos // 60, 60)

    if horas and minutos:
        return f"{horas} h {minutos} min"

    if horas:
        return f"{horas} h"

    return f"{minutos} min"


def formatar_sim_nao(valor):
    return "Sim" if valor else "Não"


def formatar_quantidade(valor):
    # Sem casas quando inteira, como na proposta: "3" ou "0,33".
    if valor is None:
        return TRACO

    quantidade = Decimal(valor)

    if quantidade == quantidade.to_integral():
        return str(int(quantidade))

    return f"{quantidade:.2f}".replace(".", ",")


# Montagem

def estilos_relatorio():
    estilos = getSampleStyleSheet()

    return {
        "informacoes": ParagraphStyle(
            "InformacoesRelatorio",
            parent=estilos["BodyText"],
            fontSize=8,
            leading=11,
            textColor=COR_TEXTO_SECUNDARIO,
        ),
        "secao": ParagraphStyle(
            "SecaoRelatorio",
            parent=estilos["Heading3"],
            fontSize=9,
            leading=12,
            textColor=COR_PRINCIPAL,
            spaceBefore=10,
            spaceAfter=4,
        ),
        "celula": ParagraphStyle(
            "CelulaRelatorio",
            parent=estilos["BodyText"],
            fontSize=8,
            leading=10,
            alignment=TA_LEFT,
        ),
        "celula_direita": ParagraphStyle(
            "CelulaRelatorioDireita",
            parent=estilos["BodyText"],
            fontSize=8,
            leading=10,
            alignment=TA_RIGHT,
        ),
        "vazio": ParagraphStyle(
            "SemRegistros",
            parent=estilos["BodyText"],
            fontSize=9,
            leading=12,
            spaceBefore=10,
        ),
    }


def montar_tabela(colunas, linhas, totais=None):
    """
    A tabela com a linha de títulos repetida em cada página e, quando
    houver, a linha de totais no fim, em negrito.
    """
    estilos = estilos_relatorio()
    soma_pesos = sum(coluna.peso for coluna in colunas)

    def celula(texto, coluna, negrito=False):
        texto = escape(texto)

        return Paragraph(
            f"<b>{texto}</b>" if negrito else texto,
            estilos["celula_direita" if coluna.a_direita else "celula"]
        )

    dados = [
        [celula(coluna.titulo, coluna, negrito=True) for coluna in colunas],
    ]

    for linha in linhas:
        dados.append([
            celula(coluna.texto(linha), coluna)
            for coluna in colunas
        ])

    if totais is not None:
        dados.append([
            celula(texto, coluna, negrito=True)
            for coluna, texto in zip(colunas, totais)
        ])

    tabela = Table(
        dados,
        colWidths=[
            LARGURA_UTIL * coluna.peso / soma_pesos
            for coluna in colunas
        ],
        repeatRows=1,
    )

    estilo = [
        ("BACKGROUND", (0, 0), (-1, 0), COR_SECUNDARIA),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, COR_PRINCIPAL),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, COR_BORDA),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]

    if totais is not None:
        estilo.append(
            ("LINEABOVE", (0, -1), (-1, -1), 0.75, COR_PRINCIPAL)
        )

    tabela.setStyle(TableStyle(estilo))

    return tabela


def montar_resumo(pares):
    """Uma tabela de duas colunas, com o rótulo e o valor."""
    return montar_tabela(
        [
            Coluna("Resumo", 3, lambda par: par[0]),
            Coluna("", 2, lambda par: par[1], a_direita=True),
        ],
        pares
    )


def titulo_secao(texto):
    return Paragraph(
        escape(texto),
        estilos_relatorio()["secao"]
    )


def texto_dos_filtros(dados, filtros):
    """
    A linha do período, dos filtros e da emissão. Os filtros vêm como
    pares (rótulo, texto), com o texto do filtro vazio já preenchido, como
    "Todos" ou "Todas".
    """
    periodo = dados["periodo"]
    emitido_em = timezone.localtime(timezone.now())

    partes = [
        (
            f"Período: {formatar_data(periodo['data_inicio'])} a "
            f"{formatar_data(periodo['data_fim'])}"
        ),
        *(
            f"{rotulo}: {texto}"
            for rotulo, texto in filtros
        ),
        (
            f"Emitido em {emitido_em.strftime('%d/%m/%Y')} às "
            f"{emitido_em.strftime('%H:%M')}"
        ),
    ]

    return " · ".join(partes)


def gerar_pdf_relatorio(titulo, dados, filtros, corpo):
    """
    O PDF de um relatório em A4 retrato: o cabeçalho da empresa, com o
    título e o modo à direita, a linha do período e dos filtros e o corpo.
    Sem corpo, vem a mensagem de que não há registros no período.
    """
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
        title=titulo.capitalize(),
        author=nome_empresa,
    )

    estilos = estilos_relatorio()

    elementos = [
        montar_cabecalho_empresa(
            f"<b>{escape(titulo.upper())}</b>"
            f"<br/>{ROTULOS_MODO[dados['modo']]}"
        ),
        Spacer(1, 6),
        Paragraph(
            escape(texto_dos_filtros(dados, filtros)),
            estilos["informacoes"]
        ),
    ]

    if corpo:
        elementos.extend(corpo)
    else:
        elementos.append(
            Paragraph(SEM_REGISTROS, estilos["vazio"])
        )

    documento.build(
        elementos,
        onFirstPage=desenhar_rodape,
        onLaterPages=desenhar_rodape,
    )

    pdf = buffer.getvalue()

    buffer.close()

    return pdf


# Relatório de orçamentos

def corpo_orcamentos_sintetico(dados):
    if dados["quantidade"] == 0:
        return []

    resumo = []

    if "valor_aprovado" in dados:
        resumo.append(
            ("Valor aprovado", formatar_moeda(dados["valor_aprovado"]))
        )

    resumo.append(
        ("Taxa de aprovação", formatar_taxa(dados["taxa_aprovacao"]))
    )

    return [
        titulo_secao("PROPOSTAS POR SITUAÇÃO"),
        montar_tabela(
            [
                Coluna(
                    "Situação",
                    3,
                    lambda linha: formatar_rotulo(
                        ROTULOS_SITUACAO_ORCAMENTO,
                        linha["status"]
                    )
                ),
                Coluna(
                    "Quantidade",
                    2,
                    lambda linha: str(linha["quantidade"]),
                    a_direita=True
                ),
            ],
            dados["por_status"],
            totais=("Total", str(dados["quantidade"]))
        ),
        titulo_secao("DECISÕES"),
        montar_resumo(resumo),
        titulo_secao("REPROVAÇÕES"),
        montar_tabela(
            [
                Coluna(
                    "Motivo de reprovação",
                    3,
                    lambda linha: formatar_rotulo(
                        ROTULOS_MOTIVO_REPROVACAO,
                        linha["motivo"]
                    )
                ),
                Coluna(
                    "Quantidade",
                    2,
                    lambda linha: str(linha["quantidade"]),
                    a_direita=True
                ),
            ],
            dados["motivos_reprovacao"]
        ),
    ]


def texto_situacao_orcamento(linha):
    if linha["esta_vencido"]:
        return ROTULOS_SITUACAO_ORCAMENTO[
            StatusRelatorioOrcamentoEnum.VENCIDO.value
        ]

    return formatar_rotulo(ROTULOS_SITUACAO_ORCAMENTO, linha["status"])


def texto_motivo_reprovacao(linha):
    if not linha["motivo_reprovacao"]:
        return TRACO

    motivo = formatar_rotulo(
        ROTULOS_MOTIVO_REPROVACAO,
        linha["motivo_reprovacao"]
    )

    if linha["descricao_motivo_reprovacao"]:
        return f"{motivo} — {linha['descricao_motivo_reprovacao']}"

    return motivo


def corpo_orcamentos_analitico(dados):
    linhas = dados["orcamentos"]

    if not linhas:
        return []

    colunas = [
        Coluna("Nº", 0.8, lambda linha: str(linha["id"]), a_direita=True),
        Coluna(
            "Cliente",
            2.6,
            lambda linha: linha["cliente_nome"] or TRACO
        ),
        Coluna(
            "Data da proposta",
            2.3,
            lambda linha: formatar_data_hora(linha["concluido_em"])
        ),
        Coluna("Situação", 2, texto_situacao_orcamento),
    ]

    if "valor_total" in linhas[0]:
        colunas.append(
            Coluna(
                "Valor",
                1.7,
                lambda linha: formatar_moeda(linha["valor_total"]),
                a_direita=True
            )
        )

    colunas += [
        Coluna(
            "Decisão",
            1.9,
            lambda linha: formatar_data_hora(linha["decisao_em"])
        ),
        Coluna("Motivo", 2.2, texto_motivo_reprovacao),
    ]

    return [
        Spacer(1, 6),
        montar_tabela(colunas, linhas),
    ]


def gerar_pdf_relatorio_orcamentos(dados):
    corpo = (
        corpo_orcamentos_analitico(dados)
        if dados["modo"] == ModoRelatorioEnum.ANALITICO.value
        else corpo_orcamentos_sintetico(dados)
    )

    return gerar_pdf_relatorio(
        "Relatório de orçamentos",
        dados,
        [
            (
                "Situação",
                formatar_rotulo(
                    ROTULOS_SITUACAO_ORCAMENTO,
                    dados["filtros"]["status"]
                ) if dados["filtros"]["status"] else TODAS
            ),
        ],
        corpo
    )


# Relatório de ordens de serviço por técnico, sem valores

def texto_tecnico(linha):
    return linha["tecnico_responsavel_nome"] or SEM_TECNICO


def corpo_ordens_servico_sintetico(dados):
    if not dados["tecnicos"]:
        return []

    def contagem(campo):
        return lambda linha: str(linha[campo])

    totais = dados["totais"]

    return [
        Spacer(1, 6),
        montar_tabela(
            [
                Coluna("Técnico", 2.7, texto_tecnico),
                Coluna("Concluídas", 1.3, contagem("concluidas"), True),
                Coluna("Em aberto", 1.3, contagem("em_aberto"), True),
                Coluna("Atrasadas", 1.3, contagem("atrasadas"), True),
                Coluna("Canceladas", 1.3, contagem("canceladas"), True),
                Coluna(
                    "Tempo efetivo médio",
                    1.9,
                    lambda linha: formatar_tempo(
                        linha["tempo_efetivo_medio_segundos"]
                    ),
                    True
                ),
            ],
            dados["tecnicos"],
            totais=(
                "Total",
                str(totais["concluidas"]),
                str(totais["em_aberto"]),
                str(totais["atrasadas"]),
                str(totais["canceladas"]),
                formatar_tempo(totais["tempo_efetivo_medio_segundos"]),
            )
        ),
    ]


def corpo_ordens_servico_analitico(dados):
    linhas = dados["ordens_servico"]

    if not linhas:
        return []

    return [
        Spacer(1, 6),
        montar_tabela(
            [
                Coluna("Nº", 0.8, lambda linha: str(linha["id"]), True),
                Coluna(
                    "Orç.",
                    0.9,
                    lambda linha: str(linha["orcamento"]),
                    True
                ),
                Coluna(
                    "Cliente",
                    2.2,
                    lambda linha: linha["cliente_nome"] or TRACO
                ),
                Coluna("Técnico", 2, texto_tecnico),
                Coluna(
                    "Status",
                    1.8,
                    lambda linha: formatar_rotulo(
                        ROTULOS_STATUS_ORDEM_SERVICO,
                        linha["status"]
                    )
                ),
                Coluna(
                    "Criada",
                    1.6,
                    lambda linha: formatar_data_hora(linha["criado_em"])
                ),
                Coluna(
                    "Prevista",
                    1.4,
                    lambda linha: formatar_data(linha["data_prevista"])
                ),
                Coluna(
                    "Concluída",
                    1.6,
                    lambda linha: formatar_data_hora(linha["concluido_em"])
                ),
                Coluna(
                    "Tempo",
                    1.6,
                    lambda linha: formatar_tempo(
                        linha["tempo_efetivo_segundos"]
                    ),
                    True
                ),
                Coluna(
                    "Atrasada",
                    1.4,
                    lambda linha: formatar_sim_nao(linha["atrasada"])
                ),
            ],
            linhas
        ),
    ]


def gerar_pdf_relatorio_ordens_servico(dados):
    corpo = (
        corpo_ordens_servico_analitico(dados)
        if dados["modo"] == ModoRelatorioEnum.ANALITICO.value
        else corpo_ordens_servico_sintetico(dados)
    )

    filtros = dados["filtros"]

    # O técnico do filtro pelo nome atual do colaborador.
    nome_tecnico = None

    if filtros["tecnico"] is not None:
        nome_tecnico = (
            Colaborador.objects
            .filter(pk=filtros["tecnico"])
            .values_list("nome", flat=True)
            .first()
        )

    return gerar_pdf_relatorio(
        "Relatório de ordens de serviço por técnico",
        dados,
        [
            ("Técnico", nome_tecnico or TODOS),
            (
                "Status",
                formatar_rotulo(
                    ROTULOS_STATUS_ORDEM_SERVICO,
                    filtros["status"]
                ) if filtros["status"] else TODOS
            ),
        ],
        corpo
    )


# Relatório de serviços mais orçados

def corpo_servicos_sintetico(dados):
    linhas = dados["servicos"]

    if not linhas:
        return []

    totais = dados["totais"]

    # A posição no ranking, na ordem da resposta: 1º, 2º...
    linhas = [
        {**linha, "posicao": f"{posicao}º"}
        for posicao, linha in enumerate(linhas, start=1)
    ]

    colunas = [
        Coluna("Posição", 1, lambda linha: linha["posicao"]),
        Coluna("Serviço", 4, lambda linha: linha["servico_nome"]),
        Coluna(
            "Itens",
            1.3,
            lambda linha: str(linha["quantidade_itens"]),
            True
        ),
    ]

    texto_totais = ["Total", "", str(totais["quantidade_itens"])]

    if "valor_total" in totais:
        colunas.append(
            Coluna(
                "Valor",
                1.8,
                lambda linha: formatar_moeda(linha["valor_total"]),
                True
            )
        )

        texto_totais.append(formatar_moeda(totais["valor_total"]))

    return [
        Spacer(1, 6),
        montar_tabela(colunas, linhas, totais=texto_totais),
    ]


def corpo_servicos_analitico(dados):
    linhas = dados["itens"]

    if not linhas:
        return []

    colunas = [
        Coluna("Serviço", 2.6, lambda linha: linha["servico_nome"]),
        Coluna("Orç.", 0.9, lambda linha: str(linha["orcamento"]), True),
        Coluna(
            "Cliente",
            2.4,
            lambda linha: linha["cliente_nome"] or TRACO
        ),
        Coluna(
            "Aprovado em",
            1.7,
            lambda linha: formatar_data_hora(linha["decisao_em"])
        ),
        Coluna(
            "Quantidade",
            1.4,
            lambda linha: formatar_quantidade(linha["quantidade"]),
            True
        ),
        Coluna(
            "Unidade",
            1.5,
            lambda linha: formatar_rotulo(
                UNIDADES_MEDIDA_LABEL,
                linha["unidade_medida"]
            )
        ),
    ]

    if "valor" in linhas[0]:
        colunas.append(
            Coluna(
                "Valor",
                1.6,
                lambda linha: formatar_moeda(linha["valor"]),
                True
            )
        )

    return [
        Spacer(1, 6),
        montar_tabela(colunas, linhas),
    ]


def gerar_pdf_relatorio_servicos(dados):
    corpo = (
        corpo_servicos_analitico(dados)
        if dados["modo"] == ModoRelatorioEnum.ANALITICO.value
        else corpo_servicos_sintetico(dados)
    )

    # O serviço do filtro pelo nome atual do catálogo.
    nome_servico = None

    if dados["filtros"]["servico"] is not None:
        nome_servico = (
            Servico.objects
            .filter(pk=dados["filtros"]["servico"])
            .values_list("nome", flat=True)
            .first()
        )

    return gerar_pdf_relatorio(
        "Relatório de serviços mais orçados",
        dados,
        [
            ("Serviço", nome_servico or TODOS),
        ],
        corpo
    )

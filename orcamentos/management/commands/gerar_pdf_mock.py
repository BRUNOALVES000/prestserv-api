from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
)
from django.test import override_settings
from django.utils import timezone

from orcamentos.pdfs import (
    gerar_pdf_orcamento,
)


class ItensRelacionadosMock:
    def __init__(
        self,
        itens
    ):
        self._itens = itens

    def all(
        self
    ):
        return self._itens


class Command(BaseCommand):
    help = (
        "Gera um PDF de orçamento "
        "utilizando dados mockados."
    )

    def add_arguments(
        self,
        parser
    ):
        parser.add_argument(
            "--variantes",
            action="store_true",
            help=(
                "Gera também os PDFs sem o logo, sem os dados "
                "da empresa, com as observações longas e sem as "
                "observações."
            ),
        )

    def handle(
        self,
        *args,
        **options
    ):
        item_1 = SimpleNamespace(
            id=1,

            nome_servico=(
                "Instalação de tomada elétrica"
            ),

            descricao_servico=(
                "Instalação de tomada 20A "
                "com fornecimento de mão "
                "de obra."
            ),

            tipo_preco="FIXO",

            unidade_medida="UNIDADE",

            quantidade=Decimal(
                "3.00"
            ),

            preco_unitario=Decimal(
                "85.00"
            ),

            subtotal=Decimal(
                "255.00"
            ),

            descricao_valor_zero="",
        )

        item_2 = SimpleNamespace(
            id=2,

            nome_servico=(
                "Instalação de eletroduto"
            ),

            descricao_servico=(
                "Instalação de eletroduto para passagem de condutores."
            ),

            tipo_preco="FIXO",

            unidade_medida="METRO",

            quantidade=Decimal(
                "2.50"
            ),

            preco_unitario=Decimal(
                "85.00"
            ),

            subtotal=Decimal(
                "212.50"
            ),

            descricao_valor_zero="",
        )

        item_3 = SimpleNamespace(
            id=3,

            nome_servico=(
                "Falha elétrica"
            ),

            descricao_servico=(
                "Deslocamento, análise das "
                "atividades a serem realizadas "
                "e levantamento de material."
            ),

            descricao_comercial=(
                "Correção de falha identificada "
                "no quadro elétrico, incluindo "
                "reaperto das conexões, "
                "substituição de dois disjuntores "
                "e testes finais dos circuitos."
            ),

            tipo_preco="AVALIACAO",

            unidade_medida=(
                "SERVICO_COMPLETO"
            ),

            quantidade=Decimal(
                "1.00"
            ),

            preco_unitario=Decimal(
                "450.00"
            ),

            subtotal=Decimal(
                "450.00"
            ),

            descricao_valor_zero="",
        )

        item_4 = SimpleNamespace(
            id=4,

            nome_servico=(
                "Inspeção complementar do quadro elétrico"
            ),

            descricao_servico=(
                "Revisão geral do quadro, "
                "organização e reaperto "
                "das conexões."
            ),

            descricao_comercial=(
                "Exemplo de descrição comercial"
            ),

            tipo_preco="AVALIACAO",

            unidade_medida=(
                "SERVICO_COMPLETO"
            ),

            quantidade=Decimal(
                "1.00"
            ),

            preco_unitario=Decimal(
                "0.00"
            ),

            subtotal=Decimal(
                "0.00"
            ),

            descricao_valor_zero=(
                "Serviço incluído sem cobrança adicional neste orçamento"
            ),
        )

        item_5 = SimpleNamespace(
            id=5,

            nome_servico=(
                "Instalação de luminárias"
            ),

            descricao_servico=(
                "Instalação e fixação de luminárias "
                "com conexão ao circuito elétrico existente."
            ),

            tipo_preco="FIXO",

            unidade_medida="UNIDADE",

            quantidade=Decimal(
                "4.00"
            ),

            preco_unitario=Decimal(
                "120.00"
            ),

            subtotal=Decimal(
                "480.00"
            ),

            descricao_valor_zero="",
        )

        item_6 = SimpleNamespace(
            id=6,

            nome_servico=(
                "Passagem de cabos elétricos"
            ),

            descricao_servico=(
                "Passagem de cabos elétricos "
                "em eletrodutos existentes para "
                "alimentação dos novos pontos."
            ),

            tipo_preco="FIXO",

            unidade_medida="METRO",

            quantidade=Decimal(
                "18.75"
            ),

            preco_unitario=Decimal(
                "12.00"
            ),

            subtotal=Decimal(
                "225.00"
            ),

            descricao_valor_zero="",
        )

        item_7 = SimpleNamespace(
            id=7,

            nome_servico=(
                "Substituição de disjuntores"
            ),

            descricao_servico=(
                "Remoção dos disjuntores existentes "
                "e instalação de novos dispositivos "
                "compatíveis com os circuitos."
            ),

            tipo_preco="FIXO",

            unidade_medida="UNIDADE",

            quantidade=Decimal(
                "2.00"
            ),

            preco_unitario=Decimal(
                "95.00"
            ),

            subtotal=Decimal(
                "190.00"
            ),

            descricao_valor_zero="",
        )

        item_8 = SimpleNamespace(
            id=8,

            nome_servico=(
                "Instalação de quadro elétrico auxiliar"
            ),

            descricao_servico=(
                "Instalação de quadro elétrico auxiliar "
                "para distribuição dos novos circuitos "
                "previstos no serviço."
            ),

            descricao_comercial=(
                "Exemplo de descrição comercial"
            ),

            tipo_preco="AVALIACAO",

            unidade_medida=(
                "SERVICO_COMPLETO"
            ),

            quantidade=Decimal(
                "1.00"
            ),

            preco_unitario=Decimal(
                "680.00"
            ),

            subtotal=Decimal(
                "680.00"
            ),

            descricao_valor_zero="",
        )

        item_9 = SimpleNamespace(
            id=9,

            nome_servico=(
                "Instalação de canaleta"
            ),

            descricao_servico=(
                "Instalação de canaleta aparente "
                "para acomodação e proteção "
                "dos condutores elétricos."
            ),

            tipo_preco="FIXO",

            unidade_medida="METRO",

            quantidade=Decimal(
                "6.50"
            ),

            preco_unitario=Decimal(
                "35.00"
            ),

            subtotal=Decimal(
                "227.50"
            ),

            descricao_valor_zero="",
        )

        item_10 = SimpleNamespace(
            id=10,

            nome_servico=(
                "Identificação dos circuitos"
            ),

            descricao_servico=(
                "Identificação e organização dos "
                "circuitos no quadro elétrico "
                "para facilitar futuras manutenções."
            ),

            tipo_preco="FIXO",

            unidade_medida=(
                "SERVICO_COMPLETO"
            ),

            quantidade=Decimal(
                "1.00"
            ),

            preco_unitario=Decimal(
                "180.00"
            ),

            subtotal=Decimal(
                "180.00"
            ),

            descricao_valor_zero="",
        )

        item_11 = SimpleNamespace(
            id=11,

            nome_servico=(
                "Manutenção preventiva da instalação"
            ),

            descricao_servico=(
                "Verificação preventiva das conexões, "
                "terminais e pontos de aquecimento "
                "identificados durante a inspeção."
            ),

            descricao_comercial=(
                "Exemplo de descrição comercial"
            ),

            tipo_preco="AVALIACAO",

            unidade_medida="HORA",

            quantidade=Decimal(
                "3.50"
            ),

            preco_unitario=Decimal(
                "90.00"
            ),

            subtotal=Decimal(
                "315.00"
            ),

            descricao_valor_zero="",
        )

        item_12 = SimpleNamespace(
            id=12,

            nome_servico=(
                "Teste final da instalação elétrica"
            ),

            descricao_servico=(
                "Execução de testes finais de "
                "funcionamento e conferência dos "
                "circuitos após a conclusão dos serviços."
            ),

            tipo_preco="FIXO",

            unidade_medida=(
                "SERVICO_COMPLETO"
            ),

            quantidade=Decimal(
                "1.00"
            ),

            preco_unitario=Decimal(
                "150.00"
            ),

            subtotal=Decimal(
                "150.00"
            ),

            descricao_valor_zero="",
        )

        orcamento = SimpleNamespace(
            id=1000,

            status="A_ENVIAR",

            cliente_nome=(
                "Antônio Carlos Rodrigues "
                "de Almeida"
            ),

            cliente_documento=(
                "12345678901"
            ),

            cliente_telefone=(
                "62991234567"
            ),

            cliente_email=(
                "antonio@example.com"
            ),

            cep_execucao=(
                "76380000"
            ),

            logradouro_execucao=(
                "Rua das Palmeiras"
            ),

            numero_execucao=(
                "150"
            ),

            complemento_execucao=(
                "Casa 2"
            ),

            bairro_execucao=(
                "Centro"
            ),

            cidade_execucao=(
                "Goianésia"
            ),

            estado_execucao=(
                "GO"
            ),

            observacoes=(
                "Os materiais não especificados nesta proposta "
                "serão fornecidos pelo cliente.\n"
                "Pagamento: 50% na aprovação e 50% na conclusão."
            ),

            valor_total=Decimal(
                "3365.00"
            ),

            criado_em=timezone.now(),

            concluido_em=timezone.now(),

            data_validade=(
                timezone.localdate()
                + timedelta(days=10)
            ),

            itens=ItensRelacionadosMock([
                item_1,
                item_2,
                item_3,
                item_4,
                item_5,
                item_6,
                item_7,
                item_8,
                item_9,
                item_10,
                item_11,
                item_12,
            ]),
        )

        self._gravar_pdf(
            orcamento,
            "orcamento_mock.pdf"
        )

        if not options["variantes"]:
            return

        with override_settings(
            EMPRESA_LOGO=None
        ):
            self._gravar_pdf(
                orcamento,
                "orcamento_mock_sem_logo.pdf"
            )

        with override_settings(
            EMPRESA_NOME="",
            EMPRESA_CNPJ="",
            EMPRESA_ENDERECO="",
            EMPRESA_TELEFONE="",
            EMPRESA_EMAIL="",
            EMPRESA_LOGO=None,
        ):
            self._gravar_pdf(
                orcamento,
                "orcamento_mock_sem_empresa.pdf"
            )

        # Observações com mais linhas do que cabem numa página.
        orcamento.observacoes = "\n".join(
            f"Linha {numero:02d}."
            for numero in range(1, 81)
        )

        self._gravar_pdf(
            orcamento,
            "orcamento_mock_observacoes_longas.pdf"
        )

        orcamento.observacoes = ""

        self._gravar_pdf(
            orcamento,
            "orcamento_mock_sem_observacoes.pdf"
        )

    def _gravar_pdf(
        self,
        orcamento,
        nome_arquivo
    ):
        pdf = gerar_pdf_orcamento(
            orcamento
        )

        caminho = (
            Path(settings.BASE_DIR)
            / nome_arquivo
        )

        caminho.write_bytes(
            pdf
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"PDF gerado em: {caminho}"
            )
        )

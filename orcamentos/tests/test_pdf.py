from datetime import time, timedelta, timezone as dt_timezone
from io import BytesIO

from pypdf import PdfReader

from clientes.models import Cliente, EnderecoCliente

from ..models import ItemOrcamento
from .base import (
    OrcamentoAPITestCase,
    hoje,
    instante_local,
    relogio_em,
    url,
)


def ler_paginas(conteudo):
    """Texto de cada página do PDF, na ordem das páginas."""
    return [
        pagina.extract_text()
        for pagina in PdfReader(BytesIO(conteudo)).pages
    ]


def normalizar_espacos(texto):
    """Troca as quebras de linha e os espaços repetidos por um espaço só."""
    return " ".join(texto.split())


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

    def texto_do_pdf(self, orcamento_id):
        resposta = self.como(self.usuario_consulta).get(
            url("orcamentos-pdf", orcamento_id)
        )

        self.assertResposta(resposta, 200)

        return "\n".join(ler_paginas(resposta.content))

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

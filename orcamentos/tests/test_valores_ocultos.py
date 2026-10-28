from decimal import Decimal

from ..models import ItemOrcamento
from ..serializers import OrcamentoDetalheSerializer
from .base import (
    CAMPOS_AVALIACAO_TECNICA,
    CAMPOS_DETALHE,
    CAMPOS_ESCRITA,
    CAMPOS_ITEM,
    CAMPOS_ITEM_AVALIACAO_TECNICA,
    CAMPOS_LISTA,
    OrcamentoAPITestCase,
    criar_colaborador_do_grupo,
    criar_usuario,
    url,
)


CAMPOS_VALOR_ITEM = {"preco_unitario", "subtotal", "descricao_valor_zero"}

# Trechos dos nomes das chaves de valor nas respostas da API: preços,
# subtotais, totais e a justificativa do valor zero.
TRECHOS_CHAVES_DE_VALOR = ("preco", "subtotal", "valor")


def chaves_em_todos_os_niveis(dados):
    if isinstance(dados, dict):
        for chave, valor in dados.items():
            yield chave
            yield from chaves_em_todos_os_niveis(valor)

    elif isinstance(dados, list):
        for valor in dados:
            yield from chaves_em_todos_os_niveis(valor)


class ValoresOcultosTests(OrcamentoAPITestCase):
    """
    Os valores do orçamento só vêm na resposta para quem pode ver os valores.
    O técnico, o gestor e o atendente têm as permissões dos grupos reais.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.tecnico = criar_colaborador_do_grupo("Técnico do Grupo", "TECNICO")
        cls.gestor = criar_colaborador_do_grupo("Gestor do Grupo", "GESTOR")
        cls.atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        )

    def ler(self, usuario, nome, orcamento_id=None):
        resposta = self.como(usuario).get(url(nome, orcamento_id))

        self.assertResposta(resposta, 200)

        return resposta.json()

    def em_avaliacao_com_o_tecnico(self):
        # Um item fixo (2 unidades a R$ 80,00) e um por avaliação.
        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id, avaliador=self.tecnico)
        return orcamento_id

    def item_fixo(self, itens):
        item, = [item for item in itens if item["tipo_preco"] == "FIXO"]
        return item

    def test_tecnico_ve_a_lista_e_o_detalhe_sem_os_valores(self):
        orcamento_id = self.em_avaliacao_com_o_tecnico()

        lista = self.ler(self.tecnico.usuario, "orcamentos-listar-criar")

        self.assertEqual(
            [orcamento["id"] for orcamento in lista],
            [orcamento_id]
        )
        self.assertEqual(set(lista[0]), CAMPOS_LISTA - {"valor_total"})

        detalhe = self.ler(
            self.tecnico.usuario,
            "orcamentos-detalhar-atualizar-rascunho",
            orcamento_id
        )

        self.assertEqual(set(detalhe), CAMPOS_DETALHE - {"valor_total"})
        self.assertEqual(len(detalhe["itens"]), 2)

        for item in detalhe["itens"]:
            self.assertEqual(set(item), CAMPOS_ITEM - CAMPOS_VALOR_ITEM)

        # Serviço, quantidade e unidade do item fixo continuam visíveis. O
        # preço está gravado no item, mas não vem na resposta.
        item = self.item_fixo(detalhe["itens"])
        self.assertEqual(item["servico"], self.servico_fixo.id)
        self.assertEqual(item["nome_servico"], "Instalação de tomada")
        self.assertEqual(item["quantidade"], "2.00")
        self.assertEqual(item["unidade_medida"], "UNIDADE")
        self.assertEqual(
            ItemOrcamento.objects.get(pk=item["id"]).preco_unitario,
            Decimal("80.00")
        )

    def test_gestor_atendente_e_superusuario_veem_os_valores(self):
        em_avaliacao = self.em_avaliacao_com_o_tecnico()

        # Três unidades a R$ 80,00.
        a_enviar = self.criar_a_enviar()

        for usuario in (
            self.gestor.usuario,
            self.atendente.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                lista = {
                    orcamento["id"]: orcamento
                    for orcamento in self.ler(usuario, "orcamentos-listar-criar")
                }

                for orcamento in lista.values():
                    self.assertEqual(set(orcamento), CAMPOS_LISTA)

                self.assertIsNone(lista[em_avaliacao]["valor_total"])
                self.assertEqual(lista[a_enviar]["valor_total"], "240.00")

                detalhe = self.ler(
                    usuario,
                    "orcamentos-detalhar-atualizar-rascunho",
                    em_avaliacao
                )

                self.assertEqual(set(detalhe), CAMPOS_DETALHE)

                for item in detalhe["itens"]:
                    self.assertEqual(set(item), CAMPOS_ITEM)

                item = self.item_fixo(detalhe["itens"])
                self.assertEqual(item["preco_unitario"], "80.00")
                self.assertEqual(item["subtotal"], "160.00")
                self.assertEqual(item["descricao_valor_zero"], "")

                detalhe = self.ler(
                    usuario,
                    "orcamentos-detalhar-atualizar-rascunho",
                    a_enviar
                )

                self.assertEqual(detalhe["valor_total"], "240.00")

    def test_cadastro_e_edicao_do_rascunho_respondem_com_o_total_so_com_a_permissao(self):
        # Cadastra, edita e vê todos os orçamentos, mas não vê os valores.
        sem_valores = criar_usuario(
            "sem.valores@prestserv.test",
            permissoes=[
                "add_orcamento",
                "change_orcamento",
                "ver_todos_orcamentos",
            ],
            ver_todos=False,
        )

        for situacao, quem_cadastra, quem_edita, campos in (
            (
                "sem a permissão",
                sem_valores,
                sem_valores,
                CAMPOS_ESCRITA - {"valor_total"},
            ),
            (
                "com a permissão",
                self.usuario_criacao,
                self.usuario_edicao,
                CAMPOS_ESCRITA,
            ),
        ):
            with self.subTest(situacao):
                # Completo e só com item fixo: avança direto para A_ENVIAR,
                # com o total calculado.
                cadastro = self.como(quem_cadastra).post(
                    url("orcamentos-listar-criar"),
                    {
                        "cliente": self.cliente.id,
                        "endereco_cliente": self.endereco.id,
                        "itens": [
                            {"servico": self.servico_fixo.id, "quantidade": "3"}
                        ],
                    },
                    format="json"
                )

                self.assertResposta(cadastro, 201)
                self.assertEqual(cadastro.json()["status"], "A_ENVIAR")
                self.assertEqual(set(cadastro.json()), campos)
                self.assertEqual(
                    self.recarregar(cadastro.json()["id"]).valor_total,
                    Decimal("240.00")
                )

                # O rascunho sem endereço, completado pela edição.
                rascunho_id = self.criar_rascunho(
                    itens=[{"servico": self.servico_fixo.id, "quantidade": "3"}]
                )

                edicao = self.como(quem_edita).patch(
                    url("orcamentos-detalhar-atualizar-rascunho", rascunho_id),
                    {"endereco_cliente": self.endereco.id},
                    format="json"
                )

                self.assertResposta(edicao, 200)
                self.assertEqual(edicao.json()["status"], "A_ENVIAR")
                self.assertEqual(set(edicao.json()), campos)
                self.assertEqual(
                    self.recarregar(rascunho_id).valor_total,
                    Decimal("240.00")
                )

    def test_historico_lido_pelo_tecnico_avaliador_nao_tem_valores(self):
        # Passa por todos os registros possíveis antes da conclusão da
        # avaliação. Primeiro, o rascunho com um item fixo e um por
        # avaliação, sem o endereço.
        orcamento_id = self.criar_rascunho(itens=[
            {"servico": self.servico_fixo.id, "quantidade": "2"},
            {"servico": self.servico_avaliacao.id},
        ])

        # Completado pela edição, avança para a definição técnica.
        resposta = self.como(self.usuario_edicao).patch(
            url("orcamentos-detalhar-atualizar-rascunho", orcamento_id),
            {"endereco_cliente": self.endereco.id},
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "DEFINICAO_TECNICA")

        # A definição técnica com o Carlos e a reatribuição para o técnico.
        self.concluir_definicao(orcamento_id)
        data_avaliacao = self.recarregar(orcamento_id).data_avaliacao

        resposta = self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": self.tecnico.id,
                "motivo": "O Carlos está de férias.",
            },
            format="json"
        )

        self.assertResposta(resposta, 200)

        historico = self.ler(
            self.tecnico.usuario,
            "orcamentos-historico",
            orcamento_id
        )

        self.assertEqual(
            [(registro["acao"], registro["dados"]) for registro in historico],
            [
                ("CRIACAO", {}),
                ("AVANCO", {}),
                ("AVANCO", {}),
                (
                    "REATRIBUICAO_AVALIADOR",
                    {
                        "avaliador_anterior": self.colaborador_tecnico.id,
                        "avaliador_novo": self.tecnico.id,
                        "data_anterior": data_avaliacao.isoformat(),
                        "data_nova": data_avaliacao.isoformat(),
                    },
                ),
            ]
        )

        # Nenhuma chave de valor, em nenhum nível da resposta.
        self.assertEqual(
            [
                chave
                for chave in chaves_em_todos_os_niveis(historico)
                if any(trecho in chave for trecho in TRECHOS_CHAVES_DE_VALOR)
            ],
            []
        )

        # O histórico não guarda os itens: o técnico os vê pelo detalhe e
        # pela tela da avaliação, com serviço, quantidade e unidade, sem os
        # valores.
        detalhe = self.ler(
            self.tecnico.usuario,
            "orcamentos-detalhar-atualizar-rascunho",
            orcamento_id
        )
        avaliacao = self.ler(
            self.tecnico.usuario,
            "orcamentos-avaliacao-tecnica",
            orcamento_id
        )

        self.assertEqual(set(detalhe), CAMPOS_DETALHE - {"valor_total"})
        self.assertEqual(set(avaliacao), CAMPOS_AVALIACAO_TECNICA)

        for tela, itens, campos in (
            ("detalhe", detalhe["itens"], CAMPOS_ITEM - CAMPOS_VALOR_ITEM),
            (
                "avaliação técnica",
                avaliacao["itens"],
                CAMPOS_ITEM_AVALIACAO_TECNICA,
            ),
        ):
            with self.subTest(tela):
                for item in itens:
                    self.assertEqual(set(item), campos)

                item = self.item_fixo(itens)

                self.assertEqual(
                    (
                        item["servico"],
                        item["quantidade"],
                        item["unidade_medida"],
                    ),
                    (self.servico_fixo.id, "2.00", "UNIDADE")
                )

    def test_sem_requisicao_no_contexto_os_valores_ficam_de_fora(self):
        # Em A_ENVIAR, o total e os preços estão gravados.
        orcamento = self.recarregar(self.criar_a_enviar())

        dados = OrcamentoDetalheSerializer(orcamento).data

        self.assertEqual(set(dados), CAMPOS_DETALHE - {"valor_total"})

        for item in dados["itens"]:
            self.assertEqual(set(item), CAMPOS_ITEM - CAMPOS_VALOR_ITEM)

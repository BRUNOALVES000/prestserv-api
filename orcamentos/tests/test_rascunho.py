from datetime import time, timedelta
from decimal import Decimal

from clientes.models import Cliente, EnderecoCliente
from ordens_servico.models import OrdemServico
from servicos.models import Servico

from ..models import ItemOrcamento, Orcamento
from .base import (
    CAMPOS_DETALHE,
    CAMPOS_ESCRITA,
    CAMPOS_LISTA,
    OrcamentoAPITestCase,
    criar_cliente,
    hoje,
    instante_local,
    relogio_em,
    url,
)


class CriarOrcamentoTests(OrcamentoAPITestCase):
    def criar(self, dados):
        return self.como(self.usuario_criacao).post(
            url("orcamentos-listar-criar"),
            dados,
            format="json"
        )

    def test_incompleto_com_motivo_fica_em_rascunho(self):
        resposta = self.criar({
            "cliente": self.cliente.id,
            "motivo_rascunho": "PESQUISA",
            "observacoes": "Cliente pediu visita pela manhã",
        })

        self.assertResposta(resposta, 201)
        corpo = resposta.json()
        self.assertEqual(set(corpo), CAMPOS_ESCRITA)
        self.assertEqual(corpo["cliente"], self.cliente.id)
        self.assertEqual(corpo["status"], "RASCUNHO")
        self.assertEqual(corpo["motivo_rascunho"], "PESQUISA")
        self.assertEqual(corpo["descricao_motivo_rascunho"], "")
        self.assertEqual(
            corpo["observacoes"],
            "Cliente pediu visita pela manhã"
        )
        self.assertIsNone(corpo["valor_total"])
        self.assertIsNone(corpo["concluido_em"])
        self.assertIsNone(corpo["data_validade"])
        self.assertTrue(corpo["criado_em"].endswith("-03:00"))

        orcamento = self.recarregar(corpo["id"])
        self.assertEqual(orcamento.criado_por, self.usuario_criacao)
        self.assertIsNone(orcamento.endereco_cliente)
        self.assertEqual(orcamento.cliente_nome, "")

    def test_incompleto_sem_motivo_e_recusado(self):
        resposta = self.criar({"cliente": self.cliente.id})

        self.assertResposta(resposta, 400, {
            "motivo_rascunho": [
                "Informe o motivo para o orçamento "
                "permanecer como rascunho."
            ]
        })
        self.assertFalse(Orcamento.objects.exists())

    def test_motivo_outro_sem_descricao_e_recusado(self):
        resposta = self.criar({
            "cliente": self.cliente.id,
            "motivo_rascunho": "OUTRO",
            "descricao_motivo_rascunho": "   ",
        })

        self.assertResposta(resposta, 400, {
            "descricao_motivo_rascunho": [
                "A descrição é obrigatória quando o motivo for Outro."
            ]
        })
        self.assertFalse(Orcamento.objects.exists())

    def test_completo_so_fixo_vai_para_a_enviar(self):
        resposta = self.criar({
            "cliente": self.cliente.id,
            "endereco_cliente": self.endereco.id,
            "motivo_rascunho": "OUTRO",
            "descricao_motivo_rascunho": "Aguardando o cliente",
            "itens": [
                {"servico": self.servico_fixo.id, "quantidade": "3"},
            ],
        })

        self.assertResposta(resposta, 201)
        corpo = resposta.json()
        self.assertEqual(set(corpo), CAMPOS_ESCRITA)
        self.assertEqual(corpo["status"], "A_ENVIAR")
        self.assertEqual(corpo["valor_total"], "240.00")
        self.assertEqual(corpo["motivo_rascunho"], "")
        self.assertEqual(corpo["descricao_motivo_rascunho"], "")
        self.assertIsNotNone(corpo["concluido_em"])
        self.assertEqual(
            corpo["data_validade"],
            (hoje() + timedelta(days=10)).isoformat()
        )

        orcamento_id = corpo["id"]
        detalhe = self.detalhe(orcamento_id)
        self.assertIsNone(detalhe["cliente_resumo"])
        self.assertIsNone(detalhe["endereco_resumo"])
        self.assertEqual(detalhe["cliente_nome"], "João da Silva")
        self.assertEqual(detalhe["cliente_documento"], self.cliente.documento)
        self.assertEqual(detalhe["cliente_telefone"], "62999990000")
        self.assertEqual(detalhe["cliente_email"], "joao@exemplo.com")
        self.assertEqual(detalhe["cep_execucao"], "76380000")
        self.assertEqual(detalhe["logradouro_execucao"], "Rua 1")
        self.assertEqual(detalhe["numero_execucao"], "100")
        self.assertEqual(detalhe["complemento_execucao"], "Casa")
        self.assertEqual(detalhe["bairro_execucao"], "Centro")
        self.assertEqual(detalhe["cidade_execucao"], "Goianésia")
        self.assertEqual(detalhe["estado_execucao"], "GO")
        self.assertEqual(detalhe["itens"], [
            {
                "id": self.item_id(orcamento_id, self.servico_fixo),
                "servico": self.servico_fixo.id,
                "nome_servico": "Instalação de tomada",
                "descricao_servico": "Tomada 10A",
                "descricao_comercial": "",
                "tipo_preco": "FIXO",
                "unidade_medida": "UNIDADE",
                "quantidade": "3.00",
                "preco_unitario": "80.00",
                "parecer_tecnico": "",
                "descricao_valor_zero": "",
                "subtotal": "240.00",
            }
        ])

    def test_completo_com_avaliacao_vai_para_definicao_tecnica(self):
        resposta = self.criar({
            "cliente": self.cliente.id,
            "endereco_cliente": self.endereco.id,
            "itens": [
                {"servico": self.servico_fixo.id, "quantidade": "2"},
                {"servico": self.servico_avaliacao.id},
            ],
        })

        self.assertResposta(resposta, 201)
        corpo = resposta.json()
        self.assertEqual(corpo["status"], "DEFINICAO_TECNICA")
        self.assertIsNone(corpo["valor_total"])
        self.assertIsNone(corpo["concluido_em"])
        self.assertIsNone(corpo["data_validade"])

        orcamento_id = corpo["id"]
        detalhe = self.detalhe(orcamento_id)
        self.assertEqual(detalhe["cliente_nome"], "João da Silva")
        self.assertEqual(detalhe["logradouro_execucao"], "Rua 1")
        self.assertEqual(detalhe["itens"][1], {
            "id": self.item_id(orcamento_id, self.servico_avaliacao),
            "servico": self.servico_avaliacao.id,
            "nome_servico": "Revisão do quadro",
            "descricao_servico": "Revisão completa do quadro de distribuição",
            "descricao_comercial": "",
            "tipo_preco": "AVALIACAO",
            "unidade_medida": None,
            "quantidade": None,
            "preco_unitario": None,
            "parecer_tecnico": "",
            "descricao_valor_zero": "",
            "subtotal": None,
        })

    def test_cliente_inativo_e_recusado(self):
        cliente_inativo, endereco = criar_cliente(
            "Cliente Inativo", ativo=False
        )

        resposta = self.criar({
            "cliente": cliente_inativo.id,
            "endereco_cliente": endereco.id,
            "itens": [
                {"servico": self.servico_fixo.id, "quantidade": "1"},
            ],
        })

        self.assertResposta(resposta, 400, {
            "cliente": [
                f'Pk inválido "{cliente_inativo.id}" - objeto não existe.'
            ]
        })
        self.assertFalse(Orcamento.objects.exists())

    def test_endereco_invalido_e_recusado(self):
        casos = [
            (
                "de outro cliente",
                {
                    "cliente": self.cliente.id,
                    "endereco_cliente": self.endereco_outro_cliente.id,
                },
                "O endereço selecionado não pertence ao cliente informado.",
            ),
            (
                "sem cliente",
                {"endereco_cliente": self.endereco.id},
                "Selecione um cliente antes de selecionar o endereço.",
            ),
        ]

        for descricao, dados, mensagem in casos:
            with self.subTest(descricao):
                resposta = self.criar({
                    **dados,
                    "motivo_rascunho": "PESQUISA",
                })

                self.assertResposta(resposta, 400, {
                    "endereco_cliente": [mensagem]
                })

        self.assertFalse(Orcamento.objects.exists())

    def test_servico_duplicado_e_recusado(self):
        resposta = self.criar({
            "cliente": self.cliente.id,
            "endereco_cliente": self.endereco.id,
            "itens": [
                {"servico": self.servico_fixo.id, "quantidade": "1"},
                {"servico": self.servico_fixo.id, "quantidade": "2"},
            ],
        })

        self.assertResposta(resposta, 400, {
            "itens": [
                "Um mesmo serviço não pode aparecer "
                "mais de uma vez no orçamento."
            ]
        })
        self.assertFalse(Orcamento.objects.exists())

    def test_itens_invalidos_sao_recusados(self):
        casos = [
            (
                "FIXO sem quantidade",
                {"servico": self.servico_fixo.id},
                {"quantidade": [
                    "A quantidade é obrigatória para serviços de preço fixo."
                ]},
            ),
            (
                "UNIDADE com quantidade fracionada",
                {"servico": self.servico_fixo.id, "quantidade": "1.5"},
                {"quantidade": [
                    "O serviço Instalação de tomada é medido por Unidade "
                    "e deve possuir quantidade inteira."
                ]},
            ),
            (
                "AVALIACAO com quantidade",
                {"servico": self.servico_avaliacao.id, "quantidade": "1"},
                {"quantidade": [
                    "A quantidade de um serviço sob avaliação será "
                    "definida posteriormente."
                ]},
            ),
            (
                "serviço inativo",
                {"servico": self.servico_inativo.id, "quantidade": "1"},
                {"servico": [
                    f'Pk inválido "{self.servico_inativo.id}" '
                    "- objeto não existe."
                ]},
            ),
        ]

        for descricao, item, erro in casos:
            with self.subTest(descricao):
                resposta = self.criar({
                    "cliente": self.cliente.id,
                    "endereco_cliente": self.endereco.id,
                    "itens": [item],
                })

                self.assertResposta(resposta, 400, {"itens": [erro]})

        self.assertFalse(Orcamento.objects.exists())

    def test_total_acima_do_limite_e_recusado_sem_gravar(self):
        # O total não pode passar de R$ 99.999.999,99: cada subtotal cabe
        # no limite, mas a soma não.
        servicos = [
            Servico.objects.create(
                nome=f"Obra grande {numero}",
                tipo_preco="FIXO",
                preco=Decimal("9000000.00"),
                unidade_medida="METRO",
            )
            for numero in (1, 2)
        ]

        resposta = self.criar({
            "cliente": self.cliente.id,
            "endereco_cliente": self.endereco.id,
            "itens": [
                {"servico": servico.id, "quantidade": "10"}
                for servico in servicos
            ],
        })

        # Erro levantado no create(): o valor vem como string.
        self.assertResposta(resposta, 400, {
            "itens": (
                "O valor total do orçamento ultrapassa o limite "
                "permitido de R$ 99.999.999,99."
            )
        })
        self.assertFalse(Orcamento.objects.exists())
        self.assertFalse(ItemOrcamento.objects.exists())


class EditarRascunhoTests(OrcamentoAPITestCase):
    def editar(self, orcamento_id, dados):
        return self.como(self.usuario_edicao).patch(
            url("orcamentos-detalhar-atualizar-rascunho", orcamento_id),
            dados,
            format="json"
        )

    def test_completar_rascunho_avanca(self):
        casos = [
            (
                "só FIXO",
                [{"servico": self.servico_fixo.id, "quantidade": "2"}],
                "A_ENVIAR",
                "160.00",
            ),
            (
                "com AVALIACAO",
                [
                    {"servico": self.servico_fixo.id, "quantidade": "2"},
                    {"servico": self.servico_avaliacao.id},
                ],
                "DEFINICAO_TECNICA",
                None,
            ),
        ]

        for descricao, itens, status, valor_total in casos:
            with self.subTest(descricao):
                orcamento_id = self.criar_rascunho()

                resposta = self.editar(orcamento_id, {
                    "endereco_cliente": self.endereco.id,
                    "itens": itens,
                })

                self.assertResposta(resposta, 200)
                corpo = resposta.json()
                self.assertEqual(set(corpo), CAMPOS_ESCRITA)
                self.assertEqual(corpo["status"], status)
                self.assertEqual(corpo["valor_total"], valor_total)
                self.assertEqual(corpo["motivo_rascunho"], "")

                orcamento = self.recarregar(orcamento_id)
                self.assertEqual(orcamento.cliente_nome, "João da Silva")
                self.assertEqual(orcamento.cep_execucao, "76380000")

    def test_avanco_com_endereco_sem_complemento_grava_o_complemento_vazio(
        self
    ):
        endereco_sem_complemento = EnderecoCliente.objects.create(
            cliente=self.cliente,
            cep="76380000",
            logradouro="Rua 32",
            numero="412",
            bairro="Setor Sul",
            cidade="Goianésia",
            estado="GO",
        )
        orcamento_id = self.criar_rascunho(
            endereco_cliente=endereco_sem_complemento.id
        )

        # No rascunho, o resumo lê o endereço ao vivo, com o complemento nulo.
        self.assertIsNone(
            self.detalhe(orcamento_id)["endereco_resumo"]["complemento"]
        )

        resposta = self.editar(orcamento_id, {
            "endereco_cliente": endereco_sem_complemento.id,
            "itens": [{"servico": self.servico_fixo.id, "quantidade": "2"}],
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")
        self.assertEqual(
            self.recarregar(orcamento_id).complemento_execucao,
            ""
        )
        self.assertEqual(
            self.detalhe(orcamento_id)["complemento_execucao"],
            ""
        )

    def test_continua_incompleto_usa_o_motivo_salvo(self):
        orcamento_id = self.criar_rascunho()

        resposta = self.editar(orcamento_id, {"observacoes": "Novo"})

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "RASCUNHO")
        self.assertEqual(resposta.json()["motivo_rascunho"], "PESQUISA")
        self.assertEqual(resposta.json()["observacoes"], "Novo")

        resposta = self.editar(orcamento_id, {"motivo_rascunho": ""})

        self.assertResposta(resposta, 400, {
            "motivo_rascunho": [
                "Informe o motivo para o orçamento "
                "permanecer como rascunho."
            ]
        })
        self.assertEqual(
            self.recarregar(orcamento_id).motivo_rascunho,
            "PESQUISA"
        )

    def test_trocar_cliente_limpa_o_endereco(self):
        orcamento_id = self.criar_rascunho(
            endereco_cliente=self.endereco.id
        )
        self.assertEqual(
            self.recarregar(orcamento_id).endereco_cliente,
            self.endereco
        )

        resposta = self.editar(orcamento_id, {
            "cliente": self.outro_cliente.id,
        })

        self.assertResposta(resposta, 200)
        orcamento = self.recarregar(orcamento_id)
        self.assertEqual(orcamento.status, "RASCUNHO")
        self.assertEqual(orcamento.cliente, self.outro_cliente)
        self.assertIsNone(orcamento.endereco_cliente)

    def test_itens_substituem_a_composicao(self):
        orcamento_id = self.criar_rascunho(itens=[
            {"servico": self.servico_fixo.id, "quantidade": "1"},
            {"servico": self.servico_avaliacao.id},
        ])
        item_fixo_id = self.item_id(orcamento_id, self.servico_fixo)

        resposta = self.editar(orcamento_id, {
            "itens": [
                {"id": item_fixo_id, "quantidade": "5"},
                {"servico": self.servico_fixo_metro.id, "quantidade": "2.5"},
            ],
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "RASCUNHO")
        itens = {
            item.servico_id: item
            for item in ItemOrcamento.objects.filter(
                orcamento_id=orcamento_id
            )
        }
        self.assertEqual(
            set(itens),
            {self.servico_fixo.id, self.servico_fixo_metro.id}
        )
        self.assertEqual(itens[self.servico_fixo.id].id, item_fixo_id)
        self.assertEqual(
            itens[self.servico_fixo.id].quantidade,
            Decimal("5.00")
        )
        self.assertEqual(
            itens[self.servico_fixo_metro.id].quantidade,
            Decimal("2.50")
        )
        self.assertEqual(
            itens[self.servico_fixo_metro.id].preco_unitario,
            Decimal("12.50")
        )

    def test_erros_de_composicao_sao_recusados(self):
        orcamento_id = self.criar_rascunho(itens=[
            {"servico": self.servico_fixo.id, "quantidade": "1"},
        ])
        item_id = self.item_id(orcamento_id, self.servico_fixo)

        outro_orcamento_id = self.criar_rascunho(itens=[
            {"servico": self.servico_fixo.id, "quantidade": "1"},
        ])
        item_de_outro_orcamento = self.item_id(
            outro_orcamento_id,
            self.servico_fixo
        )

        casos = [
            (
                "item de outro orçamento",
                [{"id": item_de_outro_orcamento}],
                [
                    f"O item {item_de_outro_orcamento} não pertence "
                    "a este orçamento."
                ],
            ),
            (
                "item repetido",
                [{"id": item_id}, {"id": item_id}],
                [f"O item {item_id} foi informado mais de uma vez."],
            ),
            (
                "serviço duplicado",
                [
                    {"id": item_id},
                    {"servico": self.servico_fixo.id, "quantidade": "1"},
                ],
                [
                    "Um mesmo serviço não pode aparecer "
                    "mais de uma vez no orçamento."
                ],
            ),
            (
                "id e serviço juntos",
                [{"id": item_id, "servico": self.servico_fixo.id}],
                [{"non_field_errors": [
                    "Para um item existente, informe apenas o id. "
                    "Para um novo item, informe o serviço."
                ]}],
            ),
        ]

        for descricao, itens, erro in casos:
            with self.subTest(descricao):
                resposta = self.editar(orcamento_id, {"itens": itens})

                self.assertResposta(resposta, 400, {"itens": erro})
                self.assertEqual(
                    list(
                        ItemOrcamento.objects
                        .filter(orcamento_id=orcamento_id)
                        .values_list("id", flat=True)
                    ),
                    [item_id]
                )

    def test_fora_de_rascunho_e_recusado(self):
        orcamento_id = self.criar_a_enviar()

        resposta = self.editar(orcamento_id, {"observacoes": "Alterado"})

        self.assertResposta(resposta, 400, {
            "non_field_errors": [
                "Somente orçamentos em rascunho podem ser "
                "alterados por esta operação."
            ]
        })
        self.assertEqual(self.recarregar(orcamento_id).observacoes, "")

    def test_completar_com_cliente_inativo_e_recusado(self):
        orcamento_id = self.criar_rascunho()
        self.desativar_cliente()

        resposta = self.editar(orcamento_id, {
            "endereco_cliente": self.endereco.id,
            "itens": [
                {"servico": self.servico_fixo.id, "quantidade": "1"},
            ],
        })

        self.assertResposta(resposta, 400, {
            "cliente": [
                "O cliente deve estar ativo para o orçamento avançar."
            ]
        })
        orcamento = self.recarregar(orcamento_id)
        self.assertEqual(orcamento.status, "RASCUNHO")
        self.assertIsNone(orcamento.endereco_cliente)
        self.assertFalse(orcamento.itens.exists())


class ListarOrcamentosTests(OrcamentoAPITestCase):
    def test_campos_ordem_e_tipo_do_orcamento(self):
        inicio = instante_local(hoje(), time(8, 0))

        with relogio_em(inicio):
            rascunho_id = self.criar_rascunho()

        with relogio_em(inicio + timedelta(hours=1)):
            so_fixo_id = self.criar_a_enviar()

        with relogio_em(inicio + timedelta(hours=2)):
            misto_id = self.criar_em_definicao_tecnica()

        with relogio_em(inicio + timedelta(hours=3)):
            so_avaliacao_id = self.criar_orcamento([
                {"servico": self.servico_avaliacao.id},
            ])

        self.concluir_definicao(misto_id)

        corpo = self.listar()

        self.assertEqual(
            [orcamento["id"] for orcamento in corpo],
            [so_avaliacao_id, misto_id, so_fixo_id, rascunho_id]
        )

        for orcamento in corpo:
            self.assertEqual(set(orcamento), CAMPOS_LISTA)

        por_id = {orcamento["id"]: orcamento for orcamento in corpo}
        self.assertEqual(
            {
                orcamento_id: orcamento["tipo_orcamento"]
                for orcamento_id, orcamento in por_id.items()
            },
            {
                rascunho_id: "",
                so_fixo_id: "FIXO",
                misto_id: "FIXO/AVALIACAO",
                so_avaliacao_id: "AVALIACAO",
            }
        )
        self.assertEqual(por_id[so_fixo_id]["valor_total"], "240.00")
        self.assertIsNotNone(por_id[so_fixo_id]["concluido_em"])
        self.assertFalse(por_id[so_fixo_id]["esta_vencido"])
        self.assertEqual(
            por_id[misto_id]["avaliador_responsavel"],
            self.colaborador_tecnico.id
        )
        self.assertEqual(por_id[misto_id]["status"], "AVALIACAO_TECNICA")
        self.assertIsNone(por_id[rascunho_id]["avaliador_responsavel"])
        self.assertIsNone(por_id[rascunho_id]["valor_total"])

    def test_cliente_nome_ao_vivo_em_rascunho_e_do_snapshot_depois(self):
        rascunho_id = self.criar_rascunho()
        a_enviar_id = self.criar_a_enviar()

        Cliente.objects.filter(pk=self.cliente.pk).update(
            nome="João Renomeado"
        )

        por_id = {orcamento["id"]: orcamento for orcamento in self.listar()}
        self.assertEqual(por_id[rascunho_id]["cliente_nome"], "João Renomeado")
        self.assertEqual(por_id[a_enviar_id]["cliente_nome"], "João da Silva")


class DetalharOrcamentoTests(OrcamentoAPITestCase):
    def test_rascunho_traz_resumos_ao_vivo(self):
        orcamento_id = self.criar_rascunho(
            endereco_cliente=self.endereco.id
        )

        detalhe = self.detalhe(orcamento_id)

        self.assertEqual(set(detalhe), CAMPOS_DETALHE)
        self.assertEqual(detalhe["status"], "RASCUNHO")
        self.assertEqual(detalhe["criado_por"], self.usuario_criacao.id)
        self.assertEqual(detalhe["endereco_cliente"], self.endereco.id)
        self.assertEqual(detalhe["cliente_resumo"], {
            "id": self.cliente.id,
            "nome": "João da Silva",
            "telefone": "62999990000",
        })
        self.assertEqual(detalhe["endereco_resumo"], {
            "id": self.endereco.id,
            "cep": "76380000",
            "logradouro": "Rua 1",
            "numero": "100",
            "complemento": "Casa",
            "bairro": "Centro",
            "cidade": "Goianésia",
            "estado": "GO",
        })
        self.assertEqual(detalhe["cliente_nome"], "")
        self.assertEqual(detalhe["cep_execucao"], "")
        self.assertEqual(detalhe["itens"], [])
        self.assertEqual(detalhe["quantidade_reatribuicoes_avaliador"], 0)
        self.assertFalse(detalhe["esta_vencido"])

        for campo in (
            "avaliador_responsavel",
            "avaliador_responsavel_nome",
            "avaliacao_realizada_por_nome",
            "valor_total",
            "enviado_em",
            "enviado_por",
            "enviado_por_nome",
            "decisao_em",
            "decisao_registrada_por_nome",
        ):
            self.assertIsNone(detalhe[campo], campo)

        for campo in ("forma_envio", "email_envio", "motivo_reprovacao"):
            self.assertEqual(detalhe[campo], "", campo)

    def test_snapshot_nao_muda_depois_do_avanco(self):
        orcamento_id = self.criar_a_enviar()

        Cliente.objects.filter(pk=self.cliente.pk).update(
            nome="João Renomeado",
            telefone="62911112222",
            email="novo@exemplo.com",
        )
        EnderecoCliente.objects.filter(pk=self.endereco.pk).update(
            logradouro="Avenida Nova",
            cep="76380999",
        )

        detalhe = self.detalhe(orcamento_id)

        self.assertIsNone(detalhe["cliente_resumo"])
        self.assertIsNone(detalhe["endereco_resumo"])
        self.assertEqual(detalhe["cliente_nome"], "João da Silva")
        self.assertEqual(detalhe["cliente_telefone"], "62999990000")
        self.assertEqual(detalhe["cliente_email"], "joao@exemplo.com")
        self.assertEqual(detalhe["logradouro_execucao"], "Rua 1")
        self.assertEqual(detalhe["cep_execucao"], "76380000")

    def test_ordem_servico_so_no_aprovado(self):
        rascunho_id = self.criar_rascunho()
        a_enviar_id = self.criar_a_enviar()
        reprovado_id = self.criar_aguardando_aprovacao()
        self.reprovar(reprovado_id)
        aprovado_id = self.criar_aguardando_aprovacao()
        self.aprovar(aprovado_id)

        casos = [
            ("rascunho", rascunho_id, None),
            ("a enviar", a_enviar_id, None),
            ("reprovado", reprovado_id, None),
            (
                "aprovado",
                aprovado_id,
                OrdemServico.objects.get(orcamento_id=aprovado_id).id,
            ),
        ]

        for descricao, orcamento_id, ordem_servico in casos:
            with self.subTest(descricao):
                self.assertEqual(
                    self.detalhe(orcamento_id)["ordem_servico"],
                    ordem_servico
                )

    def test_aprovado_sem_ordem_servico_traz_nulo(self):
        # Como os orçamentos aprovados antes da criação automática da OS.
        orcamento_id = self.criar_aguardando_aprovacao()
        self.aprovar(orcamento_id)
        OrdemServico.objects.filter(orcamento_id=orcamento_id).delete()

        detalhe = self.detalhe(orcamento_id)

        self.assertEqual(detalhe["status"], "APROVADO")
        self.assertIsNone(detalhe["ordem_servico"])

from datetime import timedelta

from ordens_servico.models import OrdemServico

from .base import (
    CAMPOS_DETALHE,
    OrcamentoAPITestCase,
    hoje,
    url,
)


CAMPOS_DATA_HORA = (
    "criado_em",
    "concluido_em",
    "avaliacao_concluida_em",
    "enviado_em",
    "decisao_em",
)


class FluxoCompletoTests(OrcamentoAPITestCase):
    """Detalhe final comparado campo a campo, ao fim de cada caminho."""

    def detalhe_sem_datas_horas(self, orcamento_id):
        detalhe = self.detalhe(orcamento_id)
        self.assertEqual(set(detalhe), CAMPOS_DETALHE)

        for campo in CAMPOS_DATA_HORA:
            valor = detalhe.pop(campo)

            if valor is not None:
                self.assertTrue(valor.endswith("-03:00"), campo)

        return detalhe

    def campos_cliente_e_endereco(self):
        return {
            "cliente": self.cliente.id,
            "cliente_resumo": None,
            "endereco_cliente": self.endereco.id,
            "endereco_resumo": None,
            "cliente_nome": "João da Silva",
            "cliente_documento": self.cliente.documento,
            "cliente_telefone": "62999990000",
            "cliente_email": "joao@exemplo.com",
            "cep_execucao": "76380000",
            "logradouro_execucao": "Rua 1",
            "numero_execucao": "100",
            "complemento_execucao": "Casa",
            "bairro_execucao": "Centro",
            "cidade_execucao": "Goianésia",
            "estado_execucao": "GO",
        }

    def item_fixo_esperado(self, orcamento_id, quantidade, subtotal):
        return {
            "id": self.item_id(orcamento_id, self.servico_fixo),
            "servico": self.servico_fixo.id,
            "nome_servico": "Instalação de tomada",
            "descricao_servico": "Tomada 10A",
            "descricao_comercial": "",
            "tipo_preco": "FIXO",
            "unidade_medida": "UNIDADE",
            "quantidade": quantidade,
            "preco_unitario": "80.00",
            "parecer_tecnico": "",
            "descricao_valor_zero": "",
            "subtotal": subtotal,
        }

    def test_so_fixo_ate_aprovado(self):
        orcamento_id = self.criar_a_enviar()
        self.registrar_envio(orcamento_id, "MANUAL")
        self.aprovar(orcamento_id)

        detalhe = self.detalhe_sem_datas_horas(orcamento_id)

        self.assertEqual(detalhe, {
            "id": orcamento_id,
            **self.campos_cliente_e_endereco(),
            "criado_por": self.usuario_criacao.id,
            "status": "APROVADO",
            "motivo_rascunho": "",
            "descricao_motivo_rascunho": "",
            "observacoes": "",
            "avaliador_responsavel": None,
            "avaliador_responsavel_nome": None,
            "data_avaliacao": None,
            "avaliacao_realizada_por": None,
            "avaliacao_realizada_por_nome": None,
            "quantidade_reatribuicoes_avaliador": 0,
            "valor_total": "240.00",
            "data_validade": (hoje() + timedelta(days=10)).isoformat(),
            "forma_envio": "MANUAL",
            "enviado_por": self.usuario_envio.id,
            "enviado_por_nome": "Envio",
            "email_envio": "",
            "decisao_registrada_por": self.usuario_decisao.id,
            "decisao_registrada_por_nome": "Decisão",
            "motivo_reprovacao": "",
            "descricao_motivo_reprovacao": "",
            "ordem_servico": OrdemServico.objects.get(
                orcamento_id=orcamento_id
            ).id,
            "esta_vencido": False,
            "itens": [
                self.item_fixo_esperado(orcamento_id, "3.00", "240.00"),
            ],
        })

    def test_com_avaliacao_ate_reprovado(self):
        data_reatribuida = hoje() + timedelta(days=3)

        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id)

        resposta = self.como(self.usuario_reatribuicao).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": self.colaborador_gestor.id,
                "motivo": "Carlos de férias",
                "nova_data_avaliacao": data_reatribuida.isoformat(),
            },
            format="json"
        )
        self.assertResposta(resposta, 200)

        self.concluir_avaliacao(orcamento_id)
        self.concluir_precificacao(orcamento_id)
        self.registrar_envio(orcamento_id, "EMAIL")
        self.reprovar(orcamento_id, "OUTRO", "Cliente adiou a obra")

        detalhe = self.detalhe_sem_datas_horas(orcamento_id)

        self.assertEqual(detalhe, {
            "id": orcamento_id,
            **self.campos_cliente_e_endereco(),
            "criado_por": self.usuario_criacao.id,
            "status": "REPROVADO",
            "motivo_rascunho": "",
            "descricao_motivo_rascunho": "",
            "observacoes": "",
            "avaliador_responsavel": self.colaborador_gestor.id,
            "avaliador_responsavel_nome": "Ana Gestora",
            "data_avaliacao": data_reatribuida.isoformat(),
            "avaliacao_realizada_por": self.colaborador_gestor.id,
            "avaliacao_realizada_por_nome": "Ana Gestora",
            "quantidade_reatribuicoes_avaliador": 1,
            "valor_total": "1160.00",
            "data_validade": (hoje() + timedelta(days=10)).isoformat(),
            "forma_envio": "EMAIL",
            "enviado_por": self.usuario_envio.id,
            "enviado_por_nome": "Envio",
            "email_envio": "joao@exemplo.com",
            "decisao_registrada_por": self.usuario_decisao.id,
            "decisao_registrada_por_nome": "Decisão",
            "motivo_reprovacao": "OUTRO",
            "descricao_motivo_reprovacao": "Cliente adiou a obra",
            "ordem_servico": None,
            "esta_vencido": False,
            "itens": [
                self.item_fixo_esperado(orcamento_id, "2.00", "160.00"),
                {
                    "id": self.item_id(orcamento_id, self.servico_avaliacao),
                    "servico": self.servico_avaliacao.id,
                    "nome_servico": "Revisão do quadro",
                    "descricao_servico": (
                        "Revisão completa do quadro de distribuição"
                    ),
                    "descricao_comercial": "Execução: Revisão do quadro",
                    "tipo_preco": "AVALIACAO",
                    "unidade_medida": "SERVICO_COMPLETO",
                    "quantidade": "1.00",
                    "preco_unitario": "1000.00",
                    "parecer_tecnico": "Parecer técnico: Revisão do quadro",
                    "descricao_valor_zero": "",
                    "subtotal": "1000.00",
                },
            ],
        })

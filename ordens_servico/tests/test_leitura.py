from datetime import time, timedelta
from decimal import Decimal

from django.utils import timezone

from clientes.models import Cliente, EnderecoCliente
from orcamentos.tests.base import hoje, instante_local, relogio_em, url

from .base import OrdemServicoTestCase


CAMPOS_LISTA = {
    "id",
    "orcamento",
    "cliente_nome",
    "status",
    "prioridade",
    "tecnico_responsavel",
    "tecnico_responsavel_nome",
    "data_prevista",
    "criado_em",
    "concluido_em",
    "cancelado_em",
}

CAMPOS_DETALHE = {
    "id",
    "orcamento",
    "status",
    "prioridade",
    "criado_em",
    "cliente_nome",
    "cliente_telefone",
    "cep_execucao",
    "logradouro_execucao",
    "numero_execucao",
    "complemento_execucao",
    "bairro_execucao",
    "cidade_execucao",
    "estado_execucao",
    "itens",
    "tecnico_responsavel",
    "tecnico_responsavel_nome",
    "data_prevista",
    "observacoes_definicao",
    "definido_em",
    "iniciado_em",
    "concluido_em",
    "tempo_efetivo_segundos",
    "cancelado_em",
    "cancelado_por",
    "cancelado_por_nome",
    "motivo_cancelamento",
}

CAMPOS_ITEM = {
    "id",
    "servico",
    "nome_servico",
    "descricao_servico",
    "descricao_comercial",
    "tipo_preco",
    "unidade_medida",
    "quantidade",
    "parecer_tecnico",
}

CHAVES_DE_PRECO = {
    "preco_unitario",
    "subtotal",
    "valor_total",
    "descricao_valor_zero",
}


def chaves(dados):
    """Todas as chaves de um JSON, em qualquer nível."""
    if isinstance(dados, dict):
        return set(dados).union(
            *(chaves(valor) for valor in dados.values())
        )

    if isinstance(dados, list):
        return set().union(*(chaves(valor) for valor in dados))

    return set()


def data_hora_local(instante):
    return timezone.localtime(instante).isoformat()


class ListaOrdensServicoTests(OrdemServicoTestCase):
    def test_campos_e_formato(self):
        instante = instante_local(hoje(), time(9, 30))

        with relogio_em(instante):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao()

        item, = self.listar_ordens_servico()

        self.assertEqual(set(item), CAMPOS_LISTA)
        self.assertEqual(item, {
            "id": ordem_servico.id,
            "orcamento": ordem_servico.orcamento_id,
            "cliente_nome": "João da Silva",
            "status": "DEFINICAO",
            "prioridade": "NORMAL",
            "tecnico_responsavel": None,
            "tecnico_responsavel_nome": None,
            "data_prevista": None,
            "criado_em": data_hora_local(instante),
            "concluido_em": None,
            "cancelado_em": None,
        })
        self.assertTrue(item["criado_em"].endswith("-03:00"))

    def test_todas_as_ordens_servico_em_aberto_antes_das_encerradas(self):
        dia = hoje()
        ontem = dia - timedelta(days=1)
        amanha = dia + timedelta(days=1)

        # (rótulo, campos). Os ids seguem esta lista, que não é a ordem
        # esperada.
        casos = [
            (
                "concluída ontem, urgente com data",
                {
                    "status": "CONCLUIDA",
                    "prioridade": "URGENTE",
                    "data_prevista": ontem,
                    "concluido_em": instante_local(ontem, time(17, 0)),
                },
            ),
            ("em definição, normal sem data", {}),
            (
                "cancelada hoje",
                {
                    "status": "CANCELADA",
                    "cancelado_em": instante_local(dia, time(8, 0)),
                },
            ),
            (
                "pausada, urgente amanhã",
                {
                    "status": "PAUSADA",
                    "prioridade": "URGENTE",
                    "data_prevista": amanha,
                },
            ),
            (
                "concluída hoje",
                {
                    "status": "CONCLUIDA",
                    "concluido_em": instante_local(dia, time(10, 0)),
                },
            ),
            (
                "aguardando, normal amanhã",
                {
                    "status": "AGUARDANDO_EXECUCAO",
                    "data_prevista": amanha,
                },
            ),
            (
                "cancelada há 3 dias",
                {
                    "status": "CANCELADA",
                    "cancelado_em": instante_local(
                        dia - timedelta(days=3),
                        time(12, 0)
                    ),
                },
            ),
            (
                "em execução, urgente sem data",
                {"status": "EM_EXECUCAO", "prioridade": "URGENTE"},
            ),
        ]
        rotulos = {}

        for rotulo, campos in casos:
            ordem_servico = self.nova_ordem_servico(**campos)
            rotulos[ordem_servico.id] = rotulo

        # Sem filtro por status: quem vê todas recebe todas, de todos os
        # status.
        self.assertEqual(
            [rotulos[item["id"]] for item in self.listar_ordens_servico()],
            [
                "pausada, urgente amanhã",
                "em execução, urgente sem data",
                "aguardando, normal amanhã",
                "em definição, normal sem data",
                "concluída hoje",
                "cancelada hoje",
                "concluída ontem, urgente com data",
                "cancelada há 3 dias",
            ]
        )

    def test_tecnico_e_datas_preenchidos(self):
        dia = hoje()
        concluido_em = instante_local(dia, time(16, 0))
        cancelado_em = instante_local(dia, time(15, 0))

        concluida = self.nova_ordem_servico(
            status="CONCLUIDA",
            tecnico_responsavel=self.colaborador_tecnico,
            data_prevista=dia,
            concluido_em=concluido_em
        )
        cancelada = self.nova_ordem_servico(
            status="CANCELADA",
            cancelado_em=cancelado_em
        )

        por_id = {
            item["id"]: item
            for item in self.listar_ordens_servico()
        }
        campos = (
            "tecnico_responsavel",
            "tecnico_responsavel_nome",
            "data_prevista",
            "concluido_em",
            "cancelado_em",
        )

        self.assertEqual(
            {campo: por_id[concluida.id][campo] for campo in campos},
            {
                "tecnico_responsavel": self.colaborador_tecnico.id,
                "tecnico_responsavel_nome": "Carlos Técnico",
                "data_prevista": dia.isoformat(),
                "concluido_em": data_hora_local(concluido_em),
                "cancelado_em": None,
            }
        )
        self.assertEqual(
            por_id[cancelada.id]["cancelado_em"],
            data_hora_local(cancelado_em)
        )
        self.assertTrue(
            por_id[concluida.id]["concluido_em"].endswith("-03:00")
        )
        self.assertTrue(
            por_id[cancelada.id]["cancelado_em"].endswith("-03:00")
        )


class DetalheOrdemServicoTests(OrdemServicoTestCase):
    def test_campos_e_dados_do_orcamento(self):
        instante = instante_local(hoje(), time(9, 30))

        with relogio_em(instante):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao(
                com_avaliacao=True
            )

        orcamento_id = ordem_servico.orcamento_id
        detalhe = self.detalhar_ordem_servico(ordem_servico.id)

        self.assertEqual(set(detalhe), CAMPOS_DETALHE)

        for item in detalhe["itens"]:
            self.assertEqual(set(item), CAMPOS_ITEM)

        self.assertEqual(detalhe, {
            "id": ordem_servico.id,
            "orcamento": orcamento_id,
            "status": "DEFINICAO",
            "prioridade": "NORMAL",
            "criado_em": data_hora_local(instante),
            "cliente_nome": "João da Silva",
            "cliente_telefone": "62999990000",
            "cep_execucao": "76380000",
            "logradouro_execucao": "Rua 1",
            "numero_execucao": "100",
            "complemento_execucao": "Casa",
            "bairro_execucao": "Centro",
            "cidade_execucao": "Goianésia",
            "estado_execucao": "GO",
            "itens": [
                {
                    "id": self.item_id(orcamento_id, self.servico_fixo),
                    "servico": self.servico_fixo.id,
                    "nome_servico": "Instalação de tomada",
                    "descricao_servico": "Tomada 10A",
                    "descricao_comercial": "",
                    "tipo_preco": "FIXO",
                    "unidade_medida": "UNIDADE",
                    "quantidade": "2.00",
                    "parecer_tecnico": "",
                },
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
                    "parecer_tecnico": "Parecer técnico: Revisão do quadro",
                },
            ],
            # A definição, a execução e o cancelamento ainda não
            # aconteceram.
            "tecnico_responsavel": None,
            "tecnico_responsavel_nome": None,
            "data_prevista": None,
            "observacoes_definicao": "",
            "definido_em": None,
            "iniciado_em": None,
            "concluido_em": None,
            "tempo_efetivo_segundos": 0,
            "cancelado_em": None,
            "cancelado_por": None,
            "cancelado_por_nome": None,
            "motivo_cancelamento": "",
        })
        self.assertTrue(detalhe["criado_em"].endswith("-03:00"))

    def test_definicao_e_execucao_preenchidas(self):
        dia = hoje()
        definido_em = instante_local(dia, time(8, 0))
        iniciado_em = instante_local(dia, time(9, 0))
        concluido_em = instante_local(dia, time(11, 30))

        ordem_servico = self.nova_ordem_servico(
            status="CONCLUIDA",
            prioridade="URGENTE",
            tecnico_responsavel=self.colaborador_tecnico,
            data_prevista=dia,
            observacoes_definicao="Levar escada",
            definido_em=definido_em,
            iniciado_em=iniciado_em,
            concluido_em=concluido_em
        )

        detalhe = self.detalhar_ordem_servico(ordem_servico.id)
        esperado = {
            "status": "CONCLUIDA",
            "prioridade": "URGENTE",
            "tecnico_responsavel": self.colaborador_tecnico.id,
            "tecnico_responsavel_nome": "Carlos Técnico",
            "data_prevista": dia.isoformat(),
            "observacoes_definicao": "Levar escada",
            "definido_em": data_hora_local(definido_em),
            "iniciado_em": data_hora_local(iniciado_em),
            "concluido_em": data_hora_local(concluido_em),
        }

        self.assertEqual(
            {campo: detalhe[campo] for campo in esperado},
            esperado
        )

        for campo in ("definido_em", "iniciado_em", "concluido_em"):
            self.assertTrue(detalhe[campo].endswith("-03:00"), campo)

    def test_cancelamento_preenchido(self):
        cancelado_em = instante_local(hoje(), time(11, 0))

        ordem_servico = self.nova_ordem_servico(
            status="CANCELADA",
            cancelado_em=cancelado_em,
            cancelado_por=self.usuario_avaliador_gestor,
            motivo_cancelamento="Cliente desistiu do serviço"
        )

        detalhe = self.detalhar_ordem_servico(ordem_servico.id)
        esperado = {
            "status": "CANCELADA",
            "cancelado_em": data_hora_local(cancelado_em),
            "cancelado_por": self.usuario_avaliador_gestor.id,
            "cancelado_por_nome": "Ana Gestora",
            "motivo_cancelamento": "Cliente desistiu do serviço",
        }

        self.assertEqual(
            {campo: detalhe[campo] for campo in esperado},
            esperado
        )
        self.assertTrue(detalhe["cancelado_em"].endswith("-03:00"))

    def test_cliente_alterado_depois_da_aprovacao_nao_muda_o_detalhe(self):
        # A OS lê o snapshot do orçamento, e não o cadastro do cliente.
        ordem_servico = self.criar_ordem_servico_pela_aprovacao()
        antes = self.detalhar_ordem_servico(ordem_servico.id)

        Cliente.objects.filter(pk=self.cliente.pk).update(
            nome="João Renomeado",
            telefone="62911112222",
            ativo=False,
        )
        EnderecoCliente.objects.filter(pk=self.endereco.pk).update(
            logradouro="Avenida Nova"
        )

        self.assertEqual(self.detalhar_ordem_servico(ordem_servico.id), antes)
        self.assertEqual(
            (
                antes["cliente_nome"],
                antes["cliente_telefone"],
                antes["logradouro_execucao"],
            ),
            ("João da Silva", "62999990000", "Rua 1")
        )


class SemPrecoTests(OrdemServicoTestCase):
    def test_nenhum_preco_na_lista_e_no_detalhe(self):
        with relogio_em(instante_local(hoje(), time(9, 30))):
            ordem_servico = self.criar_ordem_servico_pela_aprovacao(
                com_avaliacao=True
            )

        # O orçamento tem os preços: 2 × 80,00 no item FIXO e 1.000,00 no
        # item sob avaliação.
        self.assertEqual(
            self.recarregar(ordem_servico.orcamento_id).valor_total,
            Decimal("1160.00")
        )

        api = self.como(self.usuario_consulta_ordem_servico)
        respostas = [
            ("lista", api.get(url("ordens-servico-listar"))),
            (
                "detalhe",
                api.get(url("ordens-servico-detalhar", ordem_servico.id)),
            ),
        ]

        for descricao, resposta in respostas:
            with self.subTest(descricao):
                self.assertResposta(resposta, 200)
                self.assertEqual(
                    chaves(resposta.json()) & CHAVES_DE_PRECO,
                    set()
                )

                corpo = resposta.content.decode("utf-8")

                for valor in ("80.00", "160.00", "1000.00", "1160.00"):
                    self.assertNotIn(valor, corpo)

from datetime import datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from itertools import count
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from clientes.models import Cliente, EnderecoCliente
from colaboradores.models import Colaborador
from colaboradores.perfis import sincronizar_grupo_perfil
from servicos.models import Servico

from ..models import ItemOrcamento, Orcamento


Usuario = get_user_model()

_sequencia = count(1)


CAMPOS_ESCRITA = {
    "id",
    "cliente",
    "motivo_rascunho",
    "descricao_motivo_rascunho",
    "observacoes",
    "status",
    "valor_total",
    "criado_em",
    "concluido_em",
    "data_validade",
}

CAMPOS_LISTA = {
    "id",
    "cliente_nome",
    "criado_em",
    "concluido_em",
    "tipo_orcamento",
    "valor_total",
    "status",
    "avaliador_responsavel",
    "esta_vencido",
}

CAMPOS_DETALHE = {
    "id",
    "cliente",
    "cliente_resumo",
    "endereco_cliente",
    "endereco_resumo",
    "criado_por",
    "status",
    "motivo_rascunho",
    "descricao_motivo_rascunho",
    "observacoes",
    "cliente_nome",
    "cliente_documento",
    "cliente_telefone",
    "cliente_email",
    "cep_execucao",
    "logradouro_execucao",
    "numero_execucao",
    "complemento_execucao",
    "bairro_execucao",
    "cidade_execucao",
    "estado_execucao",
    "avaliador_responsavel",
    "avaliador_responsavel_nome",
    "data_avaliacao",
    "avaliacao_realizada_por",
    "avaliacao_realizada_por_nome",
    "avaliacao_concluida_em",
    "quantidade_reatribuicoes_avaliador",
    "valor_total",
    "criado_em",
    "concluido_em",
    "data_validade",
    "forma_envio",
    "enviado_em",
    "enviado_por",
    "enviado_por_nome",
    "email_envio",
    "decisao_em",
    "decisao_registrada_por",
    "decisao_registrada_por_nome",
    "motivo_reprovacao",
    "descricao_motivo_reprovacao",
    "ordem_servico",
    "esta_vencido",
    "itens",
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
    "preco_unitario",
    "parecer_tecnico",
    "descricao_valor_zero",
    "subtotal",
}

CAMPOS_AVALIACAO_TECNICA = {
    "id",
    "status",
    "cliente",
    "cliente_nome",
    "observacoes",
    "cep_execucao",
    "logradouro_execucao",
    "numero_execucao",
    "complemento_execucao",
    "bairro_execucao",
    "cidade_execucao",
    "estado_execucao",
    "avaliador_responsavel",
    "avaliador_responsavel_nome",
    "data_avaliacao",
    "itens",
}

CAMPOS_ITEM_AVALIACAO_TECNICA = {
    "id",
    "servico",
    "nome_servico",
    "descricao_servico",
    "tipo_preco",
    "unidade_medida",
    "quantidade",
}

CAMPOS_REATRIBUICAO = {
    "id",
    "orcamento",
    "avaliador_anterior",
    "avaliador_anterior_nome",
    "avaliador_novo",
    "avaliador_novo_nome",
    "alterado_por",
    "alterado_por_nome",
    "motivo",
    "data_anterior",
    "data_nova",
    "alterado_em",
}

MENSAGEM_SEM_PERMISSAO_MODEL = (
    "Você não tem permissão para executar essa ação."
)

MENSAGEM_CLIENTE_INATIVO = (
    "O cliente deve estar ativo para esta operação."
)


def hoje():
    return timezone.localdate()


def instante_local(data, hora=time(12, 0)):
    """Instante (em UTC, como o timezone.now()) de uma hora local."""
    return (
        timezone.make_aware(datetime.combine(data, hora))
        .astimezone(dt_timezone.utc)
    )


def relogio_em(instante):
    """Congela o relógio do Django; o timezone.localdate() deriva dele."""
    return mock.patch(
        "django.utils.timezone.now",
        return_value=instante
    )


def url(nome, pk=None):
    if pk is None:
        return reverse(nome)

    return reverse(nome, args=[pk])


def novo_documento():
    return f"{next(_sequencia):011d}"


def permissoes_orcamento(*codenames):
    permissoes = list(
        Permission.objects.filter(
            content_type__app_label="orcamentos",
            codename__in=codenames,
        )
    )

    if len(permissoes) != len(codenames):
        raise AssertionError(
            f"Permissões não encontradas: {codenames}"
        )

    return permissoes


# Permissões dos perfis que veem todos os orçamentos e todas as ordens de
# serviço, com os valores: o gestor e o atendente.
PERMISSOES_VER_TODOS = (
    ("orcamentos", "ver_todos_orcamentos"),
    ("orcamentos", "ver_valores_orcamento"),
    ("ordens_servico", "ver_todas_ordens_servico"),
)

# Cargos cujo grupo de perfil tem essas permissões. O técnico não as tem.
CARGOS_QUE_VEEM_TODOS = frozenset({"GESTOR", "ATENDENTE"})


def permissoes_ver_todos():
    return [
        Permission.objects.get(
            content_type__app_label=app_label,
            codename=codename,
        )
        for app_label, codename in PERMISSOES_VER_TODOS
    ]


def criar_usuario(
    username,
    first_name="",
    permissoes=(),
    ver_todos=True,
    **extra
):
    usuario = Usuario.objects.create_user(
        username=username,
        email=username,
        password=None,
        first_name=first_name,
        **extra
    )

    if permissoes:
        usuario.user_permissions.set(
            permissoes_orcamento(*permissoes)
        )

    # Por padrão, o usuário vê tudo, como o gestor e o atendente. Os
    # técnicos e os usuários que recebem as permissões só pelo grupo de
    # perfil são criados com ver_todos=False.
    if ver_todos:
        usuario.user_permissions.add(*permissoes_ver_todos())

    return usuario


def criar_colaborador(
    nome,
    cargo,
    usuario=None,
    acesso_sistema=True,
    ativo=True
):
    return Colaborador.objects.create(
        nome=nome,
        documento=novo_documento(),
        telefone="62988887777",
        email=usuario.email if usuario else None,
        acesso_sistema=acesso_sistema,
        cargo=cargo,
        usuario=usuario,
        ativo=ativo,
    )


def criar_avaliador(
    nome="Avaliador",
    cargo="TECNICO",
    com_permissao=True,
    usuario_ativo=True,
    acesso_sistema=True,
    ativo=True
):
    usuario = criar_usuario(
        f"avaliador{next(_sequencia)}@prestserv.test",
        first_name=nome,
        permissoes=(
            ("avaliar_orcamento",)
            if com_permissao
            else ()
        ),
        ver_todos=cargo in CARGOS_QUE_VEEM_TODOS,
        is_active=usuario_ativo,
    )

    return criar_colaborador(
        nome,
        cargo,
        usuario=usuario,
        acesso_sistema=acesso_sistema,
        ativo=ativo,
    )


def criar_colaborador_do_grupo(nome, cargo):
    """
    Colaborador com acesso ao sistema, com as permissões vindas só do grupo
    de perfil do cargo (GESTOR, ATENDENTE ou TECNICO), sem permissões
    avulsas, como os perfis reais.
    """
    usuario = criar_usuario(
        f"grupo{next(_sequencia)}@prestserv.test",
        first_name=nome,
        ver_todos=False,
    )

    colaborador = criar_colaborador(nome, cargo, usuario=usuario)
    sincronizar_grupo_perfil(colaborador)

    return colaborador


def criar_cliente(
    nome="João da Silva",
    email="joao@exemplo.com",
    ativo=True
):
    cliente = Cliente.objects.create(
        nome=nome,
        documento=novo_documento(),
        email=email,
        telefone="62999990000",
        ativo=ativo,
    )

    endereco = EnderecoCliente.objects.create(
        cliente=cliente,
        tipo="RES",
        cep="76380000",
        logradouro="Rua 1",
        numero="100",
        complemento="Casa",
        bairro="Centro",
        cidade="Goianésia",
        estado="GO",
    )

    return cliente, endereco


class OrcamentoAPITestCase(APITestCase):
    """
    Fixtures e atalhos compartilhados.

    Cada usuário tem só a permissão própria da sua ação, mais a permissão
    de model que a rota pede. Os que fazem o papel do gestor ou do atendente
    também veem todos os orçamentos e todas as ordens de serviço, com os
    valores, como esses perfis. Os de cargo TECNICO, como o Carlos e os
    técnicos das ordens de serviço, veem só o que é deles. Os perfis reais,
    com as permissões dos grupos, são testados à parte.
    """

    @classmethod
    def setUpTestData(cls):
        cls.usuario_criacao = criar_usuario(
            "criacao@prestserv.test", "Criação", ["add_orcamento"]
        )
        cls.usuario_edicao = criar_usuario(
            "edicao@prestserv.test", "Edição", ["change_orcamento"]
        )
        cls.usuario_consulta = criar_usuario(
            "consulta@prestserv.test", "Consulta", ["view_orcamento"]
        )
        cls.usuario_definicao = criar_usuario(
            "definicao@prestserv.test",
            "Definição",
            ["definir_tecnica_orcamento"]
        )
        cls.usuario_reatribuicao = criar_usuario(
            "reatribuicao@prestserv.test",
            "Reatribuição",
            ["reatribuir_avaliador_orcamento"]
        )
        cls.usuario_precificacao = criar_usuario(
            "precificacao@prestserv.test",
            "Precificação",
            ["precificar_orcamento"]
        )
        cls.usuario_envio = criar_usuario(
            "envio@prestserv.test", "Envio", ["enviar_orcamento"]
        )
        cls.usuario_decisao = criar_usuario(
            "decisao@prestserv.test", "Decisão", ["decidir_orcamento"]
        )
        cls.usuario_sem_permissao = criar_usuario(
            "sem.permissao@prestserv.test", "Sem permissão"
        )
        cls.superusuario = Usuario.objects.create_superuser(
            username="admin@prestserv.test",
            email="admin@prestserv.test",
            password=None,
        )

        # O Carlos e a Ana leem o orçamento, como os grupos Técnico e Gestor.
        cls.usuario_avaliador = criar_usuario(
            "carlos@prestserv.test",
            "Carlos",
            ["avaliar_orcamento", "view_orcamento"],
            ver_todos=False,
        )
        cls.colaborador_tecnico = criar_colaborador(
            "Carlos Técnico", "TECNICO", usuario=cls.usuario_avaliador
        )

        cls.usuario_avaliador_gestor = criar_usuario(
            "ana@prestserv.test",
            "Ana",
            ["avaliar_orcamento", "view_orcamento"]
        )
        cls.colaborador_gestor = criar_colaborador(
            "Ana Gestora", "GESTOR", usuario=cls.usuario_avaliador_gestor
        )

        cls.cliente, cls.endereco = criar_cliente()
        cls.outro_cliente, cls.endereco_outro_cliente = criar_cliente(
            "Maria Souza", "maria@exemplo.com"
        )

        cls.servico_fixo = Servico.objects.create(
            nome="Instalação de tomada",
            descricao="Tomada 10A",
            tipo_preco="FIXO",
            preco=Decimal("80.00"),
            unidade_medida="UNIDADE",
        )
        cls.servico_fixo_metro = Servico.objects.create(
            nome="Passagem de cabo",
            tipo_preco="FIXO",
            preco=Decimal("12.50"),
            unidade_medida="METRO",
        )
        cls.servico_avaliacao = Servico.objects.create(
            nome="Revisão do quadro",
            descricao="Revisão completa do quadro de distribuição",
            tipo_preco="AVALIACAO",
        )
        cls.servico_avaliacao_2 = Servico.objects.create(
            nome="Laudo de instalação",
            tipo_preco="AVALIACAO",
        )
        cls.servico_inativo = Servico.objects.create(
            nome="Troca de lâmpada",
            tipo_preco="FIXO",
            preco=Decimal("30.00"),
            unidade_medida="UNIDADE",
            ativo=False,
        )

    # Requisições e asserções

    def como(self, usuario=None):
        api = APIClient()

        if usuario is not None:
            api.force_authenticate(user=usuario)

        return api

    def assertResposta(self, resposta, status_esperado, corpo=None):
        self.assertEqual(
            resposta.status_code,
            status_esperado,
            resposta.content.decode("utf-8", "replace")
        )

        if corpo is not None:
            self.assertEqual(resposta.json(), corpo)

    def assertMesmoInstante(self, texto_a, texto_b):
        self.assertEqual(
            datetime.fromisoformat(texto_a),
            datetime.fromisoformat(texto_b)
        )

    def recarregar(self, orcamento_id):
        return Orcamento.objects.get(pk=orcamento_id)

    def item_id(self, orcamento_id, servico):
        return ItemOrcamento.objects.get(
            orcamento_id=orcamento_id,
            servico=servico
        ).id

    def detalhe(self, orcamento_id):
        resposta = self.como(self.usuario_consulta).get(
            url("orcamentos-detalhar-atualizar-rascunho", orcamento_id)
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    def listar(self):
        resposta = self.como(self.usuario_consulta).get(
            url("orcamentos-listar-criar")
        )

        self.assertResposta(resposta, 200)

        return resposta.json()

    def desativar_cliente(self, cliente=None):
        Cliente.objects.filter(
            pk=(cliente or self.cliente).pk
        ).update(ativo=False)

    # Atalhos do fluxo, sempre pela API e com o usuário de cada ação

    def criar_rascunho(self, **dados):
        dados = {
            "cliente": self.cliente.id,
            "motivo_rascunho": "PESQUISA",
            **dados,
        }

        resposta = self.como(self.usuario_criacao).post(
            url("orcamentos-listar-criar"),
            dados,
            format="json"
        )

        self.assertResposta(resposta, 201)
        self.assertEqual(resposta.json()["status"], "RASCUNHO")

        return resposta.json()["id"]

    def criar_orcamento(self, itens, cliente=None, endereco=None):
        resposta = self.como(self.usuario_criacao).post(
            url("orcamentos-listar-criar"),
            {
                "cliente": (cliente or self.cliente).id,
                "endereco_cliente": (endereco or self.endereco).id,
                "itens": itens,
            },
            format="json"
        )

        self.assertResposta(resposta, 201)

        return resposta.json()["id"]

    def criar_a_enviar(self, quantidade="3", cliente=None, endereco=None):
        orcamento_id = self.criar_orcamento(
            [{"servico": self.servico_fixo.id, "quantidade": quantidade}],
            cliente=cliente,
            endereco=endereco,
        )

        self.assertEqual(self.recarregar(orcamento_id).status, "A_ENVIAR")

        return orcamento_id

    def criar_em_definicao_tecnica(self):
        orcamento_id = self.criar_orcamento([
            {"servico": self.servico_fixo.id, "quantidade": "2"},
            {"servico": self.servico_avaliacao.id},
        ])

        self.assertEqual(
            self.recarregar(orcamento_id).status,
            "DEFINICAO_TECNICA"
        )

        return orcamento_id

    def dados_definicao(
        self,
        orcamento_id,
        avaliador=None,
        data=None,
        itens=None
    ):
        if itens is None:
            itens = [
                {"id": item.id}
                for item in ItemOrcamento.objects.filter(
                    orcamento_id=orcamento_id
                )
            ]

        return {
            "avaliador_responsavel": (
                avaliador or self.colaborador_tecnico
            ).id,
            "data_avaliacao": (
                data or hoje() + timedelta(days=2)
            ).isoformat(),
            "itens": itens,
        }

    def concluir_definicao(self, orcamento_id, avaliador=None, data=None):
        resposta = self.como(self.usuario_definicao).post(
            url("orcamentos-concluir-definicao-tecnica", orcamento_id),
            self.dados_definicao(orcamento_id, avaliador, data),
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "AVALIACAO_TECNICA")

    def criar_em_avaliacao_tecnica(self):
        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id)
        return orcamento_id

    def dados_avaliacao(self, orcamento_id):
        return {
            "itens": [
                {
                    "id": item.id,
                    "parecer_tecnico": f"Parecer técnico: {item.nome_servico}",
                }
                for item in ItemOrcamento.objects.filter(
                    orcamento_id=orcamento_id,
                    tipo_preco="AVALIACAO",
                )
            ]
        }

    def concluir_avaliacao(self, orcamento_id):
        avaliador = (
            Orcamento.objects
            .select_related("avaliador_responsavel__usuario")
            .get(pk=orcamento_id)
            .avaliador_responsavel
        )

        resposta = self.como(avaliador.usuario).post(
            url("orcamentos-concluir-avaliacao-tecnica", orcamento_id),
            self.dados_avaliacao(orcamento_id),
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "PRECIFICACAO")

    def criar_em_precificacao(self):
        orcamento_id = self.criar_em_avaliacao_tecnica()
        self.concluir_avaliacao(orcamento_id)
        return orcamento_id

    def dados_precificacao(self, orcamento_id, preco="1000.00"):
        itens = ItemOrcamento.objects.filter(orcamento_id=orcamento_id)

        return {
            "itens_avaliacao": [
                {
                    "id": item.id,
                    "descricao_comercial": f"Execução: {item.nome_servico}",
                    "unidade_medida": "SERVICO_COMPLETO",
                    "quantidade": "1",
                    "preco_unitario": preco,
                }
                for item in itens
                if item.tipo_preco == "AVALIACAO"
            ],
            "itens_fixos": [
                {"id": item.id, "quantidade": str(item.quantidade)}
                for item in itens
                if item.tipo_preco == "FIXO"
            ],
        }

    def concluir_precificacao(self, orcamento_id):
        resposta = self.como(self.usuario_precificacao).post(
            url("orcamentos-concluir-precificacao", orcamento_id),
            self.dados_precificacao(orcamento_id),
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "A_ENVIAR")

    def registrar_envio(self, orcamento_id, forma_envio="MANUAL"):
        resposta = self.como(self.usuario_envio).post(
            url("orcamentos-registrar-envio", orcamento_id),
            {"forma_envio": forma_envio},
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            resposta.json()["status"],
            "AGUARDANDO_APROVACAO"
        )

    def criar_aguardando_aprovacao(self):
        orcamento_id = self.criar_a_enviar()
        self.registrar_envio(orcamento_id)
        return orcamento_id

    def aprovar(self, orcamento_id):
        resposta = self.como(self.usuario_decisao).post(
            url("orcamentos-aprovar", orcamento_id),
            format="json"
        )

        self.assertResposta(resposta, 200)

    def reprovar(self, orcamento_id, motivo="PRECO", descricao=""):
        resposta = self.como(self.usuario_decisao).post(
            url("orcamentos-reprovar", orcamento_id),
            {
                "motivo_reprovacao": motivo,
                "descricao_motivo_reprovacao": descricao,
            },
            format="json"
        )

        self.assertResposta(resposta, 200)

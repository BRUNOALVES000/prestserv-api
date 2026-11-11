from collections import namedtuple
from contextlib import nullcontext
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import NoReverseMatch, get_resolver
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from colaboradores.models import Colaborador
from colaboradores.tests.test_grupo_pelo_cargo import novo_cpf
from orcamentos.models import Orcamento
from orcamentos.tests.base import (
    criar_cliente,
    criar_colaborador,
    criar_colaborador_do_grupo,
    instante_local,
    relogio_em,
    url,
)
from ordens_servico.models import OrdemServico
from ordens_servico.tests.base import OrdemServicoTestCase
from servicos.models import Servico


SENHA = "Quadro-Eletrico-2026"

NOVA_SENHA = "Disjuntor-Novo-2026"

ID_INEXISTENTE = 999999

# Os perfis da matriz, na ordem das colunas das tabelas.
PERFIS = ("sem login", "gestor", "atendente", "técnico", "superusuário")

# Uma linha da matriz: o nome da rota, o método, a situação do objeto (o
# preparo que o cria, ou None na rota sem objeto) e o status esperado de
# cada perfil, na ordem de PERFIS.
Linha = namedtuple("Linha", ["rota", "metodo", "situacao", "esperados"])

# O que o preparo devolve: o id do objeto e, no orçamento vencido, o
# instante em que a chamada acontece.
Situacao = namedtuple("Situacao", ["pk", "instante"], defaults=[None, None])

MATRIZ_CLIENTES = (
    Linha(
        "clientes-listar-criar", "get",
        None, (401, 200, 200, 403, 200)
    ),
    Linha(
        "clientes-listar-criar", "post",
        None, (401, 201, 201, 403, 201)
    ),
    Linha(
        "clientes-detalhar-atualizar", "get",
        "cliente", (401, 200, 200, 403, 200)
    ),
    Linha(
        "clientes-detalhar-atualizar", "patch",
        "cliente", (401, 200, 200, 403, 200)
    ),
)

MATRIZ_COLABORADORES = (
    Linha(
        "colaboradores-listar-criar", "get",
        None, (401, 200, 200, 403, 200)
    ),
    Linha(
        "colaboradores-listar-criar", "post",
        None, (401, 201, 403, 403, 201)
    ),
    Linha(
        "colaboradores-meu-perfil", "get",
        None, (401, 200, 200, 200, 200)
    ),
    Linha(
        "colaboradores-detalhar-atualizar", "get",
        "colaborador_sem_acesso", (401, 200, 200, 403, 200)
    ),
    Linha(
        "colaboradores-detalhar-atualizar", "patch",
        "colaborador_sem_acesso", (401, 200, 403, 403, 200)
    ),
    Linha(
        "colaboradores-reenviar-credenciais", "post",
        "colaborador_com_acesso", (401, 200, 403, 403, 200)
    ),
)

MATRIZ_SERVICOS = (
    Linha(
        "servicos-listar-criar", "get",
        None, (401, 200, 200, 200, 200)
    ),
    Linha(
        "servicos-listar-criar", "post",
        None, (401, 201, 403, 403, 201)
    ),
    Linha(
        "servicos-detalhar-atualizar", "get",
        "servico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "servicos-detalhar-atualizar", "patch",
        "servico", (401, 200, 403, 403, 200)
    ),
)

# Nas situações do orçamento, "do técnico" e "do gestor" dizem quem é o
# avaliador do orçamento em avaliação técnica. O técnico vê só o orçamento
# que avalia: os demais, como o "a_enviar", dão 404 para ele.
MATRIZ_ORCAMENTOS = (
    Linha(
        "orcamentos-listar-criar", "get",
        None, (401, 200, 200, 200, 200)
    ),
    Linha(
        "orcamentos-listar-criar", "post",
        None, (401, 201, 201, 403, 201)
    ),
    Linha(
        "orcamentos-avaliadores-elegiveis", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "orcamentos-detalhar-atualizar-rascunho", "get",
        "avaliacao_do_tecnico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "orcamentos-detalhar-atualizar-rascunho", "get",
        "a_enviar", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-detalhar-atualizar-rascunho", "patch",
        "rascunho", (401, 200, 200, 403, 200)
    ),
    Linha(
        "orcamentos-concluir-definicao-tecnica", "post",
        "em_definicao_tecnica", (401, 200, 403, 404, 200)
    ),
    Linha(
        "orcamentos-avaliacao-tecnica", "get",
        "avaliacao_do_tecnico", (401, 403, 403, 200, 403)
    ),
    Linha(
        "orcamentos-avaliacao-tecnica", "get",
        "avaliacao_do_gestor", (401, 200, 403, 404, 403)
    ),
    Linha(
        "orcamentos-concluir-avaliacao-tecnica", "post",
        "avaliacao_do_tecnico", (401, 403, 403, 200, 403)
    ),
    Linha(
        "orcamentos-concluir-avaliacao-tecnica", "post",
        "avaliacao_do_gestor", (401, 200, 403, 404, 403)
    ),
    Linha(
        "orcamentos-reatribuicoes-avaliador", "get",
        "avaliacao_do_tecnico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "orcamentos-reatribuicoes-avaliador", "get",
        "a_enviar", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-reatribuir-avaliador", "post",
        "avaliacao_do_tecnico", (401, 200, 403, 403, 200)
    ),
    Linha(
        "orcamentos-reatribuir-avaliador", "post",
        "avaliacao_do_gestor", (401, 200, 403, 404, 200)
    ),
    Linha(
        "orcamentos-concluir-precificacao", "post",
        "em_precificacao", (401, 200, 403, 404, 200)
    ),
    Linha(
        "orcamentos-pdf", "get",
        "a_enviar", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-registrar-envio", "post",
        "a_enviar", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-aprovar", "post",
        "aguardando_aprovacao", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-reprovar", "post",
        "aguardando_aprovacao", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-previa-reativacao", "get",
        "vencido", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-reativar", "post",
        "vencido", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-reativar", "post",
        "vencido_com_avaliacao", (401, 200, 403, 404, 200)
    ),
    Linha(
        "orcamentos-aprovar-reprovado", "post",
        "reprovado", (401, 200, 200, 404, 200)
    ),
    Linha(
        "orcamentos-aprovar-reprovado", "post",
        "reprovado_vencido_com_avaliacao", (401, 200, 403, 404, 200)
    ),
    Linha(
        "orcamentos-historico", "get",
        "avaliacao_do_tecnico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "orcamentos-historico", "get",
        "a_enviar", (401, 200, 200, 404, 200)
    ),
)

# Nas situações da OS, "do técnico" e "do gestor" dizem quem é o técnico
# responsável. O técnico vê só as OS dele, fora da definição: as demais dão
# 404 para ele. Na pausa, quem pode definir as ordens de serviço e não é o
# técnico responsável faz a pausa de exceção.
MATRIZ_ORDENS_SERVICO = (
    Linha(
        "ordens-servico-listar", "get",
        None, (401, 200, 200, 200, 200)
    ),
    Linha(
        "ordens-servico-tecnicos-elegiveis", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "ordens-servico-detalhar", "get",
        "os_do_tecnico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "ordens-servico-detalhar", "get",
        "os_em_definicao", (401, 200, 200, 404, 200)
    ),
    Linha(
        "ordens-servico-historico", "get",
        "os_do_tecnico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "ordens-servico-historico", "get",
        "os_em_definicao", (401, 200, 200, 404, 200)
    ),
    Linha(
        "ordens-servico-conclusao", "get",
        "os_do_tecnico", (401, 200, 200, 200, 200)
    ),
    Linha(
        "ordens-servico-conclusao", "get",
        "os_em_definicao", (401, 200, 200, 404, 200)
    ),
    Linha(
        "ordens-servico-definir", "post",
        "os_em_definicao", (401, 200, 403, 404, 200)
    ),
    Linha(
        "ordens-servico-redefinir", "post",
        "os_do_tecnico", (401, 200, 403, 403, 200)
    ),
    Linha(
        "ordens-servico-iniciar", "post",
        "os_do_tecnico", (401, 403, 403, 200, 403)
    ),
    Linha(
        "ordens-servico-iniciar", "post",
        "os_do_gestor", (401, 200, 403, 404, 403)
    ),
    Linha(
        "ordens-servico-pausar", "post",
        "os_do_tecnico_em_execucao", (401, 200, 403, 200, 200)
    ),
    Linha(
        "ordens-servico-pausar", "post",
        "os_do_gestor_em_execucao", (401, 200, 403, 404, 200)
    ),
    Linha(
        "ordens-servico-continuar", "post",
        "os_do_tecnico_pausada", (401, 403, 403, 200, 403)
    ),
    Linha(
        "ordens-servico-continuar", "post",
        "os_do_gestor_pausada", (401, 200, 403, 404, 403)
    ),
    Linha(
        "ordens-servico-conclusao", "patch",
        "os_do_tecnico_em_execucao", (401, 403, 403, 200, 403)
    ),
    Linha(
        "ordens-servico-conclusao", "patch",
        "os_do_gestor_em_execucao", (401, 200, 403, 404, 403)
    ),
    Linha(
        "ordens-servico-concluir", "post",
        "os_do_tecnico_com_conclusao", (401, 403, 403, 200, 403)
    ),
    Linha(
        "ordens-servico-concluir", "post",
        "os_do_gestor_com_conclusao", (401, 200, 403, 404, 403)
    ),
    Linha(
        "ordens-servico-cancelar", "post",
        "os_do_tecnico", (401, 200, 403, 403, 200)
    ),
)

# O Início é de todo usuário logado, com o conteúdo pelas permissões. Os
# relatórios são só de quem pode vê-los: o gestor e o superusuário.
MATRIZ_RELATORIOS = (
    Linha(
        "inicio-painel", "get",
        None, (401, 200, 200, 200, 200)
    ),
    Linha(
        "relatorios-orcamentos", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "relatorios-ordens-servico", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "relatorios-servicos", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "relatorios-orcamentos-pdf", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "relatorios-ordens-servico-pdf", "get",
        None, (401, 200, 403, 403, 200)
    ),
    Linha(
        "relatorios-servicos-pdf", "get",
        None, (401, 200, 403, 403, 200)
    ),
)

MATRIZES = (
    MATRIZ_CLIENTES,
    MATRIZ_COLABORADORES,
    MATRIZ_SERVICOS,
    MATRIZ_ORCAMENTOS,
    MATRIZ_ORDENS_SERVICO,
    MATRIZ_RELATORIOS,
)

# As rotas de autenticação, públicas, chamadas sem token no teste próprio.
ROTAS_PUBLICAS = frozenset({
    ("gerar_token", "post"),
    ("renovar_token", "post"),
    ("verificar_token", "post"),
    ("redefinir_senha_pendente", "post"),
})

# Corpos das escritas que não dependem do objeto, pelo nome da rota.
CORPOS_FIXOS = {
    "clientes-detalhar-atualizar": {"telefone": "62977776666"},
    "colaboradores-detalhar-atualizar": {"telefone": "62977776666"},
    "servicos-listar-criar": {
        "nome": "Instalação de luminária",
        "tipo_preco": "FIXO",
        "preco": "45.00",
        "unidade_medida": "UNIDADE",
    },
    "servicos-detalhar-atualizar": {"descricao": "Descrição revisada."},
    "orcamentos-listar-criar": {"motivo_rascunho": "PESQUISA"},
    "orcamentos-detalhar-atualizar-rascunho": {
        "observacoes": "Cliente pediu visita pela manhã.",
    },
    "orcamentos-registrar-envio": {"forma_envio": "MANUAL"},
    "orcamentos-reprovar": {"motivo_reprovacao": "PRECO"},
    "orcamentos-reativar": {
        "motivo": "Cliente pediu para retomar a proposta.",
    },
    "orcamentos-aprovar-reprovado": {"motivo": "Cliente voltou atrás."},
    "ordens-servico-redefinir": {
        "descricao": "Cliente pediu urgência.",
        "prioridade": "URGENTE",
    },
    "ordens-servico-pausar": {
        "motivo_pausa": "FALTA_MATERIAL",
        "descricao": "Faltou disjuntor.",
    },
    "ordens-servico-conclusao": {
        "descricao_solucao": "Troca do disjuntor do quadro.",
    },
    "ordens-servico-cancelar": {"descricao": "Cliente desistiu do serviço."},
}

# Chaves de valor dos itens do orçamento, que a OS também não mostra.
CAMPOS_VALOR_ITEM = frozenset({
    "preco_unitario",
    "subtotal",
    "descricao_valor_zero",
})


def caminho_sem_objeto(rota):
    # Sem login, a recusa vem antes da busca: nas rotas com id, vai o id de
    # um registro que não existe.
    try:
        return url(rota)
    except NoReverseMatch:
        return url(rota, ID_INEXISTENTE)


def rotas_da_api():
    """
    Os pares (nome da rota, método) de todas as rotas da API, lidos das URLs
    do projeto: os métodos que a view aceita e trata, fora o HEAD e o
    OPTIONS.
    """
    rotas = set()

    for inclusao in get_resolver().url_patterns:
        if str(inclusao.pattern) != "api/v1/":
            continue

        for padrao in inclusao.url_patterns:
            view = padrao.callback.cls

            for metodo in view.http_method_names:
                if metodo not in ("head", "options") and hasattr(view, metodo):
                    rotas.add((padrao.name, metodo))

    return rotas


# Com o hasher padrão, cada senha custaria um PBKDF2 completo.
@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class MatrizPermissoesTests(OrdemServicoTestCase):
    """
    A matriz de permissões por perfil: cada rota da API chamada sem login,
    pelo gestor, pelo atendente e pelo técnico, com as permissões vindas só
    dos grupos de perfil, e pelo superusuário, com tokens de verdade. Cada
    célula confere o status da resposta, que junta a permissão de model, a
    permissão da ação, o responsável pelo objeto e o filtro de visibilidade.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        cls.gestor_do_grupo = criar_colaborador_do_grupo(
            "Gestor da Matriz",
            "GESTOR"
        )
        cls.atendente_do_grupo = criar_colaborador_do_grupo(
            "Atendente da Matriz",
            "ATENDENTE"
        )
        cls.tecnico_do_grupo = criar_colaborador_do_grupo(
            "Técnico da Matriz",
            "TECNICO"
        )

    # Requisições

    def usuario_do_perfil(self, perfil):
        return {
            "sem login": None,
            "gestor": self.gestor_do_grupo.usuario,
            "atendente": self.atendente_do_grupo.usuario,
            "técnico": self.tecnico_do_grupo.usuario,
            "superusuário": self.superusuario,
        }[perfil]

    def requisitar(self, usuario, metodo, caminho, corpo=None):
        # Com um token de verdade, a requisição passa pela autenticação da
        # API, que relê o usuário a cada chamada. Sem usuário, vai sem
        # login.
        api = APIClient()

        if usuario is not None:
            api.credentials(
                HTTP_AUTHORIZATION=(
                    f"Bearer {RefreshToken.for_user(usuario).access_token}"
                )
            )

        return getattr(api, metodo)(caminho, corpo or {}, format="json")

    def ler(self, usuario, caminho):
        resposta = self.requisitar(usuario, "get", caminho)

        self.assertResposta(resposta, 200)

        return resposta.json()

    # A matriz

    def conferir_matriz(self, matriz):
        for linha in matriz:
            self.assertEqual(len(linha.esperados), len(PERFIS), linha)

            # As leituras não mudam o objeto, preparado uma vez por linha.
            # Nas escritas, cada perfil recebe um objeto novo.
            situacao_da_linha = (
                self.preparar(linha.situacao)
                if linha.metodo == "get"
                else None
            )

            for perfil, esperado in zip(PERFIS, linha.esperados):
                with self.subTest(
                    rota=linha.rota,
                    metodo=linha.metodo,
                    situacao=linha.situacao,
                    perfil=perfil,
                ):
                    self.assertResposta(
                        self.chamar(linha, perfil, situacao_da_linha),
                        esperado
                    )

    def chamar(self, linha, perfil, situacao=None):
        usuario = self.usuario_do_perfil(perfil)

        if usuario is None:
            return self.requisitar(
                None,
                linha.metodo,
                caminho_sem_objeto(linha.rota)
            )

        if situacao is None:
            situacao = self.preparar(linha.situacao)

        corpo = (
            None
            if linha.metodo == "get"
            else self.corpo(linha.rota, situacao.pk)
        )

        relogio = (
            relogio_em(situacao.instante)
            if situacao.instante is not None
            else nullcontext()
        )

        with relogio:
            return self.requisitar(
                usuario,
                linha.metodo,
                url(linha.rota, situacao.pk),
                corpo
            )

    def preparar(self, situacao):
        if situacao is None:
            return Situacao()

        return getattr(self, f"situacao_{situacao}")()

    def corpo(self, rota, pk):
        """
        Um corpo válido para a escrita na rota, para que a resposta dependa
        só do perfil. As ações sem campos vão com o corpo vazio.
        """
        if rota == "clientes-listar-criar":
            return self.novo_cliente()

        if rota == "colaboradores-listar-criar":
            return self.novo_colaborador()

        if rota == "orcamentos-concluir-definicao-tecnica":
            return self.dados_definicao(pk, avaliador=self.tecnico_do_grupo)

        if rota == "orcamentos-concluir-avaliacao-tecnica":
            return self.dados_avaliacao(pk)

        if rota == "orcamentos-reatribuir-avaliador":
            return {
                "avaliador_novo": self.outro_avaliador(pk).id,
                "motivo": "Troca de avaliador.",
            }

        if rota == "orcamentos-concluir-precificacao":
            return self.dados_precificacao(pk)

        if rota == "ordens-servico-definir":
            return self.dados_definicao_ordem_servico(
                tecnico=self.tecnico_do_grupo
            )

        return CORPOS_FIXOS.get(rota, {})

    def novo_cliente(self):
        return {
            "nome": "Cliente da Matriz",
            "documento": novo_cpf(),
            "telefone": "62999990000",
            "enderecos": [
                {
                    "tipo": "RES",
                    "cep": "76380000",
                    "logradouro": "Rua 1",
                    "numero": "100",
                    "complemento": "Casa",
                    "bairro": "Centro",
                    "cidade": "Goianésia",
                    "estado": "GO",
                },
            ],
        }

    def novo_colaborador(self):
        # Sem acesso ao sistema: não cria usuário nem envia e-mail.
        return {
            "nome": "Colaborador da Matriz",
            "documento": novo_cpf(),
            "telefone": "62988887777",
            "acesso_sistema": False,
            "cargo": "Eletricista terceiro",
            "endereco": {
                "cep": "76380000",
                "logradouro": "Rua 2",
                "numero": "20",
                "bairro": "Centro",
                "cidade": "Goianésia",
                "estado": "GO",
            },
        }

    def outro_avaliador(self, orcamento_id):
        # O técnico passa a avaliação ao gestor, e o gestor, ao técnico: os
        # dois são avaliadores elegíveis.
        avaliador_id = self.recarregar(orcamento_id).avaliador_responsavel_id

        if avaliador_id == self.tecnico_do_grupo.id:
            return self.gestor_do_grupo

        return self.tecnico_do_grupo

    # Situações dos objetos: cada preparo cria o objeto de novo

    def situacao_cliente(self):
        cliente, _ = criar_cliente("Cliente da Matriz")
        return Situacao(cliente.id)

    def situacao_colaborador_sem_acesso(self):
        return Situacao(
            criar_colaborador(
                "Colaborador da Matriz",
                "Eletricista terceiro",
                acesso_sistema=False
            ).id
        )

    def situacao_colaborador_com_acesso(self):
        return Situacao(
            criar_colaborador_do_grupo("Colaborador da Matriz", "TECNICO").id
        )

    def situacao_servico(self):
        return Situacao(
            Servico.objects.create(
                nome="Instalação de luminária",
                tipo_preco="FIXO",
                preco=Decimal("45.00"),
                unidade_medida="UNIDADE",
            ).id
        )

    def situacao_rascunho(self):
        return Situacao(self.criar_rascunho())

    def situacao_em_definicao_tecnica(self):
        return Situacao(self.criar_em_definicao_tecnica())

    def situacao_avaliacao_do_tecnico(self):
        return Situacao(self.em_avaliacao_com(self.tecnico_do_grupo))

    def situacao_avaliacao_do_gestor(self):
        return Situacao(self.em_avaliacao_com(self.gestor_do_grupo))

    def situacao_em_precificacao(self):
        return Situacao(self.criar_em_precificacao())

    def situacao_a_enviar(self):
        return Situacao(self.criar_a_enviar())

    def situacao_aguardando_aprovacao(self):
        return Situacao(self.criar_aguardando_aprovacao())

    def situacao_vencido(self):
        # Só com itens fixos, que têm o preço do catálogo.
        return self.vencido(self.criar_a_enviar())

    def situacao_vencido_com_avaliacao(self):
        return self.vencido(self.com_avaliacao_a_enviar())

    def situacao_reprovado(self):
        orcamento_id = self.criar_aguardando_aprovacao()
        self.reprovar(orcamento_id)
        return Situacao(orcamento_id)

    def situacao_reprovado_vencido_com_avaliacao(self):
        orcamento_id = self.com_avaliacao_a_enviar()
        self.registrar_envio(orcamento_id)
        self.reprovar(orcamento_id)
        return self.vencido(orcamento_id)

    def situacao_os_em_definicao(self):
        return Situacao(self.nova_ordem_servico().id)

    def situacao_os_do_tecnico(self):
        return self.ordem_servico_de(
            self.tecnico_do_grupo,
            "AGUARDANDO_EXECUCAO"
        )

    def situacao_os_do_gestor(self):
        return self.ordem_servico_de(
            self.gestor_do_grupo,
            "AGUARDANDO_EXECUCAO"
        )

    def situacao_os_do_tecnico_em_execucao(self):
        return self.ordem_servico_de(self.tecnico_do_grupo, "EM_EXECUCAO")

    def situacao_os_do_gestor_em_execucao(self):
        return self.ordem_servico_de(self.gestor_do_grupo, "EM_EXECUCAO")

    def situacao_os_do_tecnico_pausada(self):
        return self.ordem_servico_de(self.tecnico_do_grupo, "PAUSADA")

    def situacao_os_do_gestor_pausada(self):
        return self.ordem_servico_de(self.gestor_do_grupo, "PAUSADA")

    def situacao_os_do_tecnico_com_conclusao(self):
        return self.com_conclusao_salva(self.tecnico_do_grupo)

    def situacao_os_do_gestor_com_conclusao(self):
        return self.com_conclusao_salva(self.gestor_do_grupo)

    # Atalhos dos preparos

    def em_avaliacao_com(self, avaliador):
        orcamento_id = self.criar_em_definicao_tecnica()
        self.concluir_definicao(orcamento_id, avaliador=avaliador)
        return orcamento_id

    def com_avaliacao_a_enviar(self):
        # Um item fixo e um item por avaliação, já precificado.
        orcamento_id = self.criar_em_precificacao()
        self.concluir_precificacao(orcamento_id)
        return orcamento_id

    def vencido(self, orcamento_id):
        # A chamada acontece no dia seguinte ao fim da validade.
        validade = self.recarregar(orcamento_id).data_validade

        return Situacao(
            orcamento_id,
            instante_local(validade + timedelta(days=1))
        )

    def ordem_servico_de(self, tecnico, status):
        return Situacao(self.ordem_servico_em(status, tecnico=tecnico).id)

    def com_conclusao_salva(self, tecnico):
        situacao = self.ordem_servico_de(tecnico, "EM_EXECUCAO")

        self.assertResposta(self.salvar_conclusao(situacao.pk), 200)

        return situacao

    def trocar_senha_pendente(self, usuario):
        Colaborador.objects.filter(usuario=usuario).update(
            alterar_senha_pendente=True
        )

        return self.requisitar(
            None,
            "post",
            url("redefinir_senha_pendente"),
            {
                "username": usuario.username,
                "senha_atual": SENHA,
                "nova_senha": NOVA_SENHA,
                "confirmar_nova_senha": NOVA_SENHA,
            }
        )

    # Testes

    def test_rotas_publicas_atendem_cada_perfil_sem_token(self):
        # O login traz as permissões do grupo; o superusuário recebe todas.
        quantidades = {
            "gestor": 28,
            "atendente": 16,
            "técnico": 5,
            "superusuário": Permission.objects.count(),
        }

        for perfil, quantidade in quantidades.items():
            with self.subTest(perfil=perfil):
                usuario = self.usuario_do_perfil(perfil)
                usuario.set_password(SENHA)
                usuario.save()

                login = self.requisitar(
                    None,
                    "post",
                    url("gerar_token"),
                    {"username": usuario.username, "password": SENHA}
                )

                self.assertResposta(login, 200)
                self.assertEqual(
                    len(login.json()["usuario"]["permissoes"]),
                    quantidade
                )

                self.assertResposta(
                    self.requisitar(
                        None,
                        "post",
                        url("renovar_token"),
                        {"refresh": login.json()["refresh"]}
                    ),
                    200
                )
                self.assertResposta(
                    self.requisitar(
                        None,
                        "post",
                        url("verificar_token"),
                        {"token": login.json()["access"]}
                    ),
                    200
                )

                # A troca da senha pendente é só de quem tem colaborador.
                if perfil != "superusuário":
                    self.assertResposta(
                        self.trocar_senha_pendente(usuario),
                        200
                    )

    def test_matriz_de_clientes(self):
        self.conferir_matriz(MATRIZ_CLIENTES)

    def test_matriz_de_colaboradores(self):
        self.conferir_matriz(MATRIZ_COLABORADORES)

    def test_matriz_do_catalogo_de_servicos(self):
        self.conferir_matriz(MATRIZ_SERVICOS)

    def test_matriz_de_orcamentos(self):
        self.conferir_matriz(MATRIZ_ORCAMENTOS)

    def test_matriz_de_ordens_de_servico(self):
        self.conferir_matriz(MATRIZ_ORDENS_SERVICO)

    def test_matriz_do_inicio_e_dos_relatorios(self):
        self.conferir_matriz(MATRIZ_RELATORIOS)

    def test_listas_e_valores_por_perfil(self):
        orcamento_do_tecnico = self.em_avaliacao_com(self.tecnico_do_grupo)
        self.criar_em_avaliacao_tecnica()
        self.criar_a_enviar()

        # A OS do técnico nasce da aprovação, com os itens do orçamento.
        ordem_servico_do_tecnico = self.criar_ordem_servico_pela_aprovacao(
            com_avaliacao=True
        )
        self.assertResposta(
            self.definir(
                ordem_servico_do_tecnico.id,
                self.dados_definicao_ordem_servico(
                    tecnico=self.tecnico_do_grupo
                )
            ),
            200
        )
        self.ordem_servico_em("AGUARDANDO_EXECUCAO")
        self.nova_ordem_servico()

        todos_os_orcamentos = set(
            Orcamento.objects.values_list("id", flat=True)
        )
        todas_as_ordens_servico = set(
            OrdemServico.objects.values_list("id", flat=True)
        )

        for perfil in PERFIS[1:]:
            with self.subTest(perfil=perfil):
                usuario = self.usuario_do_perfil(perfil)

                # O gestor, o atendente e o superusuário veem tudo, com os
                # valores; o técnico, só o que é dele, sem os valores.
                ve_tudo = perfil != "técnico"

                orcamentos = self.ler(usuario, url("orcamentos-listar-criar"))

                self.assertEqual(
                    {orcamento["id"] for orcamento in orcamentos},
                    todos_os_orcamentos if ve_tudo else {orcamento_do_tecnico}
                )

                for orcamento in orcamentos:
                    self.assertEqual("valor_total" in orcamento, ve_tudo)

                detalhe = self.ler(
                    usuario,
                    url(
                        "orcamentos-detalhar-atualizar-rascunho",
                        orcamento_do_tecnico
                    )
                )

                self.assertEqual("valor_total" in detalhe, ve_tudo)

                # Serviço, quantidade e unidade continuam visíveis.
                for item in detalhe["itens"]:
                    self.assertEqual(
                        CAMPOS_VALOR_ITEM & set(item),
                        CAMPOS_VALOR_ITEM if ve_tudo else set()
                    )
                    self.assertLessEqual(
                        {"servico", "quantidade", "unidade_medida"},
                        set(item)
                    )

                servicos = self.ler(usuario, url("servicos-listar-criar"))
                servico = self.ler(
                    usuario,
                    url("servicos-detalhar-atualizar", self.servico_fixo.id)
                )

                for dados in [*servicos, servico]:
                    self.assertEqual("preco" in dados, ve_tudo)

                ordens_servico = self.ler(
                    usuario,
                    url("ordens-servico-listar")
                )

                self.assertEqual(
                    {ordem_servico["id"] for ordem_servico in ordens_servico},
                    (
                        todas_as_ordens_servico
                        if ve_tudo
                        else {ordem_servico_do_tecnico.id}
                    )
                )

                # A OS não mostra valores para nenhum perfil.
                detalhe_da_ordem_servico = self.ler(
                    usuario,
                    url("ordens-servico-detalhar", ordem_servico_do_tecnico.id)
                )

                self.assertNotIn("valor_total", detalhe_da_ordem_servico)
                self.assertTrue(detalhe_da_ordem_servico["itens"])

                for item in detalhe_da_ordem_servico["itens"]:
                    self.assertFalse(CAMPOS_VALOR_ITEM & set(item))

    def test_matriz_cobre_todas_as_rotas_da_api(self):
        # Uma rota nova sem linha na matriz, ou uma linha com uma rota que
        # não existe, aparece na diferença dos conjuntos.
        rotas_das_tabelas = {
            (linha.rota, linha.metodo)
            for matriz in MATRIZES
            for linha in matriz
        }

        self.assertEqual(rotas_da_api(), rotas_das_tabelas | ROTAS_PUBLICAS)

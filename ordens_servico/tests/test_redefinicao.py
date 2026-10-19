from datetime import timedelta

from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..models import HistoricoOrdemServico, OrdemServico
from .base import (
    MENSAGEM_SEM_PERMISSAO_DEFINICAO,
    OrdemServicoTestCase,
    criar_tecnico,
)


MENSAGEM_STATUS = (
    "Somente ordens de serviço com status Aguardando execução ou Pausada "
    "podem ser redefinidas."
)

MENSAGEM_SEM_MUDANCA = (
    "A redefinição precisa alterar o técnico responsável, a data prevista, "
    "a prioridade ou as observações."
)

MENSAGEM_DATA_ANTERIOR = (
    "A data prevista não pode ser anterior à data atual."
)


class RedefinirOrdemServicoTests(OrdemServicoTestCase):
    def setUp(self):
        self.data = hoje() + timedelta(days=2)
        self.ordem_servico = self.definida()

    def definida(self, status="AGUARDANDO_EXECUCAO"):
        return self.ordem_servico_em(
            status,
            data=self.data,
            observacoes_definicao="Levar escada."
        )

    def dados_esperados(self, **novos):
        # Os dados do registro quando só mudam os valores de novos.
        return {
            "tecnico_anterior": self.tecnico.id,
            "tecnico_anterior_nome": "Rafael Técnico",
            "tecnico_novo": self.tecnico.id,
            "tecnico_novo_nome": "Rafael Técnico",
            "data_prevista_anterior": self.data.isoformat(),
            "data_prevista_nova": self.data.isoformat(),
            "prioridade_anterior": "NORMAL",
            "prioridade_nova": "NORMAL",
            "observacoes_anteriores": "Levar escada.",
            "observacoes_novas": "Levar escada.",
            **novos,
        }

    def registro_da_redefinicao(self, ordem_servico):
        return HistoricoOrdemServico.objects.get(
            ordem_servico=ordem_servico,
            acao="REDEFINICAO"
        )

    def test_redefine_mantendo_o_status(self):
        nova_data = hoje() + timedelta(days=5)

        for status in ("AGUARDANDO_EXECUCAO", "PAUSADA"):
            with self.subTest(status):
                ordem_servico = self.definida(status)
                definido_em = OrdemServico.objects.get(
                    pk=ordem_servico.pk
                ).definido_em

                resposta = self.redefinir(ordem_servico.id, {
                    "descricao": "  Cliente pediu outra data.  ",
                    "tecnico_responsavel": self.gestor_executor.id,
                    "data_prevista": nova_data.isoformat(),
                    "prioridade": "URGENTE",
                    "observacoes_definicao": "Ligar antes.",
                })

                self.assertResposta(resposta, 200, {
                    "id": ordem_servico.id,
                    "status": status,
                    "detail": "Ordem de serviço redefinida com sucesso.",
                })

                ordem_servico = OrdemServico.objects.get(pk=ordem_servico.pk)
                self.assertEqual(
                    (
                        ordem_servico.status,
                        ordem_servico.tecnico_responsavel,
                        ordem_servico.data_prevista,
                        ordem_servico.prioridade,
                        ordem_servico.observacoes_definicao,
                        ordem_servico.definido_em,
                    ),
                    (
                        status,
                        self.gestor_executor,
                        nova_data,
                        "URGENTE",
                        "Ligar antes.",
                        definido_em,
                    )
                )

                registro = self.registro_da_redefinicao(ordem_servico)
                self.assertEqual(
                    (
                        registro.status_anterior,
                        registro.status_novo,
                        registro.usuario,
                        registro.descricao,
                        registro.dados,
                    ),
                    (
                        status,
                        status,
                        self.usuario_definicao_ordem_servico,
                        "Cliente pediu outra data.",
                        self.dados_esperados(
                            tecnico_novo=self.gestor_executor.id,
                            tecnico_novo_nome="Gabriela Gestora",
                            data_prevista_nova=nova_data.isoformat(),
                            prioridade_nova="URGENTE",
                            observacoes_novas="Ligar antes.",
                        ),
                    )
                )

    def test_so_as_observacoes_contam_como_mudanca(self):
        # As observações são as instruções para o técnico: corrigi-las,
        # inclusive apagando, já é uma redefinição.
        for descricao, observacoes in (
            ("alteradas", "Levar escada e extensão."),
            ("apagadas", ""),
        ):
            with self.subTest(descricao):
                ordem_servico = self.definida()

                resposta = self.redefinir(ordem_servico.id, {
                    "descricao": "Corrigir as instruções.",
                    "observacoes_definicao": observacoes,
                })

                self.assertResposta(resposta, 200)
                self.assertEqual(
                    OrdemServico.objects.get(
                        pk=ordem_servico.pk
                    ).observacoes_definicao,
                    observacoes
                )

                registro = self.registro_da_redefinicao(ordem_servico)
                self.assertEqual(
                    (registro.descricao, registro.dados),
                    (
                        "Corrigir as instruções.",
                        self.dados_esperados(observacoes_novas=observacoes),
                    )
                )

    def test_status_errado_vem_antes_da_permissao(self):
        # Em execução, é preciso pausar antes de redefinir.
        for status in ("DEFINICAO", "EM_EXECUCAO", "CONCLUIDA", "CANCELADA"):
            ordem_servico = self.definida(status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.usuario_definicao_ordem_servico,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.redefinir(
                        ordem_servico.id,
                        {
                            "descricao": "Cliente pediu urgência.",
                            "prioridade": "URGENTE",
                        },
                        usuario=usuario
                    )

                    self.assertResposta(resposta, 400, {
                        "non_field_errors": [MENSAGEM_STATUS]
                    })
                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_descricao_ausente_em_branco_ou_longa_e_recusada(self):
        antes = self.estado(self.ordem_servico.id)

        casos = [
            (
                "ausente",
                {"prioridade": "URGENTE"},
                "Este campo é obrigatório.",
            ),
            (
                "em branco",
                {"descricao": "   ", "prioridade": "URGENTE"},
                "Este campo não pode estar em branco.",
            ),
            (
                "longa",
                {"descricao": "x" * 501, "prioridade": "URGENTE"},
                "Certifique-se de que este campo não tenha mais de "
                "500 caracteres.",
            ),
        ]

        for descricao, dados, mensagem in casos:
            with self.subTest(descricao):
                self.assertResposta(
                    self.redefinir(self.ordem_servico.id, dados),
                    400,
                    {"descricao": [mensagem]}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_sem_mudanca_e_recusada(self):
        antes = self.estado(self.ordem_servico.id)

        casos = [
            ("nada enviado", {"descricao": "Teste"}),
            (
                "tudo igual ao atual",
                {
                    "descricao": "Teste",
                    "tecnico_responsavel": self.tecnico.id,
                    "data_prevista": self.data.isoformat(),
                    "prioridade": "NORMAL",
                    "observacoes_definicao": "Levar escada.",
                },
            ),
            (
                "observações iguais sem os espaços das pontas",
                {
                    "descricao": "Teste",
                    "observacoes_definicao": "  Levar escada.  ",
                },
            ),
        ]

        for descricao, dados in casos:
            with self.subTest(descricao):
                self.assertResposta(
                    self.redefinir(self.ordem_servico.id, dados),
                    400,
                    {"non_field_errors": [MENSAGEM_SEM_MUDANCA]}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_data_alterada_para_antes_de_hoje_e_recusada(self):
        antes = self.estado(self.ordem_servico.id)

        resposta = self.redefinir(self.ordem_servico.id, {
            "descricao": "Cliente pediu outra data.",
            "data_prevista": (hoje() - timedelta(days=1)).isoformat(),
        })

        self.assertResposta(resposta, 400, {
            "data_prevista": [MENSAGEM_DATA_ANTERIOR]
        })
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_data_mantida_ja_vencida_e_aceita(self):
        # A data prevista é planejamento: só é conferida quando muda.
        casos = [
            (
                "omitida",
                {
                    "descricao": "Cliente pediu urgência.",
                    "prioridade": "URGENTE",
                },
            ),
            (
                "reenviada igual",
                {
                    "descricao": "A urgência passou.",
                    "prioridade": "NORMAL",
                    "data_prevista": self.data.isoformat(),
                },
            ),
        ]

        with relogio_em(instante_local(self.data + timedelta(days=1))):
            for descricao, dados in casos:
                with self.subTest(descricao):
                    self.assertResposta(
                        self.redefinir(self.ordem_servico.id, dados),
                        200
                    )
                    self.assertEqual(
                        OrdemServico.objects.get(
                            pk=self.ordem_servico.pk
                        ).data_prevista,
                        self.data
                    )

    def test_guarda_da_ordem_servico_sem_tecnico_ou_sem_data(self):
        # Pela API, a OS aguardando execução sempre tem técnico e data
        # prevista; a guarda evita um erro 500 com um dado inconsistente.
        casos = [
            (
                "sem técnico",
                self.nova_ordem_servico(
                    status="AGUARDANDO_EXECUCAO",
                    data_prevista=self.data
                ),
                {"tecnico_responsavel": ["Informe o técnico responsável."]},
            ),
            (
                "sem data",
                self.nova_ordem_servico(
                    status="AGUARDANDO_EXECUCAO",
                    tecnico_responsavel=self.tecnico
                ),
                {"data_prevista": ["Informe a data prevista."]},
            ),
        ]

        for descricao, ordem_servico, erro in casos:
            with self.subTest(descricao):
                resposta = self.redefinir(ordem_servico.id, {
                    "descricao": "Cliente pediu urgência.",
                    "prioridade": "URGENTE",
                })

                self.assertResposta(resposta, 400, erro)

    def test_permissao_vem_antes_das_regras(self):
        antes = self.estado(self.ordem_servico.id)
        atendente = criar_tecnico("Atendente", cargo="ATENDENTE")

        casos = [
            (
                "técnico inelegível",
                {
                    "descricao": "Troca de técnico.",
                    "tecnico_responsavel": atendente.id,
                },
            ),
            (
                "data anterior a hoje",
                {
                    "descricao": "Cliente pediu outra data.",
                    "data_prevista": (
                        hoje() - timedelta(days=1)
                    ).isoformat(),
                },
            ),
            ("nada mudou", {"descricao": "Teste"}),
        ]

        for descricao, dados in casos:
            with self.subTest(descricao):
                resposta = self.redefinir(
                    self.ordem_servico.id,
                    dados,
                    usuario=self.usuario_sem_permissao
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_DEFINICAO
                })

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        ordem_servico = self.definida("CONCLUIDA")

        casos = [
            (
                "sem descrição",
                {"prioridade": "URGENTE"},
                {"descricao": ["Este campo é obrigatório."]},
            ),
            (
                "técnico que não é número",
                {"descricao": "Teste", "tecnico_responsavel": "abc"},
                {"tecnico_responsavel": ["Um número inteiro válido é exigido."]},
            ),
            (
                "data em outro formato",
                {"descricao": "Teste", "data_prevista": "25/10/2026"},
                {
                    "data_prevista": [
                        "Formato inválido para data. Use um dos formatos "
                        "a seguir: YYYY-MM-DD."
                    ]
                },
            ),
        ]

        for descricao, dados, erro in casos:
            with self.subTest(descricao):
                resposta = self.redefinir(
                    ordem_servico.id,
                    dados,
                    usuario=self.usuario_sem_permissao
                )

                self.assertResposta(resposta, 400, erro)

    def test_sem_permissao_e_recusado_com_403(self):
        antes = self.estado(self.ordem_servico.id)

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta_ordem_servico,
            self.usuario_cancelamento_ordem_servico,
            self.tecnico.usuario,
            self.usuario_decisao,
        ):
            with self.subTest(usuario.username):
                resposta = self.redefinir(
                    self.ordem_servico.id,
                    {
                        "descricao": "Cliente pediu urgência.",
                        "prioridade": "URGENTE",
                    },
                    usuario=usuario
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_DEFINICAO
                })

        self.assertNaoMudou(self.ordem_servico.id, antes)

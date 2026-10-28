from datetime import time, timedelta

from colaboradores.models import Colaborador
from orcamentos.tests.base import hoje, instante_local, relogio_em, url

from ..enums import MotivoPausaEnum
from ..models import HistoricoOrdemServico, OrdemServico
from .base import (
    MENSAGEM_SEM_PERMISSAO_EXECUCAO,
    MENSAGEM_SEM_PERMISSAO_PAUSA,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    permissoes_ordem_servico,
)
from .test_elegibilidade import tecnicos_inelegiveis


MENSAGEM_STATUS = (
    "Somente ordens de serviço com status Em execução podem ser pausadas."
)

MENSAGEM_NAO_RESPONSAVEL = (
    "Somente o técnico responsável pode pausar esta ordem de serviço."
)

MENSAGEM_OUTRO = (
    "Descreva o motivo da pausa quando a opção Outro for selecionada."
)

MENSAGEM_PAUSA_GESTOR_NAO_RESPONSAVEL = (
    "A descrição é obrigatória na pausa feita por quem não é o técnico "
    "responsável."
)


class PausarOrdemServicoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.ordem_servico_em("EM_EXECUCAO")

    def registro_da_pausa(self, ordem_servico):
        return HistoricoOrdemServico.objects.get(
            ordem_servico=ordem_servico,
            acao="PAUSA"
        )

    def pausa_gestor_nao_responsavel(self, ordem_servico_id, dados):
        return self.pausar(
            ordem_servico_id,
            dados,
            usuario=self.usuario_definicao_ordem_servico
        )

    def test_tecnico_pausa_e_registra_no_historico(self):
        instante = instante_local(hoje() + timedelta(days=1), time(10, 0))

        with relogio_em(instante):
            resposta = self.pausar(self.ordem_servico.id, {
                "motivo_pausa": "FALTA_MATERIAL",
                "descricao": "  Faltou disjuntor.  ",
            })

        self.assertResposta(resposta, 200, {
            "id": self.ordem_servico.id,
            "status": "PAUSADA",
            "detail": "Ordem de serviço pausada com sucesso.",
        })
        self.assertEqual(
            OrdemServico.objects.get(pk=self.ordem_servico.pk).status,
            "PAUSADA"
        )

        registro = self.registro_da_pausa(self.ordem_servico)
        self.assertEqual(
            (
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
                registro.registrado_em,
                registro.motivo_pausa,
                registro.descricao,
                registro.dados,
            ),
            (
                "EM_EXECUCAO",
                "PAUSADA",
                self.tecnico.usuario,
                instante,
                "FALTA_MATERIAL",
                "Faltou disjuntor.",
                {"pausa_gestor_nao_responsavel": False},
            )
        )

    def test_tecnico_pausa_sem_descricao_com_os_motivos_que_nao_sao_outro(
        self
    ):
        for motivo in MotivoPausaEnum:
            if motivo is MotivoPausaEnum.OUTRO:
                continue

            with self.subTest(motivo.value):
                ordem_servico = self.ordem_servico_em("EM_EXECUCAO")

                self.assertResposta(
                    self.pausar(
                        ordem_servico.id,
                        {"motivo_pausa": motivo.value}
                    ),
                    200
                )

                registro = self.registro_da_pausa(ordem_servico)
                self.assertEqual(
                    (registro.motivo_pausa, registro.descricao),
                    (motivo.value, "")
                )

    def test_outro_sem_descricao_recebe_a_mensagem_da_regra(self):
        # Ausente, vazia ou só com espaços, a descrição recebe a mensagem
        # da regra, e não a do campo em branco.
        antes = self.estado(self.ordem_servico.id)

        for descricao, dados in (
            ("ausente", {"motivo_pausa": "OUTRO"}),
            ("vazia", {"motivo_pausa": "OUTRO", "descricao": ""}),
            ("só com espaços", {"motivo_pausa": "OUTRO", "descricao": "   "}),
        ):
            with self.subTest(descricao):
                self.assertResposta(
                    self.pausar(self.ordem_servico.id, dados),
                    400,
                    {"descricao": [MENSAGEM_OUTRO]}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

        resposta = self.pausar(self.ordem_servico.id, {
            "motivo_pausa": "OUTRO",
            "descricao": "Cliente pediu para parar.",
        })

        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.registro_da_pausa(self.ordem_servico).descricao,
            "Cliente pediu para parar."
        )

    def test_gestor_nao_responsavel_pausa_com_o_tecnico_elegivel_indisponivel(
        self
    ):
        # O técnico continua elegível, mas está indisponível: sem contato,
        # acidentado ou passando mal. Um gestor que não é o técnico
        # responsável pausa no lugar dele, com o motivo desse caso, e o
        # histórico registra quem pausou.
        self.assertEqual(
            OrdemServico.objects.get(
                pk=self.ordem_servico.pk
            ).tecnico_responsavel,
            self.tecnico
        )
        resposta = self.como(self.usuario_escolha_tecnico).get(
            url("ordens-servico-tecnicos-elegiveis")
        )

        self.assertResposta(resposta, 200)
        self.assertIn(
            self.tecnico.id,
            [tecnico["id"] for tecnico in resposta.json()]
        )

        instante = instante_local(hoje() + timedelta(days=1), time(11, 0))

        with relogio_em(instante):
            resposta = self.pausa_gestor_nao_responsavel(
                self.ordem_servico.id,
                {
                    "motivo_pausa": "INDISPONIBILIDADE_TECNICO",
                    "descricao": "  O técnico não atende o telefone.  ",
                }
            )

        self.assertResposta(resposta, 200, {
            "id": self.ordem_servico.id,
            "status": "PAUSADA",
            "detail": "Ordem de serviço pausada com sucesso.",
        })

        # A pausa não troca o técnico: isso fica para a redefinição.
        ordem_servico = OrdemServico.objects.get(pk=self.ordem_servico.pk)
        self.assertEqual(
            (ordem_servico.status, ordem_servico.tecnico_responsavel),
            ("PAUSADA", self.tecnico)
        )

        registro = self.registro_da_pausa(self.ordem_servico)
        self.assertEqual(
            (
                registro.status_anterior,
                registro.status_novo,
                registro.usuario,
                registro.registrado_em,
                registro.motivo_pausa,
                registro.descricao,
                registro.dados,
            ),
            (
                "EM_EXECUCAO",
                "PAUSADA",
                self.usuario_definicao_ordem_servico,
                instante,
                "INDISPONIBILIDADE_TECNICO",
                "O técnico não atende o telefone.",
                {"pausa_gestor_nao_responsavel": True},
            )
        )

        pausa = self.historico_ordem_servico(self.ordem_servico.id)[-1]
        self.assertEqual(
            (
                pausa["acao"],
                pausa["usuario"],
                pausa["usuario_nome"],
                pausa["dados"],
            ),
            (
                "PAUSA",
                self.usuario_definicao_ordem_servico.id,
                "Definição OS",
                {"pausa_gestor_nao_responsavel": True},
            )
        )

    def test_gestor_nao_responsavel_pausa_com_o_tecnico_inelegivel(self):
        # A pausa pelo gestor não responsável não confere a elegibilidade do
        # técnico, porque existe para quando ele não pode pausar.
        for descricao, tecnico, _ in tecnicos_inelegiveis():
            with self.subTest(descricao):
                ordem_servico = self.nova_ordem_servico(
                    status="EM_EXECUCAO",
                    tecnico_responsavel=tecnico,
                    data_prevista=hoje()
                )

                resposta = self.pausa_gestor_nao_responsavel(
                    ordem_servico.id,
                    {
                        "motivo_pausa": "INDISPONIBILIDADE_TECNICO",
                        "descricao": "O técnico não tem como pausar.",
                    }
                )

                self.assertResposta(resposta, 200)
                self.assertEqual(
                    self.registro_da_pausa(ordem_servico).dados,
                    {"pausa_gestor_nao_responsavel": True}
                )

    def test_gestor_nao_responsavel_sem_descricao_recebe_a_mensagem_da_regra(
        self
    ):
        # Com qualquer motivo, e com a descrição ausente, vazia ou só com
        # espaços, a mensagem é a da regra, e não a do campo em branco.
        antes = self.estado(self.ordem_servico.id)

        for motivo in ("FIM_EXPEDIENTE", "OUTRO"):
            for descricao, extra in (
                ("ausente", {}),
                ("vazia", {"descricao": ""}),
                ("só com espaços", {"descricao": "   "}),
            ):
                with self.subTest(motivo=motivo, descricao=descricao):
                    self.assertResposta(
                        self.pausa_gestor_nao_responsavel(
                            self.ordem_servico.id,
                            {"motivo_pausa": motivo, **extra}
                        ),
                        400,
                        {"descricao": [MENSAGEM_PAUSA_GESTOR_NAO_RESPONSAVEL]}
                    )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        ordem_servico = self.ordem_servico_em("CONCLUIDA")

        casos = [
            (
                "motivo ausente",
                {},
                {"motivo_pausa": ["Este campo é obrigatório."]},
            ),
            (
                "motivo inválido",
                {"motivo_pausa": "PARADA"},
                {"motivo_pausa": ['"PARADA" não é um escolha válida.']},
            ),
            (
                "motivo vazio",
                {"motivo_pausa": ""},
                {"motivo_pausa": ['"" não é um escolha válida.']},
            ),
            (
                "descrição longa",
                {"motivo_pausa": "OUTRO", "descricao": "x" * 501},
                {
                    "descricao": [
                        "Certifique-se de que este campo não tenha mais de "
                        "500 caracteres."
                    ]
                },
            ),
        ]

        for descricao, dados, erro in casos:
            for usuario in (
                self.tecnico.usuario,
                self.usuario_sem_permissao,
            ):
                with self.subTest(descricao, usuario=usuario.username):
                    self.assertResposta(
                        self.pausar(ordem_servico.id, dados, usuario=usuario),
                        400,
                        erro
                    )

    def test_status_errado_vem_antes_da_permissao(self):
        # Também antes da regra da descrição.
        for status in (
            "DEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "PAUSADA",
            "CONCLUIDA",
            "CANCELADA",
        ):
            ordem_servico = self.ordem_servico_em(status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.tecnico.usuario,
                self.usuario_definicao_ordem_servico,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.pausar(
                        ordem_servico.id,
                        {"motivo_pausa": "OUTRO"},
                        usuario=usuario
                    )

                    # Sem técnico, em definição ou cancelada antes da
                    # definição, a OS fica fora do que o técnico vê.
                    if (
                        usuario == self.tecnico.usuario
                        and ordem_servico.tecnico_responsavel_id is None
                    ):
                        self.assertResposta(
                            resposta,
                            404,
                            ORDEM_SERVICO_NAO_ENCONTRADA
                        )
                    else:
                        self.assertResposta(
                            resposta,
                            400,
                            {"non_field_errors": [MENSAGEM_STATUS]}
                        )

                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_sem_permissao_e_recusado_com_403(self):
        antes = self.estado(self.ordem_servico.id)

        casos = [
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_PAUSA),
            (self.usuario_consulta_ordem_servico, MENSAGEM_SEM_PERMISSAO_PAUSA),
            (
                self.usuario_cancelamento_ordem_servico,
                MENSAGEM_SEM_PERMISSAO_PAUSA,
            ),
            (self.usuario_decisao, MENSAGEM_SEM_PERMISSAO_PAUSA),
            # Outro técnico, com a permissão de execução e sem a de definir.
            (self.gestor_executor.usuario, MENSAGEM_NAO_RESPONSAVEL),
        ]

        for usuario, mensagem in casos:
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.pausar(self.ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": mensagem}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_tecnico_responsavel_sem_a_permissao_de_execucao_e_recusado(self):
        self.usuario_do_tecnico(
            self.ordem_servico.id
        ).user_permissions.clear()
        antes = self.estado(self.ordem_servico.id)

        self.assertResposta(
            self.pausar(self.ordem_servico.id),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_permissao_vem_antes_das_regras_do_corpo(self):
        # Quem não pode pausar recebe 403, mesmo com o técnico inelegível e
        # com o motivo Outro sem descrição.
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)
        antes = self.estado(self.ordem_servico.id)

        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_PAUSA),
            (self.gestor_executor.usuario, MENSAGEM_NAO_RESPONSAVEL),
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.pausar(
                        self.ordem_servico.id,
                        {"motivo_pausa": "OUTRO"},
                        usuario=usuario
                    ),
                    403,
                    {"detail": mensagem}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_tecnico_responsavel_que_tambem_define_pausa_como_tecnico(self):
        # O técnico responsável pausa sempre como técnico, mesmo que também
        # possa definir ordens de serviço: sem descrição, fora o motivo
        # Outro, e sem a marca da pausa pelo gestor não responsável.
        ordem_servico = self.ordem_servico_em(
            "EM_EXECUCAO",
            tecnico=self.gestor_executor
        )
        self.usuario_do_tecnico(ordem_servico.id).user_permissions.add(
            *permissoes_ordem_servico("definir_ordem_servico")
        )

        self.assertResposta(self.pausar(ordem_servico.id), 200)
        self.assertEqual(
            self.registro_da_pausa(ordem_servico).dados,
            {"pausa_gestor_nao_responsavel": False}
        )

    def test_tecnico_responsavel_inelegivel_nao_faz_a_pausa_de_excecao(self):
        # Pela mesma regra, o gestor executor que perdeu a elegibilidade
        # não faz a pausa de exceção na própria OS: outro usuário que define
        # as ordens de serviço pausa por ele.
        ordem_servico = self.ordem_servico_em(
            "EM_EXECUCAO",
            tecnico=self.gestor_executor
        )
        self.usuario_do_tecnico(ordem_servico.id).user_permissions.add(
            *permissoes_ordem_servico("definir_ordem_servico")
        )
        Colaborador.objects.filter(
            pk=self.gestor_executor.pk
        ).update(ativo=False)
        antes = self.estado(ordem_servico.id)

        self.assertResposta(
            self.pausar(ordem_servico.id, {
                "motivo_pausa": "INDISPONIBILIDADE_TECNICO",
                "descricao": "Vou me afastar.",
            }),
            400,
            {"tecnico_responsavel": ["O técnico está inativo."]}
        )
        self.assertNaoMudou(ordem_servico.id, antes)

        self.assertResposta(
            self.pausa_gestor_nao_responsavel(ordem_servico.id, {
                "motivo_pausa": "INDISPONIBILIDADE_TECNICO",
                "descricao": "O gestor executor foi afastado.",
            }),
            200
        )

    def test_tecnico_anterior_depois_da_redefinicao_nao_pausa(self):
        # A troca de técnico acontece na pausa; depois da retomada pelo novo
        # técnico, o anterior não pausa mais.
        ordem_servico = self.ordem_servico_em("PAUSADA")
        self.assertResposta(
            self.redefinir(ordem_servico.id, {
                "descricao": "Troca de técnico.",
                "tecnico_responsavel": self.gestor_executor.id,
            }),
            200
        )
        self.assertResposta(self.continuar(ordem_servico.id), 200)
        antes = self.estado(ordem_servico.id)

        # O técnico anterior deixa de ver a OS.
        self.assertResposta(
            self.pausar(ordem_servico.id, usuario=self.tecnico.usuario),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertNaoMudou(ordem_servico.id, antes)

        self.assertResposta(self.pausar(ordem_servico.id), 200)

    def test_ordem_servico_sem_tecnico_so_e_pausada_pelo_gestor_nao_responsavel(
        self
    ):
        # Pela API, a OS em execução sempre tem técnico. Sem ele, ninguém é
        # o técnico responsável, e só a pausa pelo gestor não responsável é
        # aceita. Quem vê a OS e só pode executar recebe 403, e não 500; o
        # técnico, que não a vê, recebe 404.
        ordem_servico = self.nova_ordem_servico(
            status="EM_EXECUCAO",
            data_prevista=hoje()
        )

        self.assertResposta(
            self.pausar(
                ordem_servico.id,
                usuario=self.gestor_executor.usuario
            ),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL}
        )
        self.assertResposta(
            self.pausar(ordem_servico.id, usuario=self.tecnico.usuario),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertResposta(
            self.pausa_gestor_nao_responsavel(ordem_servico.id, {
                "motivo_pausa": "OUTRO",
                "descricao": "OS sem técnico responsável.",
            }),
            200
        )

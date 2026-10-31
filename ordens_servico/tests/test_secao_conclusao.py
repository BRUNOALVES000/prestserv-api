from datetime import time, timedelta

from django.utils import timezone

from colaboradores.models import Colaborador
from orcamentos.tests.base import hoje, instante_local, relogio_em, url

from ..models import ConclusaoOrdemServico, OrdemServico
from .base import (
    DESCRICAO_SOLUCAO,
    MENSAGEM_SEM_PERMISSAO_EXECUCAO,
    ORDEM_SERVICO_NAO_ENCONTRADA,
    OrdemServicoTestCase,
    criar_tecnico,
    permissoes_ordem_servico,
)


CAMPOS_CONCLUSAO = {
    "descricao_solucao",
    "observacoes",
    "atualizado_em",
    "atualizado_por",
    "atualizado_por_nome",
}

MENSAGEM_STATUS = (
    "Somente ordens de serviço com status Em execução ou Pausada podem ter "
    "a Conclusão preenchida."
)

MENSAGEM_NAO_RESPONSAVEL = (
    "Somente o técnico responsável pode preencher a Conclusão desta ordem "
    "de serviço."
)


def data_hora_local(instante):
    return timezone.localtime(instante).isoformat()


class LeituraConclusaoTests(OrdemServicoTestCase):
    def test_campos_e_conclusao_vazia_depois_da_criacao(self):
        # A Conclusão nasce vazia com a OS, na aprovação do orçamento.
        ordem_servico = self.criar_ordem_servico_pela_aprovacao()

        conclusao = self.conclusao_ordem_servico(ordem_servico.id)

        self.assertEqual(set(conclusao), CAMPOS_CONCLUSAO)
        self.assertEqual(conclusao, {
            "descricao_solucao": "",
            "observacoes": "",
            "atualizado_em": None,
            "atualizado_por": None,
            "atualizado_por_nome": None,
        })

    def test_conclusao_salva(self):
        ordem_servico = self.ordem_servico_em("EM_EXECUCAO")
        instante = instante_local(hoje() + timedelta(days=1), time(10, 0))

        with relogio_em(instante):
            self.assertResposta(
                self.salvar_conclusao(ordem_servico.id, {
                    "descricao_solucao": "Troca do disjuntor.",
                    "observacoes": "Cliente acompanhou o serviço.",
                }),
                200
            )

        conclusao = self.conclusao_ordem_servico(ordem_servico.id)

        self.assertEqual(conclusao, {
            "descricao_solucao": "Troca do disjuntor.",
            "observacoes": "Cliente acompanhou o serviço.",
            "atualizado_em": data_hora_local(instante),
            "atualizado_por": self.tecnico.usuario.id,
            "atualizado_por_nome": "Rafael Técnico",
        })
        self.assertTrue(conclusao["atualizado_em"].endswith("-03:00"))

    def test_leitura_em_qualquer_status(self):
        for status in (
            "DEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "EM_EXECUCAO",
            "PAUSADA",
            "CONCLUIDA",
            "CANCELADA",
        ):
            with self.subTest(status):
                ordem_servico = self.ordem_servico_em(status)

                conclusao = self.conclusao_ordem_servico(ordem_servico.id)

                self.assertEqual(set(conclusao), CAMPOS_CONCLUSAO)
                self.assertEqual(
                    conclusao["descricao_solucao"],
                    DESCRICAO_SOLUCAO if status == "CONCLUIDA" else ""
                )

    def test_nome_de_quem_salvou(self):
        # A mesma regra dos demais nomes de usuário da API: o nome do
        # colaborador; sem colaborador, o first_name; sem ele, o username.
        ordem_servico = self.nova_ordem_servico()

        casos = [
            ("nome do colaborador", self.usuario_avaliador, "Carlos Técnico"),
            ("first_name", self.usuario_decisao, "Decisão"),
            ("username", self.superusuario, "admin@prestserv.test"),
        ]

        for descricao, usuario, nome in casos:
            with self.subTest(descricao):
                ConclusaoOrdemServico.objects.filter(
                    ordem_servico=ordem_servico
                ).update(atualizado_por=usuario)

                conclusao = self.conclusao_ordem_servico(ordem_servico.id)

                self.assertEqual(
                    (
                        conclusao["atualizado_por"],
                        conclusao["atualizado_por_nome"],
                    ),
                    (usuario.id, nome)
                )


class SalvarConclusaoTests(OrdemServicoTestCase):
    def setUp(self):
        self.ordem_servico = self.ordem_servico_em("EM_EXECUCAO")

    def conclusao(self, ordem_servico_id=None):
        return ConclusaoOrdemServico.objects.get(
            ordem_servico_id=ordem_servico_id or self.ordem_servico.id
        )

    def test_salva_em_execucao_e_na_pausa(self):
        # O técnico responsável só tem a permissão de execução: a edição não
        # exige view_ordemservico nem change_ordemservico.
        instante = instante_local(hoje() + timedelta(days=1), time(10, 0))

        for status in ("EM_EXECUCAO", "PAUSADA"):
            with self.subTest(status):
                ordem_servico = self.ordem_servico_em(status)

                with relogio_em(instante):
                    resposta = self.salvar_conclusao(ordem_servico.id, {
                        "descricao_solucao": "Troca do disjuntor.",
                        "observacoes": "Cliente acompanhou o serviço.",
                    })

                self.assertResposta(resposta, 200, {
                    "descricao_solucao": "Troca do disjuntor.",
                    "observacoes": "Cliente acompanhou o serviço.",
                    "atualizado_em": data_hora_local(instante),
                    "atualizado_por": self.tecnico.usuario.id,
                    "atualizado_por_nome": "Rafael Técnico",
                })

                conclusao = self.conclusao(ordem_servico.id)
                self.assertEqual(
                    (
                        conclusao.descricao_solucao,
                        conclusao.observacoes,
                        conclusao.atualizado_em,
                        conclusao.atualizado_por,
                    ),
                    (
                        "Troca do disjuntor.",
                        "Cliente acompanhou o serviço.",
                        instante,
                        self.tecnico.usuario,
                    )
                )

                # O salvamento não muda o status.
                self.assertEqual(
                    OrdemServico.objects.get(pk=ordem_servico.pk).status,
                    status
                )

    def test_apara_os_espacos_das_pontas(self):
        # As quebras de linha do meio do texto ficam.
        resposta = self.salvar_conclusao(self.ordem_servico.id, {
            "descricao_solucao": "  Troca do disjuntor.\nReaperto do quadro.\n",
            "observacoes": "\t Cliente acompanhou.  ",
        })

        self.assertResposta(resposta, 200)

        conclusao = self.conclusao()
        self.assertEqual(
            (conclusao.descricao_solucao, conclusao.observacoes),
            ("Troca do disjuntor.\nReaperto do quadro.", "Cliente acompanhou.")
        )
        self.assertEqual(
            (
                resposta.json()["descricao_solucao"],
                resposta.json()["observacoes"],
            ),
            (conclusao.descricao_solucao, conclusao.observacoes)
        )

    def test_tamanhos_maximos(self):
        # O limite vale depois de aparar os espaços das pontas.
        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id, {
                "descricao_solucao": " " + "d" * 2000 + " ",
                "observacoes": " " + "o" * 1000 + " ",
            }),
            200
        )

        conclusao = self.conclusao()
        self.assertEqual(
            (len(conclusao.descricao_solucao), len(conclusao.observacoes)),
            (2000, 1000)
        )

        antes = self.estado(self.ordem_servico.id)

        casos = [
            (
                "descrição longa",
                {"descricao_solucao": "d" * 2001},
                {
                    "descricao_solucao": [
                        "Certifique-se de que este campo não tenha mais de "
                        "2000 caracteres."
                    ]
                },
            ),
            (
                "observações longas",
                {"observacoes": "o" * 1001},
                {
                    "observacoes": [
                        "Certifique-se de que este campo não tenha mais de "
                        "1000 caracteres."
                    ]
                },
            ),
            (
                "descrição nula",
                {"descricao_solucao": None},
                {"descricao_solucao": ["Este campo não pode ser nulo."]},
            ),
            (
                "observações nulas",
                {"observacoes": None},
                {"observacoes": ["Este campo não pode ser nulo."]},
            ),
        ]

        for descricao, dados, erro in casos:
            with self.subTest(descricao):
                self.assertResposta(
                    self.salvar_conclusao(self.ordem_servico.id, dados),
                    400,
                    erro
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_texto_vazio_e_aceito(self):
        # É um rascunho: o técnico pode apagar o que tinha escrito.
        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id, {
                "descricao_solucao": "Troca do disjuntor.",
                "observacoes": "Cliente acompanhou.",
            }),
            200
        )

        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id, {
                "descricao_solucao": "",
                "observacoes": "   ",
            }),
            200
        )

        conclusao = self.conclusao()
        self.assertEqual(
            (conclusao.descricao_solucao, conclusao.observacoes),
            ("", "")
        )

    def test_campo_ausente_fica_como_estava(self):
        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id, {
                "descricao_solucao": "Troca do disjuntor.",
                "observacoes": "Cliente acompanhou.",
            }),
            200
        )

        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id, {
                "observacoes": "Voltar em 30 dias.",
            }),
            200
        )

        conclusao = self.conclusao()
        self.assertEqual(
            (conclusao.descricao_solucao, conclusao.observacoes),
            ("Troca do disjuntor.", "Voltar em 30 dias.")
        )

        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id, {
                "descricao_solucao": "Troca do disjuntor e do DR.",
            }),
            200
        )

        conclusao = self.conclusao()
        self.assertEqual(
            (conclusao.descricao_solucao, conclusao.observacoes),
            ("Troca do disjuntor e do DR.", "Voltar em 30 dias.")
        )

    def test_salvar_sem_mudanca_atualiza_a_data(self):
        # Salvar de novo não é erro, inclusive com o corpo vazio: a data e o
        # autor são os do último salvamento da Conclusão inteira.
        dia = hoje() + timedelta(days=1)
        dados = {"descricao_solucao": "Troca do disjuntor."}

        for hora, corpo in (
            (time(10, 0), dados),
            (time(11, 0), dados),
            (time(12, 0), {}),
        ):
            instante = instante_local(dia, hora)

            with relogio_em(instante):
                resposta = self.salvar_conclusao(self.ordem_servico.id, corpo)

            with self.subTest(hora=hora.isoformat(), corpo=corpo):
                self.assertResposta(resposta, 200)
                self.assertEqual(
                    resposta.json()["atualizado_em"],
                    data_hora_local(instante)
                )

                conclusao = self.conclusao()
                self.assertEqual(
                    (
                        conclusao.descricao_solucao,
                        conclusao.atualizado_em,
                        conclusao.atualizado_por,
                    ),
                    ("Troca do disjuntor.", instante, self.tecnico.usuario)
                )

    def test_salvar_nao_grava_registro_no_historico(self):
        historico = self.historico_ordem_servico(self.ordem_servico.id)

        for dados in (
            {"descricao_solucao": "Troca do disjuntor."},
            {"observacoes": "Cliente acompanhou."},
            {},
        ):
            self.assertResposta(
                self.salvar_conclusao(self.ordem_servico.id, dados),
                200
            )

        self.assertEqual(
            self.historico_ordem_servico(self.ordem_servico.id),
            historico
        )

    def test_status_errado_vem_antes_da_permissao(self):
        for status in (
            "DEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "CONCLUIDA",
            "CANCELADA",
        ):
            ordem_servico = self.ordem_servico_em(status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.tecnico.usuario,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    resposta = self.salvar_conclusao(
                        ordem_servico.id,
                        {"descricao_solucao": "Troca do disjuntor."},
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
        # Inclusive quem pode definir as ordens de serviço: na Conclusão, não
        # há a exceção da pausa pelo gestor não responsável.
        antes = self.estado(self.ordem_servico.id)

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta_ordem_servico,
            self.usuario_definicao_ordem_servico,
            self.usuario_cancelamento_ordem_servico,
            self.usuario_decisao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.salvar_conclusao(
                        self.ordem_servico.id,
                        usuario=usuario
                    ),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_com_a_permissao_sem_ser_o_tecnico_responsavel_e_recusado(self):
        # A permissão de execução sozinha não basta, nem somada à de definir
        # as ordens de serviço. O superusuário passa em qualquer permissão,
        # mas não é o técnico responsável.
        gestor = criar_tecnico("Gestor Não Responsável", cargo="GESTOR")
        gestor.usuario.user_permissions.add(
            *permissoes_ordem_servico("definir_ordem_servico")
        )
        antes = self.estado(self.ordem_servico.id)

        # Outro técnico nem vê a OS, que não está com ele, e recebe 404; o
        # 403 fica para quem a vê.
        self.assertResposta(
            self.salvar_conclusao(
                self.ordem_servico.id,
                usuario=criar_tecnico("Outro Técnico").usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

        for usuario in (
            self.gestor_executor.usuario,
            gestor.usuario,
            self.superusuario,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.salvar_conclusao(
                        self.ordem_servico.id,
                        usuario=usuario
                    ),
                    403,
                    {"detail": MENSAGEM_NAO_RESPONSAVEL}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_tecnico_responsavel_sem_a_permissao_de_execucao_e_recusado(self):
        self.usuario_do_tecnico(
            self.ordem_servico.id
        ).user_permissions.clear()
        antes = self.estado(self.ordem_servico.id)

        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id),
            403,
            {"detail": MENSAGEM_SEM_PERMISSAO_EXECUCAO}
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_depois_da_redefinicao_quem_preenche_e_o_novo_tecnico(self):
        # A troca de técnico acontece na pausa: o anterior deixa de preencher
        # a Conclusão, e o novo passa a ser o autor do salvamento. O texto
        # salvo antes da troca continua.
        ordem_servico = self.ordem_servico_em("PAUSADA")
        self.assertResposta(
            self.salvar_conclusao(ordem_servico.id, {
                "descricao_solucao": "Troca do disjuntor.",
                "observacoes": "Faltou o DR.",
            }),
            200
        )
        self.assertResposta(
            self.redefinir(ordem_servico.id, {
                "descricao": "Troca de técnico.",
                "tecnico_responsavel": self.gestor_executor.id,
            }),
            200
        )
        antes = self.estado(ordem_servico.id)

        # O técnico anterior deixa de ver a OS.
        self.assertResposta(
            self.salvar_conclusao(
                ordem_servico.id,
                {"observacoes": "Texto do técnico anterior."},
                usuario=self.tecnico.usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )
        self.assertNaoMudou(ordem_servico.id, antes)

        self.assertResposta(
            self.salvar_conclusao(ordem_servico.id, {
                "observacoes": "DR instalado pelo novo técnico.",
            }),
            200
        )

        conclusao = self.conclusao(ordem_servico.id)
        self.assertEqual(
            (
                conclusao.descricao_solucao,
                conclusao.observacoes,
                conclusao.atualizado_por,
            ),
            (
                "Troca do disjuntor.",
                "DR instalado pelo novo técnico.",
                self.gestor_executor.usuario,
            )
        )

    def test_permissao_e_tecnico_responsavel_vem_antes_da_elegibilidade(self):
        # Com o técnico responsável inelegível, quem não pode preencher a
        # Conclusão recebe o 403, e não a mensagem da elegibilidade.
        Colaborador.objects.filter(pk=self.tecnico.pk).update(ativo=False)
        antes = self.estado(self.ordem_servico.id)

        for usuario, mensagem in (
            (self.usuario_sem_permissao, MENSAGEM_SEM_PERMISSAO_EXECUCAO),
            (self.gestor_executor.usuario, MENSAGEM_NAO_RESPONSAVEL),
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.salvar_conclusao(
                        self.ordem_servico.id,
                        usuario=usuario
                    ),
                    403,
                    {"detail": mensagem}
                )

        self.assertNaoMudou(self.ordem_servico.id, antes)

        self.assertResposta(
            self.salvar_conclusao(self.ordem_servico.id),
            400,
            {"tecnico_responsavel": ["O técnico está inativo."]}
        )
        self.assertNaoMudou(self.ordem_servico.id, antes)

    def test_campo_invalido_vem_antes_do_status_e_da_permissao(self):
        ordem_servico = self.ordem_servico_em("CONCLUIDA")

        for usuario in (
            self.tecnico.usuario,
            self.usuario_sem_permissao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.salvar_conclusao(
                        ordem_servico.id,
                        {"descricao_solucao": "d" * 2001},
                        usuario=usuario
                    ),
                    400,
                    {
                        "descricao_solucao": [
                            "Certifique-se de que este campo não tenha mais "
                            "de 2000 caracteres."
                        ]
                    }
                )

    def test_ordem_servico_sem_tecnico_e_recusada_sem_erro(self):
        # Pela API, a OS em execução sempre tem técnico. Sem ele, ninguém é o
        # técnico responsável: quem vê a OS e pode executar recebe 403, e não
        # 500. O técnico, que não a vê, recebe 404.
        ordem_servico = self.nova_ordem_servico(
            status="EM_EXECUCAO",
            data_prevista=hoje()
        )

        self.assertResposta(
            self.salvar_conclusao(
                ordem_servico.id,
                usuario=self.gestor_executor.usuario
            ),
            403,
            {"detail": MENSAGEM_NAO_RESPONSAVEL}
        )
        self.assertResposta(
            self.salvar_conclusao(
                ordem_servico.id,
                usuario=self.tecnico.usuario
            ),
            404,
            ORDEM_SERVICO_NAO_ENCONTRADA
        )

    def test_ordem_servico_sem_conclusao_devolve_404(self):
        # Toda OS nasce com a Conclusão. Sem ela, um dado que a API não
        # produz, a leitura e a edição devolvem 404, e não 500.
        ConclusaoOrdemServico.objects.filter(
            ordem_servico=self.ordem_servico
        ).delete()

        respostas = [
            (
                "leitura",
                self.como(self.usuario_consulta_ordem_servico).get(
                    url("ordens-servico-conclusao", self.ordem_servico.id)
                ),
            ),
            ("edição", self.salvar_conclusao(self.ordem_servico.id)),
        ]

        for descricao, resposta in respostas:
            with self.subTest(descricao):
                self.assertResposta(
                    resposta,
                    404,
                    {"detail": "No ConclusaoOrdemServico matches the given query."}
                )

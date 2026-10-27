from django.contrib.auth.models import Group

from orcamentos.tests.base import criar_colaborador, criar_usuario, url
from ordens_servico.models import HistoricoOrdemServico
from ordens_servico.tests.base import OrdemServicoTestCase


class PerfisNosFluxosTests(OrdemServicoTestCase):
    """
    O gestor e o atendente com as permissões vindas só do grupo de perfil,
    sem permissões avulsas.
    """

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

        # Os usuários entram nos grupos antes da primeira requisição: o cache
        # de permissões fica no próprio objeto do usuário.
        cls.usuario_gestor = criar_usuario(
            "gestor.perfil@prestserv.test",
            "Gestor do Perfil",
            ver_todos=False
        )
        Group.objects.get(name="Gestor").user_set.add(cls.usuario_gestor)
        cls.gestor = criar_colaborador(
            "Gestor do Perfil",
            "GESTOR",
            usuario=cls.usuario_gestor
        )

        cls.usuario_atendente = criar_usuario(
            "atendente.perfil@prestserv.test",
            "Atendente do Perfil",
            ver_todos=False
        )
        Group.objects.get(name="Atendente").user_set.add(
            cls.usuario_atendente
        )
        cls.atendente = criar_colaborador(
            "Atendente do Perfil",
            "ATENDENTE",
            usuario=cls.usuario_atendente
        )

    def concluir_avaliacao_como_gestor(self, orcamento_id):
        resposta = self.como(self.usuario_gestor).post(
            url("orcamentos-concluir-avaliacao-tecnica", orcamento_id),
            self.dados_avaliacao(orcamento_id),
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "PRECIFICACAO")
        self.assertEqual(
            self.recarregar(orcamento_id).avaliacao_realizada_por_id,
            self.gestor.id
        )

    def test_gestor_atribui_a_avaliacao_a_si_mesmo_e_a_conclui(self):
        orcamento_id = self.criar_em_definicao_tecnica()

        resposta = self.como(self.usuario_gestor).post(
            url("orcamentos-concluir-definicao-tecnica", orcamento_id),
            self.dados_definicao(orcamento_id, avaliador=self.gestor),
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.recarregar(orcamento_id).avaliador_responsavel_id,
            self.gestor.id
        )

        self.concluir_avaliacao_como_gestor(orcamento_id)

    def test_gestor_reatribui_a_avaliacao_a_si_mesmo_e_a_conclui(self):
        # A avaliação começa com o Carlos.
        orcamento_id = self.criar_em_avaliacao_tecnica()

        resposta = self.como(self.usuario_gestor).post(
            url("orcamentos-reatribuir-avaliador", orcamento_id),
            {
                "avaliador_novo": self.gestor.id,
                "motivo": "O Carlos está de férias.",
            },
            format="json"
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(
            self.recarregar(orcamento_id).avaliador_responsavel_id,
            self.gestor.id
        )

        self.concluir_avaliacao_como_gestor(orcamento_id)

    def test_gestor_executa_a_ordem_de_servico_que_define_para_si(self):
        ordem_servico = self.nova_ordem_servico()

        self.assertResposta(
            self.definir(
                ordem_servico.id,
                self.dados_definicao_ordem_servico(tecnico=self.gestor),
                usuario=self.usuario_gestor
            ),
            200
        )
        self.assertResposta(
            self.iniciar(ordem_servico.id, usuario=self.usuario_gestor),
            200
        )

        # Como técnico responsável, o gestor pausa como técnico, e não pela
        # pausa de exceção.
        self.assertResposta(
            self.pausar(ordem_servico.id, usuario=self.usuario_gestor),
            200
        )
        self.assertEqual(
            HistoricoOrdemServico.objects.get(
                ordem_servico=ordem_servico,
                acao="PAUSA"
            ).dados,
            {"pausa_gestor_nao_responsavel": False}
        )

        self.assertResposta(
            self.continuar(ordem_servico.id, usuario=self.usuario_gestor),
            200
        )
        self.assertResposta(
            self.salvar_conclusao(
                ordem_servico.id,
                usuario=self.usuario_gestor
            ),
            200
        )

        resposta = self.concluir(
            ordem_servico.id,
            usuario=self.usuario_gestor
        )

        self.assertResposta(resposta, 200)
        self.assertEqual(resposta.json()["status"], "CONCLUIDA")

    def test_atendente_nao_e_aceita_como_avaliadora_nem_como_tecnica(self):
        orcamento_id = self.criar_em_definicao_tecnica()

        resposta = self.como(self.usuario_gestor).post(
            url("orcamentos-concluir-definicao-tecnica", orcamento_id),
            self.dados_definicao(orcamento_id, avaliador=self.atendente),
            format="json"
        )

        self.assertResposta(resposta, 400, {
            "avaliador_responsavel": [
                "A avaliação técnica deve ser atribuída a um Técnico ou "
                "Gestor."
            ]
        })
        self.assertEqual(
            self.recarregar(orcamento_id).status,
            "DEFINICAO_TECNICA"
        )

        ordem_servico = self.nova_ordem_servico()

        resposta = self.definir(
            ordem_servico.id,
            self.dados_definicao_ordem_servico(tecnico=self.atendente),
            usuario=self.usuario_gestor
        )

        self.assertResposta(resposta, 400, {
            "tecnico_responsavel": [
                "A ordem de serviço deve ser atribuída a um Técnico ou "
                "Gestor."
            ]
        })
        self.assertEqual(self.estado(ordem_servico.id)["status"], "DEFINICAO")

from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import Client
from django.urls import reverse

from orcamentos.tests.base import hoje

from ..models import ConclusaoOrdemServico, OrdemServico
from .base import OrdemServicoTestCase


class OrdemServicoModeloTests(OrdemServicoTestCase):
    def test_nasce_em_definicao_com_prioridade_normal(self):
        ordem_servico = OrdemServico.objects.get(
            pk=self.nova_ordem_servico().pk
        )

        self.assertEqual(ordem_servico.status, "DEFINICAO")
        self.assertEqual(ordem_servico.prioridade, "NORMAL")
        self.assertIsNotNone(ordem_servico.criado_em)
        self.assertEqual(ordem_servico.observacoes_definicao, "")
        self.assertEqual(ordem_servico.motivo_cancelamento, "")

        # A definição e a execução ainda não aconteceram.
        for campo in (
            "tecnico_responsavel",
            "data_prevista",
            "definido_em",
            "iniciado_em",
            "concluido_em",
            "cancelado_em",
            "cancelado_por",
        ):
            with self.subTest(campo):
                self.assertIsNone(getattr(ordem_servico, campo))

    def test_uma_ordem_servico_por_orcamento(self):
        orcamento = self.nova_ordem_servico().orcamento

        with self.assertRaises(IntegrityError), transaction.atomic():
            OrdemServico.objects.create(orcamento=orcamento)

        self.assertEqual(
            OrdemServico.objects.filter(orcamento=orcamento).count(),
            1
        )

    def test_orcamento_e_tecnico_com_ordem_servico_nao_sao_excluidos(self):
        ordem_servico = self.nova_ordem_servico(
            tecnico_responsavel=self.colaborador_tecnico
        )

        casos = [
            ("orçamento", ordem_servico.orcamento),
            ("técnico", self.colaborador_tecnico),
        ]

        for descricao, objeto in casos:
            with self.subTest(descricao):
                with self.assertRaises(ProtectedError):
                    objeto.delete()

        self.assertTrue(
            OrdemServico.objects.filter(pk=ordem_servico.pk).exists()
        )

    def test_permissoes_do_model(self):
        codenames = set(
            Permission.objects.filter(
                content_type__app_label="ordens_servico",
                content_type__model="ordemservico",
            ).values_list("codename", flat=True)
        )

        self.assertEqual(codenames, {
            "view_ordemservico",
            "add_ordemservico",
            "change_ordemservico",
            "delete_ordemservico",
            "definir_ordem_servico",
            "executar_ordem_servico",
            "cancelar_ordem_servico",
            "ver_todas_ordens_servico",
        })

    def test_conclusao_comeca_vazia(self):
        conclusao = OrdemServico.objects.get(
            pk=self.nova_ordem_servico().pk
        ).conclusao

        self.assertEqual(conclusao.descricao_solucao, "")
        self.assertEqual(conclusao.observacoes, "")
        self.assertIsNone(conclusao.atualizado_em)
        self.assertIsNone(conclusao.atualizado_por)

    def test_uma_conclusao_por_ordem_servico(self):
        ordem_servico = self.nova_ordem_servico()

        with self.assertRaises(IntegrityError), transaction.atomic():
            ConclusaoOrdemServico.objects.create(
                ordem_servico=ordem_servico
            )

        self.assertEqual(
            ConclusaoOrdemServico.objects.filter(
                ordem_servico=ordem_servico
            ).count(),
            1
        )


class OrdemServicoAdminTests(OrdemServicoTestCase):
    """No admin, a OS é somente leitura, até para o superusuário."""

    def setUp(self):
        self.navegador = Client()
        self.navegador.force_login(self.superusuario)

    def url_admin(self, nome, *args):
        return reverse(
            f"admin:ordens_servico_ordemservico_{nome}",
            args=args
        )

    def test_so_permite_visualizar(self):
        ordem_servico = self.nova_ordem_servico(
            prioridade="URGENTE",
            tecnico_responsavel=self.colaborador_tecnico,
            data_prevista=hoje()
        )
        self.nova_ordem_servico()

        self.assertEqual(
            self.navegador.get(self.url_admin("changelist")).status_code,
            200
        )
        self.assertEqual(
            self.navegador.get(
                self.url_admin("change", ordem_servico.id)
            ).status_code,
            200
        )

        # A OS não tem histórico: quem recusa a exclusão é a própria OS.
        recusas = [
            ("incluir", self.navegador.get(self.url_admin("add"))),
            (
                "salvar",
                self.navegador.post(
                    self.url_admin("change", ordem_servico.id),
                    {"prioridade": "NORMAL"}
                ),
            ),
            (
                "excluir",
                self.navegador.post(
                    self.url_admin("delete", ordem_servico.id),
                    {"post": "yes"}
                ),
            ),
        ]

        for descricao, resposta in recusas:
            with self.subTest(descricao):
                self.assertEqual(resposta.status_code, 403)

        ordem_servico.refresh_from_db()
        self.assertEqual(ordem_servico.prioridade, "URGENTE")

from datetime import time, timedelta

from django.utils import timezone

from orcamentos.models import Orcamento
from orcamentos.tests.base import hoje, instante_local, relogio_em

from ..models import HistoricoOrdemServico, OrdemServico
from .base import MENSAGEM_SEM_PERMISSAO_CANCELAMENTO, OrdemServicoTestCase


MENSAGEM_STATUS = (
    "Somente ordens de serviço em aberto podem ser canceladas."
)


class CancelarOrdemServicoTests(OrdemServicoTestCase):
    def test_cancela_a_partir_de_cada_status_em_aberto(self):
        instante = instante_local(hoje() + timedelta(days=1), time(9, 0))

        for status in (
            "DEFINICAO",
            "AGUARDANDO_EXECUCAO",
            "EM_EXECUCAO",
            "PAUSADA",
        ):
            with self.subTest(status):
                ordem_servico = self.ordem_servico_em(status)

                with relogio_em(instante):
                    resposta = self.cancelar(ordem_servico.id, {
                        "descricao": "  Cliente desistiu do serviço.  "
                    })

                self.assertResposta(resposta, 200, {
                    "id": ordem_servico.id,
                    "status": "CANCELADA",
                    "detail": "Ordem de serviço cancelada com sucesso.",
                })

                ordem_servico = OrdemServico.objects.get(pk=ordem_servico.pk)
                self.assertEqual(
                    (
                        ordem_servico.status,
                        ordem_servico.cancelado_em,
                        ordem_servico.cancelado_por,
                        ordem_servico.motivo_cancelamento,
                    ),
                    (
                        "CANCELADA",
                        instante,
                        self.usuario_cancelamento_ordem_servico,
                        "Cliente desistiu do serviço.",
                    )
                )

                registro = HistoricoOrdemServico.objects.get(
                    ordem_servico=ordem_servico,
                    acao="CANCELAMENTO"
                )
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
                        "CANCELADA",
                        self.usuario_cancelamento_ordem_servico,
                        "Cliente desistiu do serviço.",
                        {},
                    )
                )

                # O orçamento de origem continua aprovado, com a mesma OS.
                orcamento = Orcamento.objects.get(pk=ordem_servico.orcamento_id)
                self.assertEqual(orcamento.status, "APROVADO")
                self.assertEqual(
                    list(OrdemServico.objects.filter(orcamento=orcamento)),
                    [ordem_servico]
                )

    def test_detalhe_mostra_o_cancelamento(self):
        ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")
        instante = instante_local(hoje() + timedelta(days=1), time(9, 0))

        with relogio_em(instante):
            self.assertResposta(self.cancelar(ordem_servico.id), 200)

        detalhe = self.detalhar_ordem_servico(ordem_servico.id)
        esperado = {
            "status": "CANCELADA",
            "cancelado_em": timezone.localtime(instante).isoformat(),
            "cancelado_por": self.usuario_cancelamento_ordem_servico.id,
            "cancelado_por_nome": "Cancelamento OS",
            "motivo_cancelamento": "Cliente desistiu do serviço.",
        }

        self.assertEqual(
            {campo: detalhe[campo] for campo in esperado},
            esperado
        )
        self.assertTrue(detalhe["cancelado_em"].endswith("-03:00"))

    def test_status_errado_vem_antes_da_permissao(self):
        for status in ("CONCLUIDA", "CANCELADA"):
            ordem_servico = self.ordem_servico_em(status)
            antes = self.estado(ordem_servico.id)

            for usuario in (
                self.usuario_cancelamento_ordem_servico,
                self.usuario_sem_permissao,
            ):
                with self.subTest(status=status, usuario=usuario.username):
                    self.assertResposta(
                        self.cancelar(ordem_servico.id, usuario=usuario),
                        400,
                        {"non_field_errors": [MENSAGEM_STATUS]}
                    )
                    self.assertNaoMudou(ordem_servico.id, antes)

    def test_descricao_invalida_vem_antes_do_status_e_da_permissao(self):
        casos = [
            ("ausente", {}, "Este campo é obrigatório."),
            (
                "só com espaços",
                {"descricao": "   "},
                "Este campo não pode estar em branco.",
            ),
            (
                "longa",
                {"descricao": "x" * 501},
                "Certifique-se de que este campo não tenha mais de "
                "500 caracteres.",
            ),
        ]

        for rotulo, ordem_servico in (
            ("em aberto", self.ordem_servico_em("AGUARDANDO_EXECUCAO")),
            ("concluída", self.ordem_servico_em("CONCLUIDA")),
        ):
            antes = self.estado(ordem_servico.id)

            for descricao, dados, mensagem in casos:
                for usuario in (
                    self.usuario_cancelamento_ordem_servico,
                    self.usuario_sem_permissao,
                ):
                    with self.subTest(
                        rotulo,
                        descricao=descricao,
                        usuario=usuario.username
                    ):
                        self.assertResposta(
                            self.cancelar(
                                ordem_servico.id,
                                dados,
                                usuario=usuario
                            ),
                            400,
                            {"descricao": [mensagem]}
                        )

            self.assertNaoMudou(ordem_servico.id, antes)

    def test_sem_permissao_e_recusado_com_403(self):
        ordem_servico = self.ordem_servico_em("AGUARDANDO_EXECUCAO")
        antes = self.estado(ordem_servico.id)

        for usuario in (
            self.usuario_sem_permissao,
            self.usuario_consulta_ordem_servico,
            self.usuario_definicao_ordem_servico,
            self.tecnico.usuario,
            self.usuario_decisao,
        ):
            with self.subTest(usuario.username):
                self.assertResposta(
                    self.cancelar(ordem_servico.id, usuario=usuario),
                    403,
                    {"detail": MENSAGEM_SEM_PERMISSAO_CANCELAMENTO}
                )

        self.assertNaoMudou(ordem_servico.id, antes)

from orcamentos.models import Orcamento
from orcamentos.tests.base import OrcamentoAPITestCase

from ..models import ConclusaoOrdemServico, OrdemServico


class OrdemServicoTestCase(OrcamentoAPITestCase):
    """Fixtures e atalhos compartilhados, sobre os do orçamento."""

    def nova_ordem_servico(self, **campos):
        # Direto no banco, sobre um orçamento aprovado criado também
        # direto no banco, sem o fluxo da aprovação. A Conclusão nasce
        # junto com a OS, vazia.
        orcamento = Orcamento.objects.create(
            criado_por=self.usuario_decisao,
            status="APROVADO"
        )

        ordem_servico = OrdemServico.objects.create(
            orcamento=orcamento,
            **campos
        )

        ConclusaoOrdemServico.objects.create(
            ordem_servico=ordem_servico
        )

        return ordem_servico

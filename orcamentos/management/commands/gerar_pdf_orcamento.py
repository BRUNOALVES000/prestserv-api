from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from orcamentos.models import Orcamento
from orcamentos.pdfs import gerar_pdf_orcamento


class Command(BaseCommand):
    help = "Gera o PDF de um orçamento real."

    def add_arguments(
        self,
        parser
    ):
        parser.add_argument(
            "orcamento_id",
            type=int
        )

    def handle(
        self,
        *args,
        **options
    ):
        orcamento_id = options[
            "orcamento_id"
        ]

        try:
            orcamento = (
                Orcamento.objects
                .prefetch_related("itens")
                .get(pk=orcamento_id)
            )

        except Orcamento.DoesNotExist:
            raise CommandError(
                f"Orçamento {orcamento_id} "
                "não encontrado."
            )

        try:
            pdf = gerar_pdf_orcamento(
                orcamento
            )

        except ValueError as erro:
            raise CommandError(
                str(erro)
            )

        nome_arquivo = (
            f"orcamento_{orcamento.id}.pdf"
        )

        with open(
            nome_arquivo,
            "wb"
        ) as arquivo:
            arquivo.write(
                pdf
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"PDF gerado com sucesso: "
                f"{nome_arquivo}"
            )
        )

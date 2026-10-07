import logging
import textwrap

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from .pdfs import gerar_pdf_orcamento


logger = logging.getLogger(
    __name__
)


def enviar_orcamento_email(
    orcamento,
    destinatario
):
    if not destinatario:
        raise ValueError(
            "Não foi informado um e-mail "
            "para envio do orçamento."
        )

    pdf = gerar_pdf_orcamento(
        orcamento
    )

    assunto = (
        f"Proposta comercial - "
        f"Orçamento nº {orcamento.id}"
    )

    contexto = {
        "orcamento": orcamento,
    }

    corpo_texto = textwrap.dedent(
        f"""
        Olá, {orcamento.cliente_nome}.

        Segue em anexo a proposta comercial referente ao orçamento nº {orcamento.id}.

        Validade: {orcamento.data_validade.strftime('%d/%m/%Y')}.

        Em caso de dúvidas, entre em contato conosco.

        Atenciosamente,

        Equipe PrestServ
        """
    ).strip()

    corpo_html = render_to_string(
        "orcamentos/email_orcamento.html",
        contexto
    )

    email = EmailMultiAlternatives(
        subject=assunto,
        body=corpo_texto,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[
            destinatario
        ],
    )

    email.attach_alternative(
        corpo_html,
        "text/html"
    )

    email.attach(
        f"orcamento_{orcamento.id}.pdf",
        pdf,
        "application/pdf"
    )

    try:
        quantidade_enviada = email.send(
            fail_silently=False
        )

        if quantidade_enviada != 1:
            raise RuntimeError(
                "O servidor de e-mail não confirmou "
                "o envio do orçamento."
            )

    except Exception:
        logger.exception(
            "Falha ao enviar o orçamento %s "
            "para %s.",
            orcamento.id,
            destinatario
        )

        raise

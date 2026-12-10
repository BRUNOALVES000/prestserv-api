import logging
import textwrap
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def enviar_credenciais_colaborador(colaborador, senha_provisoria):
    if not colaborador.email:
        raise ValueError("Colaborador não possui e-mail cadastrado.")

    if not colaborador.usuario:
        raise ValueError("Colaborador não possui usuário vinculado.")

    # O e-mail das credenciais nunca sai sem a senha provisória.
    if not senha_provisoria:
        raise ValueError("Senha provisória não informada.")

    contexto = {
        "nome": colaborador.nome,
        "login": colaborador.usuario.username,
        "senha_provisoria": senha_provisoria,
    }

    assunto = "Credenciais de acesso ao PrestServ"

    texto = textwrap.dedent(f"""
        Olá, {colaborador.nome}.
        
        Seu acesso ao sistema PrestServ foi liberado.
        
        Login: {colaborador.usuario.username}
        Senha provisória: {senha_provisoria}
        
        Por segurança, será necessário alterar essa senha ao acessar o sistema.
        
        Atenciosamente,
        Equipe PrestServ
    """).strip()

    html = render_to_string(
        "colaboradores/email_credenciais.html",
        contexto
    )

    email = EmailMultiAlternatives(
        subject=assunto,
        body=texto,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[colaborador.email],
    )

    email.attach_alternative(html, "text/html")

    try:
        email.send()
        return True
    except Exception as erro:
        logger.exception(
            f"Falha ao enviar credenciais para {colaborador.email}: {erro}"
        )
        return False

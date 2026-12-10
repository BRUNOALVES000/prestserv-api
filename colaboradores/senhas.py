import secrets
import string

TAMANHO_SENHA_PROVISORIA = 12

# Fora do alfabeto ficam os caracteres que se confundem quando a senha é
# copiada do e-mail à mão.
CARACTERES_AMBIGUOS = "0Oo1lI"

MAIUSCULAS = "".join(
    caractere for caractere in string.ascii_uppercase
    if caractere not in CARACTERES_AMBIGUOS
)
MINUSCULAS = "".join(
    caractere for caractere in string.ascii_lowercase
    if caractere not in CARACTERES_AMBIGUOS
)
DIGITOS = "".join(
    caractere for caractere in string.digits
    if caractere not in CARACTERES_AMBIGUOS
)
ALFABETO_SENHA_PROVISORIA = MAIUSCULAS + MINUSCULAS + DIGITOS


def gerar_senha_provisoria():
    """
    Gera a senha provisória do colaborador com acesso ao sistema, enviada
    no e-mail das credenciais: 12 caracteres sorteados pelo módulo secrets,
    com pelo menos uma letra maiúscula, uma minúscula e um dígito, e sem os
    caracteres ambíguos.

    O sorteio se repete até a senha ter as três classes, o que mantém a
    escolha uniforme entre as senhas válidas. Como a senha sempre tem
    letras, nunca coincide com um CPF ou CNPJ, gravados só com dígitos.
    """
    while True:
        senha = "".join(
            secrets.choice(ALFABETO_SENHA_PROVISORIA)
            for _ in range(TAMANHO_SENHA_PROVISORIA)
        )

        if (
            any(caractere in MAIUSCULAS for caractere in senha)
            and any(caractere in MINUSCULAS for caractere in senha)
            and any(caractere in DIGITOS for caractere in senha)
        ):
            return senha

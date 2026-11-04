from django.db import IntegrityError, connection, transaction
from rest_framework.serializers import ValidationError
from validate_docbr import CPF, CNPJ


DIGITOS = "0123456789"
CARACTERES_DE_MASCARA = ".-/ ()"

MENSAGEM_TAMANHO_CPF = "Para este cadastro, é necessário um CPF (11 dígitos)."
MENSAGEM_TAMANHO_CNPJ = "Para este cadastro, é necessário um CNPJ (14 dígitos)."
MENSAGEM_TAMANHO_DOCUMENTO = (
    "O documento deve ter 11 dígitos (CPF) ou 14 dígitos (CNPJ)."
)
MENSAGEM_TELEFONE = "O telefone deve ter 10 ou 11 dígitos, com o DDD."
MENSAGEM_CEP = "O CEP deve ter 8 dígitos."


def validacao_cpf_cnpj(documento, apenas_cpf=False, apenas_cnpj=False):
    
    if apenas_cpf and apenas_cnpj:
        raise ValidationError(
            "Não é possível validar exclusivamente CPF e CNPJ ao mesmo tempo."
        )
    
    # Um caractere fora dos dígitos e da máscara recebe a mensagem do tamanho
    # errado do modo de validação.
    if apenas_cpf:
        mensagem_formato = MENSAGEM_TAMANHO_CPF
    elif apenas_cnpj:
        mensagem_formato = MENSAGEM_TAMANHO_CNPJ
    else:
        mensagem_formato = MENSAGEM_TAMANHO_DOCUMENTO

    documento_numerico = extrair_digitos(documento, mensagem_formato)
    tamanho = len(documento_numerico)

    if apenas_cpf and tamanho != 11:
        raise ValidationError(MENSAGEM_TAMANHO_CPF)
    
    if apenas_cnpj and tamanho != 14:
        raise ValidationError(MENSAGEM_TAMANHO_CNPJ)
        
    if tamanho == 11:
        if not CPF().validate(documento_numerico):
            raise ValidationError("O CPF informado é inválido")
        return documento_numerico
    
    if tamanho == 14:
        if not CNPJ().validate(documento_numerico):
            raise ValidationError("O CNPJ informado é inválido.")
        return documento_numerico
    
    raise ValidationError(MENSAGEM_TAMANHO_DOCUMENTO)


def extrair_digitos(valor, mensagem_formato):
    # Aceita só os dígitos de 0 a 9 e os caracteres de máscara. O isdigit não
    # serve: ele aceita "²" e os dígitos de outros sistemas de escrita.
    texto = str(valor)

    if any(
        caractere not in DIGITOS and caractere not in CARACTERES_DE_MASCARA
        for caractere in texto
    ):
        raise ValidationError(mensagem_formato)

    return "".join(
        caractere for caractere in texto if caractere in DIGITOS
    )


def documento_cadastrado(queryset, documento, instancia):
    cadastrados = queryset.filter(documento=documento)

    if instancia is not None:
        cadastrados = cadastrados.exclude(pk=instancia.pk)

    return cadastrados.exists()


def validacao_documento_cadastro(
    valor,
    queryset,
    instancia,
    mensagem_alteracao,
    mensagem_duplicado,
    apenas_cpf=False,
):
    documento = validacao_cpf_cnpj(valor, apenas_cpf=apenas_cpf)

    # Na edição, a troca vem antes da unicidade: o documento de outro
    # cadastro é recusado como troca, e não como duplicado.
    if instancia is not None and instancia.documento != documento:
        raise ValidationError(mensagem_alteracao)

    if documento_cadastrado(queryset, documento, instancia):
        raise ValidationError(mensagem_duplicado)

    return documento


def validacao_telefone(valor):
    telefone = extrair_digitos(valor, MENSAGEM_TELEFONE)

    if len(telefone) not in (10, 11):
        raise ValidationError(MENSAGEM_TELEFONE)

    return telefone


def validacao_cep(valor):
    cep = extrair_digitos(valor, MENSAGEM_CEP)

    if len(cep) != 8:
        raise ValidationError(MENSAGEM_CEP)

    return cep


def criar_com_documento_unico(modelo, dados, mensagem_duplicado):
    """
    Cria o registro e converte em erro de validação só a violação da
    restrição única do documento, como a de dois envios simultâneos com o
    mesmo documento, que passam juntos pela checagem de unicidade.

    A criação roda num savepoint, para a transação continuar utilizável
    depois do erro. A violação é reconhecida pelo nome da restrição que o
    PostgreSQL informa no erro, comparado com o das restrições únicas da
    coluna, lidas do próprio banco. Qualquer outro erro de integridade é
    levantado de novo.
    """
    try:
        with transaction.atomic():
            return modelo.objects.create(**dados)
    except IntegrityError as erro:
        diagnostico = getattr(erro.__cause__, "diag", None)
        nome_restricao = getattr(diagnostico, "constraint_name", None)

        if nome_restricao not in _restricoes_unicas_do_documento(modelo):
            raise

        raise ValidationError({"documento": [mensagem_duplicado]})


def _restricoes_unicas_do_documento(modelo):
    coluna = modelo._meta.get_field("documento").column

    with connection.cursor() as cursor:
        restricoes = connection.introspection.get_constraints(
            cursor,
            modelo._meta.db_table
        )

    return {
        nome
        for nome, restricao in restricoes.items()
        if restricao["unique"] and restricao["columns"] == [coluna]
    }

'''
def validacao_cpf_cnpj(documento):
    
    documento_numerico = ''.join(filter(str.isdigit, documento))
    
    if len(documento_numerico) == 11:
        if not CPF().validate(documento_numerico):
            raise ValidationError("O CPF informado é inválido")
        return documento_numerico
    
    elif len(documento_numerico) == 14:
        if not CNPJ().validate(documento_numerico):
            raise ValidationError("O CNPJ informado é inválido.")
        return documento_numerico
    
    raise ValidationError("O documento deve ter 11 dígitos (CPF) ou 14 dígitos (CNPJ).")

'''
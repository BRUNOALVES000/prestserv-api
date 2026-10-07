from rest_framework.serializers import ValidationError
from validate_docbr import CPF, CNPJ


def validacao_cpf_cnpj(documento, apenas_cpf=False, apenas_cnpj=False):
    
    documento_numerico = ''.join(filter(str.isdigit, str(documento)))
    tamanho = len(documento_numerico)
    
    if apenas_cpf and apenas_cnpj:
        raise ValidationError(
            "Não é possível validar exclusivamente CPF e CNPJ ao mesmo tempo."
        )
    
    if apenas_cpf and tamanho != 11:
        raise ValidationError(
            "Para este cadastro, é necessário um CPF (11 dígitos)."
        )
    
    if apenas_cnpj and tamanho != 14:
        raise ValidationError(
            "Para este cadastro, é necessário um CNPJ (14 dígitos)."
        ) 
        
    if tamanho == 11:
        if not CPF().validate(documento_numerico):
            raise ValidationError("O CPF informado é inválido")
        return documento_numerico
    
    if tamanho == 14:
        if not CNPJ().validate(documento_numerico):
            raise ValidationError("O CNPJ informado é inválido.")
        return documento_numerico
    
    raise ValidationError("O documento deve ter 11 dígitos (CPF) ou 14 dígitos (CNPJ).")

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
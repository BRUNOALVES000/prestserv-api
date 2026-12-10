from unicodedata import combining, normalize
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers
from uteis.serializadores import UfField
from uteis.validacao import (
    criar_com_documento_unico,
    validacao_cep,
    validacao_documento_cadastro,
    validacao_telefone,
)
from colaboradores.emails import enviar_credenciais_colaborador
from colaboradores.perfis import sincronizar_grupo_perfil
from colaboradores.senhas import gerar_senha_provisoria
from .enums import CargoAcessoEnum
from .models import Colaborador, EnderecoColaborador

CARGOS_ACESSO_VALIDOS = frozenset(
    cargo.value for cargo in CargoAcessoEnum
)

MENSAGEM_CPF_ALTERADO = "O CPF não pode ser alterado após o cadastro."
MENSAGEM_CPF_DUPLICADO = "Este CPF já está cadastrado."

class EnderecoColaboradorSerializer(serializers.ModelSerializer):
    # A entrada aceita a máscara; o validate_cep grava só os 8 dígitos.
    cep = serializers.CharField(max_length=10)
    estado = UfField()

    class Meta:
        model = EnderecoColaborador
        fields = (
            "cep",
            "logradouro",
            "numero",
            "complemento",
            "bairro",
            "cidade",
            "estado",
        )

    def validate_cep(self, valor):
        return validacao_cep(valor)

class ColaboradorSerializer(serializers.ModelSerializer):
    endereco = EnderecoColaboradorSerializer()
    username_acesso = serializers.ReadOnlyField(source="usuario.username")

    documento = serializers.CharField(max_length=20)

    # A senha provisória gerada quando o acesso é liberado, só em memória: a
    # view a passa ao e-mail das credenciais. Não é campo da resposta.
    senha_provisoria = None

    class Meta:
        model = Colaborador
        fields = (
            "id",
            "nome",
            "documento",
            "telefone",
            "email",
            "acesso_sistema",
            "cargo",
            "usuario",
            "username_acesso",
            "alterar_senha_pendente",
            "data_cadastro",
            "ativo",
            "endereco",
        )
        read_only_fields = (
            "id",
            "usuario",
            "username_acesso",
            "alterar_senha_pendente",
            "data_cadastro",
        )

    def validate_documento(self, valor):
        return validacao_documento_cadastro(
            valor,
            Colaborador.objects.all(),
            self.instance,
            MENSAGEM_CPF_ALTERADO,
            MENSAGEM_CPF_DUPLICADO,
            apenas_cpf=True,
        )

    def validate_telefone(self, valor):
        return validacao_telefone(valor)

    def validate(self, dados):
        acesso_sistema = dados.get("acesso_sistema")
        if acesso_sistema is None:
            acesso_sistema = self.instance.acesso_sistema if self.instance else False

        nome = dados.get("nome")

        if nome is None and self.instance:
            nome = self.instance.nome

        if "nome" in dados:
            nome = str(dados["nome"]).strip()

            if not nome:
                raise serializers.ValidationError({
                    "nome": "O nome é obrigatório."
                })

            dados["nome"] = nome

        email = dados.get("email")

        if email is None:
            email = self.instance.email if self.instance else None

        if "email" in dados:
            email = str(dados["email"]).strip().lower() if dados.get("email") else None
            dados["email"] = email

        cargo = dados.get("cargo")
        if cargo is None:
            cargo = self.instance.cargo if self.instance else ""

        if acesso_sistema and not email:
            raise serializers.ValidationError({
                "email": "E-mail obrigatório para colaborador com acesso ao sistema."
            })

        cargo_original = str(cargo or "").strip()

        if acesso_sistema:
            if cargo_original not in CARGOS_ACESSO_VALIDOS:
                raise serializers.ValidationError({
                    "cargo": "Cargo inválido para colaborador com acesso ao sistema."
                })

            dados["cargo"] = cargo_original

        else:
            cargo_comparacao = self._normalizar_cargo_comparacao(cargo_original)

            if cargo_comparacao in CARGOS_ACESSO_VALIDOS:
                raise serializers.ValidationError({
                    "cargo": "Cargo reservado para colaboradores com acesso ao sistema."
                })

            dados["cargo"] = cargo_original

        return dados

    def _normalizar_cargo_comparacao(self, cargo):
        cargo_normalizado = normalize("NFKD", str(cargo or "").strip())

        cargo_sem_acentos = "".join(caractere for caractere in cargo_normalizado if not combining(caractere))

        return cargo_sem_acentos.upper()

    def _validar_campos_endereco(self, endereco_dados):
        campos_obrigatorios = (
            "cep",
            "logradouro",
            "numero",
            "bairro",
            "cidade",
            "estado",
        )

        if not endereco_dados:
            raise serializers.ValidationError({
                "endereco": "O colaborador deve possuir um endereço."
            })

        for campo in campos_obrigatorios:
            valor = endereco_dados.get(campo)
            if not str(valor or "").strip():
                raise serializers.ValidationError({
                    "endereco": f"O campo '{campo}' do endereço é obrigatório."
                })

    @transaction.atomic
    def create(self, dados_validados):
        endereco_dados = dados_validados.pop("endereco", None)
        self._validar_campos_endereco(endereco_dados)

        acesso_sistema = dados_validados.get("acesso_sistema", False)
        email = dados_validados.get("email")
        nome = dados_validados.get("nome")

        if acesso_sistema:
            User = get_user_model()

            if User.objects.filter(username=email).exists():
                raise serializers.ValidationError({
                    "email": "Já existe um usuário com este e-mail."
                })

            self.senha_provisoria = gerar_senha_provisoria()

            usuario = User.objects.create_user(
                username=email,
                email=email,
                password=self.senha_provisoria,
                first_name=nome,
            )

            dados_validados["usuario"] = usuario
            dados_validados["alterar_senha_pendente"] = True

        colaborador = criar_com_documento_unico(
            Colaborador,
            dados_validados,
            MENSAGEM_CPF_DUPLICADO
        )

        sincronizar_grupo_perfil(colaborador)

        EnderecoColaborador.objects.create(
            colaborador=colaborador,
            **endereco_dados
        )

        return colaborador

    @transaction.atomic
    def update(self, instancia, dados_validados):
        endereco_dados = dados_validados.pop("endereco", None)
        dados_validados.pop("documento", None)

        acesso_anterior = instancia.acesso_sistema
        acesso_novo = dados_validados.get("acesso_sistema", acesso_anterior)

        nome_atual = dados_validados.get("nome", instancia.nome)
        email_atual = dados_validados.get("email", instancia.email)

        if not acesso_anterior and acesso_novo:
            if not email_atual:
                raise serializers.ValidationError({
                    "email": "E-mail obrigatório para criar acesso ao sistema."
                })

            User = get_user_model()
            self.senha_provisoria = gerar_senha_provisoria()

            if instancia.usuario:
                usuario = instancia.usuario

                if User.objects.exclude(id=usuario.id).filter(username=email_atual).exists():
                    raise serializers.ValidationError({
                        "email": "Já existe um usuário com este e-mail."
                    })

                usuario.username = email_atual
                usuario.email = email_atual
                usuario.first_name = nome_atual
                usuario.is_active = True
                usuario.set_password(self.senha_provisoria)
                usuario.save()

            else:
                if User.objects.filter(username=email_atual).exists():
                    raise serializers.ValidationError({
                        "email": "Já existe um usuário com este e-mail."
                    })

                usuario = User.objects.create_user(
                    username=email_atual,
                    email=email_atual,
                    password=self.senha_provisoria,
                    first_name=nome_atual
                )

                dados_validados["usuario"] = usuario

            dados_validados["alterar_senha_pendente"] = True

        if acesso_anterior and not acesso_novo:
            if instancia.usuario:
                instancia.usuario.is_active = False
                instancia.usuario.first_name = nome_atual
                instancia.usuario.save()

            dados_validados["alterar_senha_pendente"] = False

        if acesso_anterior and acesso_novo and instancia.usuario:
            usuario = instancia.usuario

            mudou_nome = nome_atual != usuario.first_name
            mudou_email = email_atual != usuario.username

            if mudou_nome or mudou_email:
                if mudou_nome:
                    usuario.first_name = nome_atual

                if mudou_email:
                    User = get_user_model()
                    if User.objects.exclude(id=usuario.id).filter(username=email_atual).exists():
                        raise serializers.ValidationError({
                            "email": "Já existe um usuário com este e-mail."
                        })

                    usuario.username = email_atual
                    usuario.email = email_atual

                usuario.save()

        for chave, valor in dados_validados.items():
            setattr(instancia, chave, valor)
        instancia.save()

        sincronizar_grupo_perfil(instancia)

        if endereco_dados is not None:
            self._validar_campos_endereco(endereco_dados)

            endereco_instancia = instancia.endereco

            for chave, valor in endereco_dados.items():
                setattr(endereco_instancia, chave, valor)

            endereco_instancia.save()

        return instancia

class ColaboradorListaSerializer(serializers.ModelSerializer):
    username_acesso = serializers.ReadOnlyField(source="usuario.username")

    class Meta:
        model = Colaborador
        fields = (
            "id",
            "nome",
            "telefone",
            "cargo",
            "acesso_sistema",
            "username_acesso",
            "ativo",
        )


class ColaboradorReenviarCredenciaisSerializer(serializers.Serializer):
    def validate(self, dados):
        colaborador = self.context.get("colaborador")

        if not colaborador:
            raise serializers.ValidationError({
                "detail": "Contexto do colaborador não fornecido."
            })

        if not colaborador.acesso_sistema:
            raise serializers.ValidationError({
                "detail": "Este colaborador não possui acesso ao sistema."
            })

        if not colaborador.usuario:
            raise serializers.ValidationError({
                "detail": "Colaborador não possui usuário vinculado."
            })

        dados["colaborador"] = colaborador
        return dados

    @transaction.atomic
    def save(self):
        colaborador = self.validated_data["colaborador"]
        usuario = colaborador.usuario
        senha_provisoria = gerar_senha_provisoria()

        usuario.set_password(senha_provisoria)
        usuario.is_active = True
        usuario.save()

        colaborador.alterar_senha_pendente = True
        colaborador.save()

        return enviar_credenciais_colaborador(colaborador, senha_provisoria)


class ColaboradorElegivelLeituraSerializer(serializers.ModelSerializer):
    """
    Colaborador nas listas de elegíveis: os avaliadores do orçamento e os
    técnicos responsáveis da ordem de serviço.
    """

    class Meta:
        model = Colaborador
        fields = (
            "id",
            "nome",
            "cargo",
        )
        read_only_fields = fields

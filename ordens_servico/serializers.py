from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from colaboradores.elegibilidade import obter_mensagem_inelegibilidade
from colaboradores.models import Colaborador
from orcamentos.models import ItemOrcamento
from orcamentos.serializers import NomeUsuarioMixin

from .enums import (
    AcaoHistoricoOrdemServicoEnum,
    PrioridadeOrdemServicoEnum,
    StatusOrdemServicoEnum,
)
from .fluxo import registrar_transicao
from .models import HistoricoOrdemServico, OrdemServico


def obter_mensagem_inelegibilidade_tecnico(colaborador):
    """
    Confere se o colaborador pode ser o técnico responsável de uma ordem
    de serviço e devolve a mensagem do primeiro requisito que ele não
    cumpre, ou None se ele for elegível.
    """
    return obter_mensagem_inelegibilidade(
        colaborador,
        papel="técnico",
        permissao="ordens_servico.executar_ordem_servico",
        mensagem_cargo=(
            "A ordem de serviço deve ser "
            "atribuída a um Técnico ou Gestor."
        ),
        mensagem_permissao=(
            "O técnico não possui permissão "
            "para executar ordens de serviço."
        )
    )


class NomeTecnicoResponsavelMixin:
    def get_tecnico_responsavel_nome(self, obj):
        if obj.tecnico_responsavel is None:
            return None

        return obj.tecnico_responsavel.nome


class ValidacaoTecnicoResponsavelMixin:
    def _obter_tecnico_elegivel(self, tecnico_id):
        # A busca fica aqui, e não num PrimaryKeyRelatedField, para o
        # técnico ser conferido depois do status e da permissão e o
        # inexistente receber uma mensagem própria. O usuário vem junto,
        # com as permissões atuais.
        tecnico = (
            Colaborador.objects
            .select_related("usuario")
            .filter(pk=tecnico_id)
            .first()
        )

        if tecnico is None:
            raise serializers.ValidationError({
                "tecnico_responsavel": (
                    "O técnico informado não foi encontrado."
                )
            })

        mensagem = obter_mensagem_inelegibilidade_tecnico(
            tecnico
        )

        if mensagem:
            raise serializers.ValidationError({
                "tecnico_responsavel": mensagem
            })

        return tecnico

    def _validar_data_prevista(self, data_prevista):
        if data_prevista < timezone.localdate():
            raise serializers.ValidationError({
                "data_prevista": (
                    "A data prevista não pode ser "
                    "anterior à data atual."
                )
            })


class ValidacaoUsuarioDefinicaoMixin:
    def _validar_usuario_definicao(self):
        request = self.context["request"]

        if not request.user.has_perm(
            "ordens_servico.definir_ordem_servico"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para definir ordens de serviço."
            )


class ItemOrcamentoOrdemServicoLeituraSerializer(
    serializers.ModelSerializer
):
    """
    Item do orçamento de origem, como a ordem de serviço o mostra: sem
    preço unitário, sem subtotal e sem a justificativa do valor zero.
    """

    class Meta:
        model = ItemOrcamento

        fields = [
            "id",
            "servico",
            "nome_servico",
            "descricao_servico",
            "descricao_comercial",
            "tipo_preco",
            "unidade_medida",
            "quantidade",
            "parecer_tecnico",
        ]

        read_only_fields = fields


class OrdemServicoListaSerializer(
    NomeTecnicoResponsavelMixin,
    serializers.ModelSerializer
):
    cliente_nome = serializers.CharField(
        source="orcamento.cliente_nome",
        read_only=True
    )

    tecnico_responsavel_nome = serializers.SerializerMethodField()

    class Meta:
        model = OrdemServico

        fields = [
            "id",
            "orcamento",
            "cliente_nome",
            "status",
            "prioridade",
            "tecnico_responsavel",
            "tecnico_responsavel_nome",
            "data_prevista",
            "criado_em",
            "concluido_em",
            "cancelado_em",
        ]

        read_only_fields = fields


class OrdemServicoDetalheSerializer(
    NomeTecnicoResponsavelMixin,
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    # O cliente, o endereço e os itens vêm do orçamento de origem, que
    # não muda depois de aprovado. Nenhum preço é mostrado.
    cliente_nome = serializers.CharField(
        source="orcamento.cliente_nome",
        read_only=True
    )

    cliente_telefone = serializers.CharField(
        source="orcamento.cliente_telefone",
        read_only=True
    )

    cep_execucao = serializers.CharField(
        source="orcamento.cep_execucao",
        read_only=True
    )

    logradouro_execucao = serializers.CharField(
        source="orcamento.logradouro_execucao",
        read_only=True
    )

    numero_execucao = serializers.CharField(
        source="orcamento.numero_execucao",
        read_only=True
    )

    complemento_execucao = serializers.CharField(
        source="orcamento.complemento_execucao",
        read_only=True
    )

    bairro_execucao = serializers.CharField(
        source="orcamento.bairro_execucao",
        read_only=True
    )

    cidade_execucao = serializers.CharField(
        source="orcamento.cidade_execucao",
        read_only=True
    )

    estado_execucao = serializers.CharField(
        source="orcamento.estado_execucao",
        read_only=True
    )

    itens = ItemOrcamentoOrdemServicoLeituraSerializer(
        source="orcamento.itens",
        many=True,
        read_only=True
    )

    tecnico_responsavel_nome = serializers.SerializerMethodField()

    cancelado_por_nome = serializers.SerializerMethodField()

    class Meta:
        model = OrdemServico

        fields = [
            "id",
            "orcamento",
            "status",
            "prioridade",
            "criado_em",

            "cliente_nome",
            "cliente_telefone",

            "cep_execucao",
            "logradouro_execucao",
            "numero_execucao",
            "complemento_execucao",
            "bairro_execucao",
            "cidade_execucao",
            "estado_execucao",

            "itens",

            "tecnico_responsavel",
            "tecnico_responsavel_nome",
            "data_prevista",
            "observacoes_definicao",
            "definido_em",

            "iniciado_em",
            "concluido_em",

            "cancelado_em",
            "cancelado_por",
            "cancelado_por_nome",
            "motivo_cancelamento",
        ]

        read_only_fields = fields

    def get_cancelado_por_nome(self, obj):
        return self._obter_nome_usuario(obj.cancelado_por)


class HistoricoOrdemServicoLeituraSerializer(
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    usuario_nome = serializers.SerializerMethodField()

    class Meta:
        model = HistoricoOrdemServico

        fields = [
            "id",
            "acao",
            "status_anterior",
            "status_novo",
            "usuario",
            "usuario_nome",
            "registrado_em",
            "motivo_pausa",
            "descricao",
            "dados",
        ]

        read_only_fields = fields

    def get_usuario_nome(self, obj):
        return self._obter_nome_usuario(obj.usuario)


class TecnicoElegivelLeituraSerializer(
    serializers.ModelSerializer
):
    class Meta:
        model = Colaborador

        fields = [
            "id",
            "nome",
            "cargo",
        ]

        read_only_fields = fields


class DefinirOrdemServicoSerializer(
    ValidacaoTecnicoResponsavelMixin,
    ValidacaoUsuarioDefinicaoMixin,
    serializers.Serializer
):
    tecnico_responsavel = serializers.IntegerField()

    data_prevista = serializers.DateField()

    prioridade = serializers.ChoiceField(
        choices=[
            (item.value, item.value)
            for item in PrioridadeOrdemServicoEnum
        ],
        required=False
    )

    observacoes_definicao = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_definicao(
            self.instance,
            dados
        )

        return dados

    def _validar_definicao(self, ordem_servico, dados):
        if (ordem_servico.status != StatusOrdemServicoEnum.DEFINICAO.value):
            raise serializers.ValidationError(
                "A ordem de serviço não está em definição."
            )

        self._validar_usuario_definicao()

        tecnico = self._obter_tecnico_elegivel(
            dados["tecnico_responsavel"]
        )

        self._validar_data_prevista(
            dados["data_prevista"]
        )

        return tecnico

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada.
        tecnico = self._validar_definicao(
            ordem_servico,
            validated_data
        )

        ordem_servico.tecnico_responsavel = tecnico
        ordem_servico.data_prevista = validated_data["data_prevista"]
        ordem_servico.prioridade = validated_data.get(
            "prioridade",
            ordem_servico.prioridade
        )
        ordem_servico.observacoes_definicao = validated_data.get(
            "observacoes_definicao",
            ordem_servico.observacoes_definicao
        )
        ordem_servico.definido_em = timezone.now()

        # O nome é o do técnico no momento da definição, para o histórico
        # não depender do cadastro atual do colaborador.
        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.DEFINICAO,
            self.context["request"].user,
            campos_alterados=[
                "tecnico_responsavel",
                "data_prevista",
                "prioridade",
                "observacoes_definicao",
                "definido_em",
            ],
            dados={
                "tecnico": tecnico.id,
                "tecnico_nome": tecnico.nome,
                "data_prevista": ordem_servico.data_prevista,
                "prioridade": ordem_servico.prioridade,
            }
        )

        return ordem_servico


class RedefinirOrdemServicoSerializer(
    ValidacaoTecnicoResponsavelMixin,
    ValidacaoUsuarioDefinicaoMixin,
    serializers.Serializer
):
    # Os campos da definição são opcionais: o que não vier mantém o valor
    # atual, e o que vier igual ao atual não conta como mudança.
    descricao = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    )

    tecnico_responsavel = serializers.IntegerField(
        required=False
    )

    data_prevista = serializers.DateField(
        required=False
    )

    prioridade = serializers.ChoiceField(
        choices=[
            (item.value, item.value)
            for item in PrioridadeOrdemServicoEnum
        ],
        required=False
    )

    observacoes_definicao = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_redefinicao(
            self.instance,
            dados
        )

        return dados

    def _validar_redefinicao(self, ordem_servico, dados):
        if ordem_servico.status not in {
            StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value,
            StatusOrdemServicoEnum.PAUSADA.value,
        }:
            raise serializers.ValidationError(
                "Somente ordens de serviço com status Aguardando "
                "execução ou Pausada podem ser redefinidas."
            )

        self._validar_usuario_definicao()

        tecnico_id = dados.get(
            "tecnico_responsavel",
            ordem_servico.tecnico_responsavel_id
        )

        # Pela API, a OS sempre chega aqui com técnico e data prevista.
        if tecnico_id is None:
            raise serializers.ValidationError({
                "tecnico_responsavel": (
                    "Informe o técnico responsável."
                )
            })

        # O técnico que fica depois da redefinição precisa estar elegível,
        # mesmo quando não é trocado.
        tecnico = self._obter_tecnico_elegivel(
            tecnico_id
        )

        data_prevista = dados.get(
            "data_prevista",
            ordem_servico.data_prevista
        )

        if data_prevista is None:
            raise serializers.ValidationError({
                "data_prevista": (
                    "Informe a data prevista."
                )
            })

        # A data mantida não é conferida de novo, mesmo que já tenha
        # passado.
        if (data_prevista != ordem_servico.data_prevista):
            self._validar_data_prevista(
                data_prevista
            )

        prioridade = dados.get(
            "prioridade",
            ordem_servico.prioridade
        )

        observacoes_definicao = dados.get(
            "observacoes_definicao",
            ordem_servico.observacoes_definicao
        )

        if (
            tecnico.id == ordem_servico.tecnico_responsavel_id
            and data_prevista == ordem_servico.data_prevista
            and prioridade == ordem_servico.prioridade
            and observacoes_definicao == ordem_servico.observacoes_definicao
        ):
            raise serializers.ValidationError(
                "A redefinição precisa alterar o técnico responsável, "
                "a data prevista, a prioridade ou as observações."
            )

        return {
            "tecnico": tecnico,
            "data_prevista": data_prevista,
            "prioridade": prioridade,
            "observacoes_definicao": observacoes_definicao,
        }

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada.
        definicao_nova = self._validar_redefinicao(
            ordem_servico,
            validated_data
        )

        tecnico_anterior = ordem_servico.tecnico_responsavel
        tecnico_novo = definicao_nova["tecnico"]

        # Os valores anteriores e os novos, com o nome do técnico no
        # momento da redefinição.
        dados = {
            "tecnico_anterior": (
                tecnico_anterior.id
                if tecnico_anterior is not None
                else None
            ),
            "tecnico_anterior_nome": (
                tecnico_anterior.nome
                if tecnico_anterior is not None
                else None
            ),
            "tecnico_novo": tecnico_novo.id,
            "tecnico_novo_nome": tecnico_novo.nome,
            "data_prevista_anterior": ordem_servico.data_prevista,
            "data_prevista_nova": definicao_nova["data_prevista"],
            "prioridade_anterior": ordem_servico.prioridade,
            "prioridade_nova": definicao_nova["prioridade"],
            "observacoes_anteriores": ordem_servico.observacoes_definicao,
            "observacoes_novas": definicao_nova["observacoes_definicao"],
        }

        ordem_servico.tecnico_responsavel = tecnico_novo
        ordem_servico.data_prevista = definicao_nova["data_prevista"]
        ordem_servico.prioridade = definicao_nova["prioridade"]
        ordem_servico.observacoes_definicao = (
            definicao_nova["observacoes_definicao"]
        )

        # A redefinição mantém o status.
        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum(ordem_servico.status),
            AcaoHistoricoOrdemServicoEnum.REDEFINICAO,
            self.context["request"].user,
            campos_alterados=[
                "tecnico_responsavel",
                "data_prevista",
                "prioridade",
                "observacoes_definicao",
            ],
            descricao=validated_data["descricao"],
            dados=dados
        )

        return ordem_servico


class CancelarOrdemServicoSerializer(
    serializers.Serializer
):
    descricao = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_cancelamento(
            self.instance
        )

        return dados

    def _validar_cancelamento(self, ordem_servico):
        if ordem_servico.status not in {
            StatusOrdemServicoEnum.DEFINICAO.value,
            StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value,
            StatusOrdemServicoEnum.EM_EXECUCAO.value,
            StatusOrdemServicoEnum.PAUSADA.value,
        }:
            raise serializers.ValidationError(
                "Somente ordens de serviço em aberto "
                "podem ser canceladas."
            )

        self._validar_usuario_cancelamento()

    def _validar_usuario_cancelamento(self):
        request = self.context["request"]

        if not request.user.has_perm(
            "ordens_servico.cancelar_ordem_servico"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para cancelar ordens de serviço."
            )

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada.
        self._validar_cancelamento(
            ordem_servico
        )

        request = self.context["request"]

        descricao = validated_data["descricao"]

        ordem_servico.cancelado_em = timezone.now()
        ordem_servico.cancelado_por = request.user
        ordem_servico.motivo_cancelamento = descricao

        # O orçamento de origem continua aprovado.
        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.CANCELADA,
            AcaoHistoricoOrdemServicoEnum.CANCELAMENTO,
            request.user,
            campos_alterados=[
                "cancelado_em",
                "cancelado_por",
                "motivo_cancelamento",
            ],
            descricao=descricao
        )

        return ordem_servico

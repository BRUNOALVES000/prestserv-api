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
    MotivoPausaEnum,
    PrioridadeOrdemServicoEnum,
    StatusOrdemServicoEnum,
)
from .fluxo import registrar_transicao
from .models import ConclusaoOrdemServico, HistoricoOrdemServico, OrdemServico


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


class ValidacaoUsuarioExecucaoMixin:
    """
    Ações de execução da ordem de serviço: só o técnico responsável atual
    executa, e a permissão de execução sozinha não basta.
    """

    def _obter_tecnico_responsavel(self, ordem_servico):
        # Relido do banco a cada validação, com o usuário e as permissões
        # atuais. Sem técnico, devolve None.
        return (
            Colaborador.objects
            .select_related("usuario")
            .filter(pk=ordem_servico.tecnico_responsavel_id)
            .first()
        )

    def _e_tecnico_responsavel(self, tecnico):
        request = self.context["request"]

        return (
            tecnico is not None
            and tecnico.usuario_id == request.user.id
        )

    def _validar_usuario_execucao(
        self,
        tecnico,
        verbo,
        complemento="esta ordem de serviço"
    ):
        request = self.context["request"]

        if not request.user.has_perm(
            "ordens_servico.executar_ordem_servico"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para executar ordens de serviço."
            )

        # O complemento fecha a mensagem: a própria ordem de serviço ou a
        # Conclusão dela.
        if not self._e_tecnico_responsavel(tecnico):
            raise PermissionDenied(
                f"Somente o técnico responsável pode {verbo} "
                f"{complemento}."
            )

    def _validar_usuario_pausa(self, tecnico):
        """
        Confere quem pode pausar e devolve True na pausa de exceção, feita
        por quem pode definir ordens de serviço e não é o técnico
        responsável (a pausa pelo gestor não responsável).
        """
        request = self.context["request"]

        # O técnico responsável pausa sempre como técnico, mesmo que também
        # possa definir ordens de serviço.
        if self._e_tecnico_responsavel(tecnico):
            self._validar_usuario_execucao(
                tecnico,
                "pausar"
            )

            return False

        if request.user.has_perm(
            "ordens_servico.definir_ordem_servico"
        ):
            return True

        if request.user.has_perm(
            "ordens_servico.executar_ordem_servico"
        ):
            raise PermissionDenied(
                "Somente o técnico responsável pode pausar "
                "esta ordem de serviço."
            )

        raise PermissionDenied(
            "O usuário não possui permissão "
            "para pausar ordens de serviço."
        )

    def _validar_tecnico_responsavel_elegivel(self, tecnico):
        # O técnico que perdeu a elegibilidade depois da definição não
        # executa mais a ordem de serviço.
        mensagem = obter_mensagem_inelegibilidade_tecnico(
            tecnico
        )

        if mensagem:
            raise serializers.ValidationError({
                "tecnico_responsavel": mensagem
            })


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

    tempo_efetivo_segundos = serializers.SerializerMethodField()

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
            "tempo_efetivo_segundos",

            "cancelado_em",
            "cancelado_por",
            "cancelado_por_nome",
            "motivo_cancelamento",
        ]

        read_only_fields = fields

    def get_tempo_efetivo_segundos(self, obj):
        # Em segundos inteiros. Com a OS em execução, conta até o momento
        # da leitura.
        return int(
            obj.tempo_efetivo_execucao().total_seconds()
        )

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


class IniciarOrdemServicoSerializer(
    ValidacaoUsuarioExecucaoMixin,
    serializers.Serializer
):
    def validate(self, dados):
        self._validar_inicio(
            self.instance
        )

        return dados

    def _validar_inicio(self, ordem_servico):
        # O início independe da data prevista, que é só planejamento.
        if (ordem_servico.status != StatusOrdemServicoEnum.AGUARDANDO_EXECUCAO.value):
            raise serializers.ValidationError(
                "Somente ordens de serviço com status Aguardando "
                "execução podem ser iniciadas."
            )

        tecnico = self._obter_tecnico_responsavel(
            ordem_servico
        )

        self._validar_usuario_execucao(
            tecnico,
            "iniciar"
        )

        self._validar_tecnico_responsavel_elegivel(
            tecnico
        )

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada.
        self._validar_inicio(
            ordem_servico
        )

        # A data de início é a do primeiro início: a retomada depois de uma
        # pausa não a altera.
        if ordem_servico.iniciado_em is None:
            ordem_servico.iniciado_em = timezone.now()

        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.EM_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.INICIO,
            self.context["request"].user,
            campos_alterados=[
                "iniciado_em",
            ]
        )

        return ordem_servico


class PausarOrdemServicoSerializer(
    ValidacaoUsuarioExecucaoMixin,
    serializers.Serializer
):
    motivo_pausa = serializers.ChoiceField(
        choices=[
            (item.value, item.value)
            for item in MotivoPausaEnum
        ]
    )

    # Opcional e aceita em branco: a obrigatoriedade depende de quem pausa
    # e do motivo, e é conferida nas regras da pausa.
    descricao = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_pausa(
            self.instance,
            dados
        )

        return dados

    def _validar_pausa(self, ordem_servico, dados):
        if (ordem_servico.status != StatusOrdemServicoEnum.EM_EXECUCAO.value):
            raise serializers.ValidationError(
                "Somente ordens de serviço com status Em "
                "execução podem ser pausadas."
            )

        tecnico = self._obter_tecnico_responsavel(
            ordem_servico
        )

        pausa_gestor_nao_responsavel = self._validar_usuario_pausa(
            tecnico
        )

        descricao = dados.get(
            "descricao",
            ""
        )

        if pausa_gestor_nao_responsavel:
            # A pausa pelo gestor não responsável não confere a
            # elegibilidade do técnico, porque existe para quando ele não
            # pode pausar: ficou inelegível ou está indisponível. Quem pausa
            # no lugar dele sempre descreve o motivo.
            if not descricao:
                raise serializers.ValidationError({
                    "descricao": (
                        "A descrição é obrigatória na pausa feita "
                        "por quem não é o técnico responsável."
                    )
                })

            return True

        self._validar_tecnico_responsavel_elegivel(
            tecnico
        )

        if (
            dados["motivo_pausa"] == MotivoPausaEnum.OUTRO.value
            and not descricao
        ):
            raise serializers.ValidationError({
                "descricao": (
                    "Descreva o motivo da pausa quando "
                    "a opção Outro for selecionada."
                )
            })

        return False

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada.
        pausa_gestor_nao_responsavel = self._validar_pausa(
            ordem_servico,
            validated_data
        )

        # A marca diz se a pausa foi a de exceção, feita por quem não era o
        # técnico responsável naquele momento. Por isso o nome fala do
        # responsável, e não do cargo: o gestor que é o técnico responsável
        # pausa como técnico e grava False. A marca fica no registro porque
        # uma redefinição durante a pausa pode trocar o técnico.
        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.PAUSADA,
            AcaoHistoricoOrdemServicoEnum.PAUSA,
            self.context["request"].user,
            motivo_pausa=validated_data["motivo_pausa"],
            descricao=validated_data.get("descricao", ""),
            dados={
                "pausa_gestor_nao_responsavel": pausa_gestor_nao_responsavel,
            }
        )

        return ordem_servico


class ContinuarOrdemServicoSerializer(
    ValidacaoUsuarioExecucaoMixin,
    serializers.Serializer
):
    def validate(self, dados):
        self._validar_retomada(
            self.instance
        )

        return dados

    def _validar_retomada(self, ordem_servico):
        if (ordem_servico.status != StatusOrdemServicoEnum.PAUSADA.value):
            raise serializers.ValidationError(
                "Somente ordens de serviço com status "
                "Pausada podem ser retomadas."
            )

        # Depois de uma redefinição durante a pausa, quem retoma é o novo
        # técnico responsável.
        tecnico = self._obter_tecnico_responsavel(
            ordem_servico
        )

        self._validar_usuario_execucao(
            tecnico,
            "retomar"
        )

        self._validar_tecnico_responsavel_elegivel(
            tecnico
        )

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada.
        self._validar_retomada(
            ordem_servico
        )

        # A retomada não altera a data do primeiro início.
        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.EM_EXECUCAO,
            AcaoHistoricoOrdemServicoEnum.RETOMADA,
            self.context["request"].user
        )

        return ordem_servico


class ConclusaoOrdemServicoSerializer(
    ValidacaoUsuarioExecucaoMixin,
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    """
    Seção Conclusão da ordem de serviço, o relatório do serviço, na leitura
    e no salvamento. O salvamento é um rascunho: os textos podem ficar
    vazios, e a descrição da solução só é exigida na conclusão.
    """

    descricao_solucao = serializers.CharField(
        max_length=2000,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    observacoes = serializers.CharField(
        max_length=1000,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    atualizado_por_nome = serializers.SerializerMethodField()

    class Meta:
        model = ConclusaoOrdemServico

        fields = [
            "descricao_solucao",
            "observacoes",
            "atualizado_em",
            "atualizado_por",
            "atualizado_por_nome",
        ]

        read_only_fields = [
            "atualizado_em",
            "atualizado_por",
        ]

    def get_atualizado_por_nome(self, obj):
        return self._obter_nome_usuario(obj.atualizado_por)

    def validate(self, dados):
        self._validar_edicao(
            self.instance.ordem_servico
        )

        return dados

    def _validar_edicao(self, ordem_servico):
        if ordem_servico.status not in {
            StatusOrdemServicoEnum.EM_EXECUCAO.value,
            StatusOrdemServicoEnum.PAUSADA.value,
        }:
            raise serializers.ValidationError(
                "Somente ordens de serviço com status Em execução "
                "ou Pausada podem ter a Conclusão preenchida."
            )

        # Só o técnico responsável atual preenche a Conclusão. Aqui não há
        # a exceção da pausa: quem pode definir as ordens de serviço e não
        # é o técnico responsável também não a preenche.
        tecnico = self._obter_tecnico_responsavel(
            ordem_servico
        )

        self._validar_usuario_execucao(
            tecnico,
            "preencher",
            "a Conclusão desta ordem de serviço"
        )

        self._validar_tecnico_responsavel_elegivel(
            tecnico
        )

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.ordem_servico_id)
        )

        # Repete as validações com a OS bloqueada.
        self._validar_edicao(
            ordem_servico
        )

        conclusao = (
            ConclusaoOrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # O campo ausente fica como estava, e salvar o mesmo texto de novo
        # não é erro. A data e o autor valem para a Conclusão inteira, e o
        # salvamento não grava registro no histórico.
        for campo in ("descricao_solucao", "observacoes"):
            if campo in validated_data:
                setattr(
                    conclusao,
                    campo,
                    validated_data[campo]
                )

        conclusao.atualizado_em = timezone.now()
        conclusao.atualizado_por = self.context["request"].user

        conclusao.save(
            update_fields=[
                "descricao_solucao",
                "observacoes",
                "atualizado_em",
                "atualizado_por",
            ]
        )

        return conclusao


class ConcluirOrdemServicoSerializer(
    ValidacaoUsuarioExecucaoMixin,
    serializers.Serializer
):
    # Sem campos: a conclusão usa o texto já salvo na Conclusão, e o corpo
    # da requisição é ignorado.

    def validate(self, dados):
        self._validar_conclusao(
            self.instance
        )

        return dados

    def _validar_conclusao(self, ordem_servico):
        # Na pausa, é preciso retomar a execução antes de concluir.
        if (ordem_servico.status == StatusOrdemServicoEnum.PAUSADA.value):
            raise serializers.ValidationError(
                "A ordem de serviço está pausada. "
                "Retome a execução antes de concluir."
            )

        if (ordem_servico.status != StatusOrdemServicoEnum.EM_EXECUCAO.value):
            raise serializers.ValidationError(
                "Somente ordens de serviço com status Em "
                "execução podem ser concluídas."
            )

        tecnico = self._obter_tecnico_responsavel(
            ordem_servico
        )

        self._validar_usuario_execucao(
            tecnico,
            "concluir"
        )

        self._validar_tecnico_responsavel_elegivel(
            tecnico
        )

        # O texto é relido do banco a cada validação.
        descricao_solucao = (
            ConclusaoOrdemServico.objects
            .filter(ordem_servico_id=ordem_servico.pk)
            .values_list("descricao_solucao", flat=True)
            .first()
        )

        if not (descricao_solucao or "").strip():
            raise serializers.ValidationError({
                "descricao_solucao": (
                    "Preencha a descrição da solução antes "
                    "de concluir a ordem de serviço."
                )
            })

    @transaction.atomic
    def update(self, instance, validated_data):
        ordem_servico = (
            OrdemServico.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        # Repete as validações com a OS bloqueada. O salvamento da Conclusão
        # também bloqueia a OS antes de gravar, então o texto conferido aqui
        # é o que fica na OS concluída.
        self._validar_conclusao(
            ordem_servico
        )

        ordem_servico.concluido_em = timezone.now()

        # Quem concluiu e quando ficam no registro. O texto fica só na
        # Conclusão, que não muda mais depois da conclusão.
        registrar_transicao(
            ordem_servico,
            StatusOrdemServicoEnum.CONCLUIDA,
            AcaoHistoricoOrdemServicoEnum.CONCLUSAO,
            self.context["request"].user,
            campos_alterados=[
                "concluido_em",
            ]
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

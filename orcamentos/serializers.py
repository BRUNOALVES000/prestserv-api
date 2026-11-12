from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from clientes.models import Cliente
from colaboradores.elegibilidade import obter_mensagem_inelegibilidade
from colaboradores.models import Colaborador
from servicos.models import Servico
from uteis.serializadores import CamposRestritosMixin
from .enums import (
    AcaoHistoricoOrcamentoEnum,
    MotivoRascunhoEnum,
    MotivoReprovacaoEnum,
    StatusOrcamentoEnum,
    TipoOrcamentoEnum,
    TipoPrecoItemOrcamentoEnum,
    UnidadeMedidaEnum,
    FormaEnvioOrcamentoEnum
)
from .fluxo import (
    DIAS_VALIDADE_ORCAMENTO,
    aplicar_aprovacao_de_reprovado,
    aplicar_reativacao,
    calcular_aprovacao_de_reprovado,
    calcular_reativacao,
    registrar_aprovacao,
    registrar_transicao,
    renovacao_mantem_preco_sem_respaldo,
    status_apos_aprovacao_de_reprovado,
    status_apos_reativacao,
)
from .models import (
    HistoricoOrcamento,
    ItemOrcamento,
    Orcamento,
    ReatribuicaoAvaliadorOrcamento,
)

UNIDADES_FIXO_PERMITIDAS = frozenset({
    UnidadeMedidaEnum.UNIDADE.value,
    UnidadeMedidaEnum.METRO.value,
    UnidadeMedidaEnum.METRO_QUADRADO.value,
    UnidadeMedidaEnum.QUILOMETRO.value,
    UnidadeMedidaEnum.HORA.value,
    UnidadeMedidaEnum.DIA.value,
})

VALOR_MAXIMO_ORCAMENTO = Decimal("99999999.99")

# Sem esta permissão, os valores do orçamento não vêm na resposta.
PERMISSAO_VER_VALORES = "orcamentos.ver_valores_orcamento"


class ValidacaoClienteAtivoOrcamentoMixin:
    def _validar_cliente_ativo(self, orcamento):
        if orcamento.cliente is None:
            raise serializers.ValidationError({
                "cliente": (
                    "O orçamento não possui "
                    "cliente definido."
                )
            })

        if not orcamento.cliente.ativo:
            raise serializers.ValidationError({
                "cliente": (
                    "O cliente deve estar ativo "
                    "para esta operação."
                )
            })


def obter_mensagem_inelegibilidade_avaliador(colaborador):
    """
    Confere se o colaborador pode ser o avaliador responsável de um
    orçamento e devolve a mensagem do primeiro requisito que ele não
    cumpre, ou None se ele for elegível.
    """
    return obter_mensagem_inelegibilidade(
        colaborador,
        papel="avaliador",
        permissao="orcamentos.avaliar_orcamento",
        mensagem_cargo=(
            "A avaliação técnica deve ser "
            "atribuída a um Técnico ou Gestor."
        ),
        mensagem_permissao=(
            "O avaliador não possui permissão "
            "para realizar avaliações "
            "de orçamento."
        )
    )


class ValidacaoAvaliadorMixin:
    def _validar_elegibilidade_avaliador(
        self,
        avaliador,
        campo_erro=None
    ):
        mensagem = obter_mensagem_inelegibilidade_avaliador(
            avaliador
        )

        if mensagem:
            self._erro_elegibilidade_avaliador(
                campo_erro,
                mensagem
            )

    def _erro_elegibilidade_avaliador(
        self,
        campo_erro,
        mensagem
    ):
        if campo_erro:
            raise serializers.ValidationError({
                campo_erro: mensagem
            })

        raise serializers.ValidationError(
            mensagem
        )


class ValidacaoAvaliadorResponsavelMixin:
    """
    Avaliação técnica: só o avaliador responsável atual trabalha nela, e só
    com o orçamento em avaliação técnica.
    """

    def _validar_status_avaliacao_tecnica(
        self,
        orcamento
    ):
        if (
            orcamento.status
            != StatusOrcamentoEnum.AVALIACAO_TECNICA.value
        ):
            raise serializers.ValidationError(
                "O orçamento não está na etapa "
                "de avaliação técnica."
            )

    def _validar_avaliador_responsavel(
        self,
        orcamento,
        verbo
    ):
        request = self.context[
            "request"
        ]

        avaliador = (
            orcamento.avaliador_responsavel
        )

        # Sem avaliador, ninguém é o responsável.
        if (
            avaliador is None
            or avaliador.usuario_id != request.user.id
        ):
            raise PermissionDenied(
                f"Somente o avaliador responsável pode {verbo} "
                "esta avaliação técnica."
            )


class SnapshotClienteMixin:
    def _aplicar_snapshot_cliente(
        self,
        orcamento
    ):
        cliente = orcamento.cliente

        orcamento.cliente_nome = cliente.nome
        orcamento.cliente_documento = cliente.documento
        orcamento.cliente_telefone = cliente.telefone
        orcamento.cliente_email = cliente.email or ""

        orcamento.save(
            update_fields=[
                "cliente_nome",
                "cliente_documento",
                "cliente_telefone",
                "cliente_email",
            ]
        )


class EnderecoOrcamentoMixin:
    def _resolver_endereco_cliente(
        self,
        cliente,
        endereco_id
    ):
        if endereco_id is None:
            return None

        if cliente is None:
            raise serializers.ValidationError({
                "endereco_cliente": (
                    "Selecione um cliente antes "
                    "de selecionar o endereço."
                )
            })

        endereco = cliente.enderecos.filter(id=endereco_id).first()

        if endereco is None:
            raise serializers.ValidationError({
                "endereco_cliente": (
                    "O endereço selecionado não "
                    "pertence ao cliente informado."
                )
            })

        return endereco

    def _aplicar_snapshot_endereco(self, orcamento):
        endereco = orcamento.endereco_cliente

        if endereco is None:
            raise serializers.ValidationError({
                "endereco_cliente": (
                    "É necessário informar o local de execução "
                    "para avançar o orçamento."
                )
            })

        orcamento.cep_execucao = endereco.cep
        orcamento.logradouro_execucao = endereco.logradouro
        orcamento.numero_execucao = endereco.numero
        orcamento.complemento_execucao = endereco.complemento or ""
        orcamento.bairro_execucao = endereco.bairro
        orcamento.cidade_execucao =  endereco.cidade
        orcamento.estado_execucao = endereco.estado

        orcamento.save(
            update_fields=[
                "cep_execucao",
                "logradouro_execucao",
                "numero_execucao",
                "complemento_execucao",
                "bairro_execucao",
                "cidade_execucao",
                "estado_execucao",
            ]
        )


class CriacaoItemOrcamentoMixin:
    def _criar_item_a_partir_servico(
        self,
        orcamento,
        servico,
        quantidade=None
    ):
        if (servico.tipo_preco == TipoPrecoItemOrcamentoEnum.FIXO.value):
            unidade_medida = servico.unidade_medida
            preco_unitario = servico.preco

        else:
            unidade_medida = None
            quantidade = None
            preco_unitario = None

        return ItemOrcamento.objects.create(
            orcamento=orcamento,
            servico=servico,

            nome_servico= servico.nome,
            descricao_servico= servico.descricao or "",
            tipo_preco= servico.tipo_preco,
            unidade_medida= unidade_medida,
            quantidade= quantidade,
            preco_unitario = preco_unitario,
        )


class CalculoValorTotalMixin:
    def _calcular_valor_total(self, orcamento):
        valor_total = Decimal("0.00")

        for item in orcamento.itens.all():
            subtotal = item.subtotal

            if subtotal is None:
                raise serializers.ValidationError({
                    "itens": (
                        f"O item {item.id} não possui "
                        "quantidade ou preço unitário "
                        "definidos."
                    )
                })

            valor_total += subtotal

        if (valor_total > VALOR_MAXIMO_ORCAMENTO):
            raise serializers.ValidationError({
                "itens": (
                    "O valor total do orçamento "
                    "ultrapassa o limite permitido "
                    "de R$ 99.999.999,99."
                )
            })

        return valor_total


class PrazoValidadeOrcamentoMixin:
    def _calcular_data_validade(self, concluido_em):
        return (
            timezone.localdate(
                concluido_em
            )
            + timedelta(
                days=DIAS_VALIDADE_ORCAMENTO
            )
        )


class ValidacaoUsuarioDecisaoMixin:
    def _validar_usuario_decisao(self):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.decidir_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para registrar a decisão do orçamento."
            )


class DecisaoOrcamentoMixin(
    ValidacaoClienteAtivoOrcamentoMixin,
    ValidacaoUsuarioDecisaoMixin
):
    def _validar_decisao_orcamento(self, orcamento):
        if (orcamento.status != StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value):
            raise serializers.ValidationError(
                "O orçamento não está aguardando aprovação."
            )

        if orcamento.data_validade is None:
            raise serializers.ValidationError(
                "O orçamento não possui data de validade definida."
            )

        if orcamento.esta_vencido:
            raise serializers.ValidationError(
                "O orçamento está vencido e não pode "
                "receber uma decisão."
            )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_decisao()

    def _obter_orcamento_bloqueado_para_decisao(self, instance):
        orcamento = (
            Orcamento.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        self._validar_decisao_orcamento(
            orcamento
        )

        return orcamento

    def _aplicar_registro_decisao(
        self,
        orcamento,
        status,
        campos_alterados=(),
        dados=None
    ):
        request = self.context["request"]

        orcamento.decisao_em = timezone.now()
        orcamento.decisao_registrada_por = request.user

        registrar_transicao(
            orcamento,
            status,
            AcaoHistoricoOrcamentoEnum.DECISAO,
            request.user,
            campos_alterados=[
                "decisao_em",
                "decisao_registrada_por",
                *campos_alterados,
            ],
            dados=dados
        )


class ReativacaoOrcamentoMixin(
    ValidacaoClienteAtivoOrcamentoMixin
):
    def _validar_orcamento_reativavel(self, orcamento):
        if orcamento.status not in {
            StatusOrcamentoEnum.A_ENVIAR.value,
            StatusOrcamentoEnum.AGUARDANDO_APROVACAO.value,
        }:
            raise serializers.ValidationError(
                "Somente orçamentos com status A enviar ou "
                "Aguardando aprovação podem ser reativados."
            )

        if not orcamento.esta_vencido:
            raise serializers.ValidationError(
                "Somente orçamentos vencidos podem ser reativados."
            )

        self._validar_cliente_ativo(
            orcamento
        )

    def _validar_usuario_reativacao(self):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.reativar_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para reativar orçamentos."
            )

    def _validar_usuario_preco_sem_respaldo(self, calculo):
        # Confirmar a renovação vale como aprovação dos preços que não vêm
        # do catálogo, e só quem pode precificar os aprova.
        if not renovacao_mantem_preco_sem_respaldo(
            calculo
        ):
            return

        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.precificar_orcamento"
        ):
            raise PermissionDenied(
                "Este orçamento mantém preços que não vêm do "
                "catálogo (itens por avaliação ou itens com aviso). "
                "Somente quem pode precificar orçamentos pode "
                "confirmar a renovação."
            )

    def _validar_limite_reativacao(self, calculo):
        # Sem renovação, o catálogo não é consultado e o total não muda.
        if not calculo["renovar"]:
            return

        if (calculo["valor_total_novo"] > VALOR_MAXIMO_ORCAMENTO):
            raise serializers.ValidationError(
                "Com os preços atuais do catálogo, o valor total "
                "do orçamento ultrapassaria o limite permitido "
                "de R$ 99.999.999,99."
            )


class AprovacaoOrcamentoReprovadoMixin(
    ReativacaoOrcamentoMixin
):
    def _validar_reprovado_aprovavel(self, orcamento):
        if (orcamento.status != StatusOrcamentoEnum.REPROVADO.value):
            raise serializers.ValidationError(
                "Somente orçamentos com status Reprovado podem ser "
                "aprovados por esta operação."
            )

        if orcamento.data_validade is None:
            raise serializers.ValidationError(
                "O orçamento não possui data de validade definida."
            )

        self._validar_cliente_ativo(
            orcamento
        )


class ValidacaoMotivoRascunhoMixin:
    def _validar_motivo_rascunho(self, motivo, descricao):
        descricao = (descricao or "").strip()

        if not motivo:
            raise serializers.ValidationError({
                "motivo_rascunho": (
                    "Informe o motivo para o orçamento "
                    "permanecer como rascunho."
                )
            })

        if (motivo == MotivoRascunhoEnum.OUTRO.value and not descricao):
            raise serializers.ValidationError({
                "descricao_motivo_rascunho": (
                    "A descrição é obrigatória "
                    "quando o motivo for Outro."
                )
            })


class ValidacaoUnicidadeServicoOrcamentoMixin:
    def _validar_servicos_unicos(self, servicos_ids, campo_erro="itens"):
        if (len(servicos_ids) == len(set(servicos_ids))):
            return

        mensagem = (
            "Um mesmo serviço não pode "
            "aparecer mais de uma vez "
            "no orçamento."
        )

        if campo_erro:
            raise serializers.ValidationError({
                campo_erro: mensagem
            })

        raise serializers.ValidationError(
            mensagem
        )


class ValidacaoSubtotalMixin:
    def _validar_subtotal(
        self,
        quantidade,
        preco_unitario,
    ):
        subtotal = (
            quantidade * preco_unitario
        ).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

        if (subtotal > VALOR_MAXIMO_ORCAMENTO):
            raise serializers.ValidationError(
                "O subtotal do item ultrapassa "
                "o valor máximo permitido para "
                "um orçamento."
            )

        return subtotal


class ValidacaoFixoMixin(ValidacaoSubtotalMixin):
    def _validar_novo_servico_fixo( 
        self, 
        servico, 
        quantidade, 
        campo_servico="servico", 
        campo_quantidade="quantidade" 
    ): 
        if not servico.ativo: 
            raise serializers.ValidationError({ 
                campo_servico: ( 
                    f"O serviço {servico.nome} está inativo." 
                ) 
            }) 
 
        if (servico.tipo_preco != TipoPrecoItemOrcamentoEnum.FIXO.value): 
            raise serializers.ValidationError({ 
                campo_servico: ( 
                    f"O serviço {servico.nome} não é de preço fixo." 
                ) 
            })
 
        if quantidade is None: 
            raise serializers.ValidationError({ 
                campo_quantidade: ( 
                    "A quantidade é obrigatória para serviços de preço fixo."
                ) 
            }) 
 
        if quantidade <= Decimal("0"): 
            raise serializers.ValidationError({ 
                campo_quantidade: ( 
                    "A quantidade deve ser maior que zero." 
                ) 
            }) 
 
        if servico.preco is None: 
            raise serializers.ValidationError({ 
                campo_servico: ( 
                    f"O serviço {servico.nome} não possui preço definido." 
                )
            }) 
 
        if servico.preco <= Decimal("0"): 
            raise serializers.ValidationError({ 
                campo_servico: ( 
                    f"O preço do serviço {servico.nome} deve ser maior que zero." 
                ) 
            }) 
 
        if not servico.unidade_medida: 
            raise serializers.ValidationError({ 
                campo_servico: ( 
                    f"O serviço {servico.nome} não possui unidade de medida." 
                ) 
            }) 
 
        self._validar_unidade_quantidade_fixo( 
            unidade_medida=servico.unidade_medida, 
            quantidade=quantidade, 
            campo_unidade=campo_servico, 
            campo_quantidade=campo_quantidade, 
            descricao=( 
                f"O serviço {servico.nome}" 
            ) 
        )

        self._validar_subtotal(
            quantidade,
            servico.preco,
        )

    def _validar_item_fixo_existente(
        self,
        item,
        quantidade,
        campo_erro="itens"
    ):
        if (
            item.tipo_preco
            != TipoPrecoItemOrcamentoEnum.FIXO.value
        ):
            raise serializers.ValidationError({
                campo_erro: (
                    f"O item {item.id} não é "
                    "um item de preço fixo."
                )
            })

        if quantidade is None:
            raise serializers.ValidationError({
                campo_erro: (
                    f"A quantidade do item {item.id} "
                    "é obrigatória."
                )
            })

        if quantidade <= Decimal("0"):
            raise serializers.ValidationError({
                campo_erro: (
                    f"A quantidade do item {item.id} "
                    "deve ser maior que zero."
                )
            })

        if item.preco_unitario is None:
            raise serializers.ValidationError({
                campo_erro: (
                    f"O item {item.id} não possui "
                    "preço definido."
                )
            })

        if item.preco_unitario <= Decimal("0"):
            raise serializers.ValidationError({
                campo_erro: (
                    f"O preço do item {item.id} deve "
                    "ser maior que zero."
                )
            })

        if not item.unidade_medida:
            raise serializers.ValidationError({
                campo_erro: (
                    f"O item {item.id} não possui "
                    "unidade de medida."
                )
            })

        self._validar_unidade_quantidade_fixo(
            unidade_medida=item.unidade_medida,
            quantidade=quantidade,
            campo_unidade=campo_erro,
            campo_quantidade=campo_erro,
            descricao=(
                f"O item {item.id}"
            )
        )

        self._validar_subtotal(
            quantidade,
            item.preco_unitario,
        )

    def _validar_unidade_quantidade_fixo( 
        self, 
        unidade_medida, 
        quantidade, 
        campo_unidade, 
        campo_quantidade, 
        descricao 
    ): 
        if (unidade_medida not in UNIDADES_FIXO_PERMITIDAS):
            raise serializers.ValidationError({ 
                campo_unidade: ( 
                    f"{descricao} possui uma unidade " 
                    "de medida inválida para preço fixo." 
                ) 
            }) 
 
        if ( 
            unidade_medida == UnidadeMedidaEnum.UNIDADE.value 
            and quantidade != quantidade.to_integral_value() 
        ): 
            raise serializers.ValidationError({ 
                campo_quantidade: ( 
                    f"{descricao} é medido por Unidade " 
                    "e deve possuir quantidade inteira." 
                ) 
            })


class ObservacoesPropostaMixin:
    def _aplicar_observacoes(
        self,
        orcamento,
        dados_validados
    ):
        # Sem o campo no corpo, o texto gravado continua o mesmo.
        if "observacoes" not in dados_validados:
            return []

        orcamento.observacoes = dados_validados[
            "observacoes"
        ]

        return ["observacoes"]


class ConclusaoComercialOrcamentoMixin(
    CalculoValorTotalMixin,
    PrazoValidadeOrcamentoMixin
):
    def _concluir_orcamento_para_envio(
        self,
        orcamento,
        acao,
        campos_alterados=()
    ):
        valor_total = self._calcular_valor_total(orcamento)

        agora = timezone.now()

        orcamento.valor_total = valor_total

        orcamento.concluido_em = agora

        orcamento.data_validade = self._calcular_data_validade(agora)

        registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.A_ENVIAR,
            acao,
            self.context["request"].user,
            campos_alterados=[
                "valor_total",
                "concluido_em",
                "data_validade",
                "motivo_rascunho",
                "descricao_motivo_rascunho",
                *campos_alterados,
            ]
        )


class AvancoOrcamentoDefinicaoTecnicaOuEnvioMixin(
    ValidacaoClienteAtivoOrcamentoMixin,
    SnapshotClienteMixin,
    EnderecoOrcamentoMixin,
    ConclusaoComercialOrcamentoMixin
):
    def _avancar_orcamento_para_definicao_tecnica_ou_envio(self, orcamento, acao):
        self._validar_cliente_ativo(orcamento)

        self._aplicar_snapshot_cliente(orcamento)

        self._aplicar_snapshot_endereco(orcamento)

        possui_avaliacao = (
            orcamento.itens.filter(
                tipo_preco=TipoPrecoItemOrcamentoEnum.AVALIACAO.value
            ).exists()
        )

        orcamento.motivo_rascunho = ""
        orcamento.descricao_motivo_rascunho = ""

        if possui_avaliacao:
            registrar_transicao(
                orcamento,
                StatusOrcamentoEnum.DEFINICAO_TECNICA,
                acao,
                self.context["request"].user,
                campos_alterados=[
                    "motivo_rascunho",
                    "descricao_motivo_rascunho",
                ]
            )

            return

        self._concluir_orcamento_para_envio(orcamento, acao)


class SincronizacaoItensMixin(
    ValidacaoFixoMixin,
    ValidacaoUnicidadeServicoOrcamentoMixin,
    CriacaoItemOrcamentoMixin
):
    def _resolver_itens(
        self,
        orcamento,
        itens_dados
    ):
        itens_existentes = {
            item.id: item
            for item in orcamento.itens.all()
        }

        ids_recebidos = set()
        servicos_ids = []
        itens_resolvidos = []

        for dados_item in itens_dados:
            id_item = dados_item.get("id")

            if id_item is not None:
                if id_item in ids_recebidos:
                    raise serializers.ValidationError({
                        "itens": (
                            f"O item {id_item} foi informado "
                            "mais de uma vez."
                        )
                    })

                item = itens_existentes.get(
                    id_item
                )

                if item is None:
                    raise serializers.ValidationError({
                        "itens": (
                            f"O item {id_item} não pertence "
                            "a este orçamento."
                        )
                    })

                quantidade = dados_item.get("quantidade", item.quantidade)

                self._validar_item_existente(item, quantidade)

                servico_id = item.servico_id

                ids_recebidos.add(id_item)

                item_resolvido = {
                    "item": item,
                    "quantidade": quantidade,
                    "tipo_preco": item.tipo_preco,
                }

            else:
                servico = dados_item[
                    "servico"
                ]

                quantidade = dados_item.get(
                    "quantidade"
                )

                self._validar_novo_servico(servico, quantidade)

                servico_id = servico.id

                item_resolvido = {
                    "servico": servico,
                    "quantidade": quantidade,
                    "tipo_preco": servico.tipo_preco,
                }

            servicos_ids.append(servico_id)

            itens_resolvidos.append(item_resolvido)

        self._validar_servicos_unicos(servicos_ids)

        return itens_resolvidos

    def _validar_item_existente(
        self,
        item,
        quantidade
    ):
        if (item.tipo_preco == TipoPrecoItemOrcamentoEnum.FIXO.value):
            self._validar_item_fixo_existente(
                item,
                quantidade,
                campo_erro="itens"
            )

            return

        if (item.tipo_preco == TipoPrecoItemOrcamentoEnum.AVALIACAO.value):
            if quantidade is not None:
                raise serializers.ValidationError({
                    "itens": (
                        f"A quantidade do item "
                        f"{item.id} somente será definida "
                        "na etapa de precificação."
                    )
                })

            return

        raise serializers.ValidationError({
            "itens": (
                f"O item {item.id} possui "
                "tipo de preço inválido."
            )
        })

    def _validar_novo_servico(
        self,
        servico,
        quantidade
    ):
        if (servico.tipo_preco == TipoPrecoItemOrcamentoEnum.FIXO.value):
            self._validar_novo_servico_fixo(
                servico,
                quantidade,
                campo_servico="itens",
                campo_quantidade="itens"
            )

            return

        if (servico.tipo_preco == TipoPrecoItemOrcamentoEnum.AVALIACAO.value):
            if quantidade is not None:
                raise serializers.ValidationError({
                    "itens": (
                        f"A quantidade do serviço "
                        f"{servico.nome} somente será "
                        "definida na etapa de precificação."
                    )
                })

            return

        raise serializers.ValidationError({
            "itens": (
                f"O serviço {servico.nome} possui tipo de preço inválido."
            )
        })

    def _sincronizar_itens(
        self,
        orcamento,
        itens_resolvidos
    ):
        ids_manter = [
            dados["item"].id
            for dados in itens_resolvidos
            if "item" in dados
        ]

        # Primeiro remove os itens que não fazem mais parte
        # da composição final.
        # Remove primeiro os itens ausentes da composição final,
        # inclusive para liberar combinações (orcamento, servico)
        # que possam ser recriadas em seguida.
        orcamento.itens.exclude(id__in=ids_manter).delete()

        # Depois atualiza existentes e cria novos.
        for dados in itens_resolvidos:
            if "item" in dados:
                item = dados["item"]

                quantidade = dados["quantidade"]

                if (item.quantidade != quantidade):
                    item.quantidade = quantidade

                    item.save(
                        update_fields=["quantidade"]
                    )

                continue

            self._criar_item_a_partir_servico(
                orcamento,
                dados["servico"],
                dados["quantidade"]
            )


class NomeUsuarioMixin:
    def _obter_nome_usuario(self, usuario):
        if usuario is None:
            return None

        if hasattr(usuario, "colaborador"):
            return usuario.colaborador.nome

        nome = str(usuario.first_name or "").strip()

        if nome:
            return nome

        return usuario.username


class ItemOrcamentoLeituraSerializer(
    CamposRestritosMixin,
    serializers.ModelSerializer
):
    permissao_campos_restritos = PERMISSAO_VER_VALORES

    campos_restritos = (
        "preco_unitario",
        "subtotal",
        "descricao_valor_zero",
    )

    subtotal = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True
    )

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
            "preco_unitario",
            "parecer_tecnico",
            "descricao_valor_zero",
            "subtotal",
        ]

        read_only_fields = fields


class OrcamentoListaSerializer(
    CamposRestritosMixin,
    serializers.ModelSerializer
):
    permissao_campos_restritos = PERMISSAO_VER_VALORES

    campos_restritos = ("valor_total",)

    cliente_nome = serializers.SerializerMethodField()

    tipo_orcamento = serializers.SerializerMethodField()

    esta_vencido = serializers.BooleanField(read_only=True)

    class Meta:
        model = Orcamento

        fields = [
            "id",
            "cliente_nome",
            "criado_em",
            "concluido_em",
            "tipo_orcamento",
            "valor_total",
            "status",
            "avaliador_responsavel",
            "esta_vencido",
        ]

        read_only_fields = fields

    def get_cliente_nome(self, obj):
        if (
            obj.status == StatusOrcamentoEnum.RASCUNHO.value
            and obj.cliente
        ):
            return obj.cliente.nome

        return obj.cliente_nome

    def get_tipo_orcamento(self, obj):
        tipos = {item.tipo_preco for item in obj.itens.all()}

        if tipos == {TipoPrecoItemOrcamentoEnum.FIXO.value}:
            return TipoOrcamentoEnum.FIXO.value

        if tipos == {TipoPrecoItemOrcamentoEnum.AVALIACAO.value}:
            return TipoOrcamentoEnum.AVALIACAO.value

        if tipos:
            return TipoOrcamentoEnum.FIXO_AVALIACAO.value

        return TipoOrcamentoEnum.SEM_ITENS.value


class OrcamentoDetalheSerializer(
    CamposRestritosMixin,
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    # Os valores de cada item ficam a cargo do serializer dos itens.
    permissao_campos_restritos = PERMISSAO_VER_VALORES

    campos_restritos = ("valor_total",)

    cliente_resumo = serializers.SerializerMethodField()

    endereco_resumo = serializers.SerializerMethodField()

    itens = ItemOrcamentoLeituraSerializer(many=True, read_only=True)

    esta_vencido = serializers.BooleanField(read_only=True)

    quantidade_reatribuicoes_avaliador = serializers.SerializerMethodField()

    avaliador_responsavel_nome = serializers.SerializerMethodField()

    avaliacao_realizada_por_nome = serializers.SerializerMethodField()

    enviado_por_nome = serializers.SerializerMethodField()

    decisao_registrada_por_nome = serializers.SerializerMethodField()

    # Nulo nos orçamentos sem ordem de serviço: os que não foram
    # aprovados e os aprovados antes da criação automática da OS.
    ordem_servico = serializers.PrimaryKeyRelatedField(read_only=True)


    class Meta:
        model = Orcamento

        fields = [
            "id",

            "cliente",
            "cliente_resumo",
            "endereco_cliente",
            "endereco_resumo",

            "criado_por",
            "status",

            "motivo_rascunho",
            "descricao_motivo_rascunho",
            "observacoes",

            "cliente_nome",
            "cliente_documento",
            "cliente_telefone",
            "cliente_email",

            "cep_execucao",
            "logradouro_execucao",
            "numero_execucao",
            "complemento_execucao",
            "bairro_execucao",
            "cidade_execucao",
            "estado_execucao",

            "avaliador_responsavel",
            "avaliador_responsavel_nome",
            "data_avaliacao",

            "avaliacao_realizada_por",
            "avaliacao_realizada_por_nome",
            "avaliacao_concluida_em",

            "quantidade_reatribuicoes_avaliador",

            "valor_total",

            "criado_em",
            "concluido_em",
            "data_validade",

            "forma_envio",
            "enviado_em",
            "enviado_por",
            "enviado_por_nome",
            "email_envio",

            "decisao_em",
            "decisao_registrada_por",
            "decisao_registrada_por_nome",
            "motivo_reprovacao",
            "descricao_motivo_reprovacao",

            "ordem_servico",

            "esta_vencido",
            "itens",
        ]

        read_only_fields = fields


    def get_cliente_resumo(self, obj):
        if (obj.status != StatusOrcamentoEnum.RASCUNHO.value):
            return None

        if obj.cliente is None:
            return None

        return {
            "id": obj.cliente.id,
            "nome": obj.cliente.nome,
            "telefone": obj.cliente.telefone,
        }


    def get_endereco_resumo(self, obj):
        if (obj.status != StatusOrcamentoEnum.RASCUNHO.value):
            return None

        if obj.endereco_cliente is None:
            return None

        endereco = obj.endereco_cliente

        return {
            "id": endereco.id,
            "cep": endereco.cep,
            "logradouro": endereco.logradouro,
            "numero": endereco.numero,
            "complemento": endereco.complemento,
            "bairro": endereco.bairro,
            "cidade": endereco.cidade,
            "estado": endereco.estado,
        }


    def get_quantidade_reatribuicoes_avaliador(self, obj):
        return (obj.reatribuicoes_avaliador.count())


    def get_avaliador_responsavel_nome(self, obj):
        if obj.avaliador_responsavel is None:
            return None

        return obj.avaliador_responsavel.nome


    def get_avaliacao_realizada_por_nome(self, obj):
        if obj.avaliacao_realizada_por is None:
            return None

        return obj.avaliacao_realizada_por.nome


    def get_enviado_por_nome(self, obj):
        return self._obter_nome_usuario(obj.enviado_por)


    def get_decisao_registrada_por_nome(self, obj):
        return self._obter_nome_usuario(obj.decisao_registrada_por)


class ReatribuicaoAvaliadorLeituraSerializer(serializers.ModelSerializer):
    avaliador_anterior_nome = serializers.CharField(
        source="avaliador_anterior.nome",
        read_only=True
    )

    avaliador_novo_nome = serializers.CharField(
        source="avaliador_novo.nome",
        read_only=True
    )

    alterado_por_nome = serializers.SerializerMethodField()

    class Meta:
        model = ReatribuicaoAvaliadorOrcamento

        fields = [
            "id",
            "orcamento",

            "avaliador_anterior",
            "avaliador_anterior_nome",

            "avaliador_novo",
            "avaliador_novo_nome",

            "alterado_por",
            "alterado_por_nome",

            "motivo",

            "data_anterior",
            "data_nova",

            "alterado_em",
        ]

        read_only_fields = fields

    def get_alterado_por_nome(
        self,
        obj
    ):
        if obj.alterado_por.first_name:
            return obj.alterado_por.first_name

        return obj.alterado_por.username


class HistoricoOrcamentoLeituraSerializer(
    NomeUsuarioMixin,
    serializers.ModelSerializer
):
    usuario_nome = serializers.SerializerMethodField()

    class Meta:
        model = HistoricoOrcamento

        fields = [
            "id",
            "acao",
            "status_anterior",
            "status_novo",
            "usuario",
            "usuario_nome",
            "registrado_em",
            "motivo",
            "dados",
        ]

        read_only_fields = fields

    def get_usuario_nome(self, obj):
        return self._obter_nome_usuario(obj.usuario)


class ItemOrcamentoCriacaoSerializer(
    ValidacaoFixoMixin,
    serializers.Serializer
):
    servico = serializers.PrimaryKeyRelatedField(
        queryset=Servico.objects.filter(
            ativo=True
        )
    )

    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        required=False,
        allow_null=True
    )

    def validate(self, dados):
        servico = dados["servico"]
        quantidade = dados.get("quantidade")

        if (
            servico.tipo_preco
            == TipoPrecoItemOrcamentoEnum.FIXO.value
        ):
            self._validar_novo_servico_fixo(
                servico,
                quantidade
            )

        elif (
            servico.tipo_preco
            == TipoPrecoItemOrcamentoEnum.AVALIACAO.value
        ):
            self._validar_servico_avaliacao(
                quantidade
            )

        else:
            raise serializers.ValidationError(
                "O serviço possui um tipo de preço inválido."
            )

        return dados

    def _validar_servico_avaliacao(
        self,
        quantidade
    ):
        if quantidade is not None:
            raise serializers.ValidationError({
                "quantidade": (
                    "A quantidade de um serviço sob "
                    "avaliação será definida posteriormente."
                )
            })


class OrcamentoCriarSerializer(
    CamposRestritosMixin,
    ValidacaoMotivoRascunhoMixin,
    ValidacaoUnicidadeServicoOrcamentoMixin,
    AvancoOrcamentoDefinicaoTecnicaOuEnvioMixin,
    CriacaoItemOrcamentoMixin,
    # EnderecoOrcamentoMixin,
    serializers.ModelSerializer
):
    # Vale na resposta do cadastro.
    permissao_campos_restritos = PERMISSAO_VER_VALORES

    campos_restritos = ("valor_total",)

    cliente = serializers.PrimaryKeyRelatedField(
        queryset=Cliente.objects.filter(
            ativo=True
        ),
        required=False,
        allow_null=True
    )

    endereco_cliente = serializers.IntegerField(
        min_value=1,
        write_only=True,
        required=False,
        allow_null=True
    )

    itens = ItemOrcamentoCriacaoSerializer(
        many=True,
        write_only=True,
        required=False
    )

    class Meta:
        model = Orcamento

        fields = [
            "id",
            "cliente",
            "endereco_cliente",

            "motivo_rascunho",
            "descricao_motivo_rascunho",
            "observacoes",

            "itens",

            "status",
            "valor_total",
            "criado_em",
            "concluido_em",
            "data_validade",
        ]

        read_only_fields = [
            "id",
            "status",
            "valor_total",
            "criado_em",
            "concluido_em",
            "data_validade",
        ]

    def validate(self, dados):
        cliente = dados.get("cliente")

        endereco_id = dados.get(
            "endereco_cliente"
        )

        itens = dados.get(
            "itens",
            []
        )

        endereco = self._resolver_endereco_cliente(
            cliente,
            endereco_id
        )

        servicos_ids = [
            item["servico"].id
            for item in itens
        ]

        self._validar_servicos_unicos(
            servicos_ids
        )

        completo = (
            cliente is not None
            and endereco is not None
            and len(itens) > 0
        )

        if not completo:
            motivo = dados.get(
                "motivo_rascunho"
            )

            descricao = dados.get(
                "descricao_motivo_rascunho",
                ""
            )

            self._validar_motivo_rascunho(
                motivo,
                descricao
            )

        self._endereco = endereco
        self._completo = completo

        return dados

    @transaction.atomic
    def create(self, validated_data):
        itens = validated_data.pop(
            "itens",
            []
        )

        validated_data.pop(
            "endereco_cliente",
            None
        )

        request = self.context["request"]

        orcamento = Orcamento.objects.create(
            criado_por=request.user,
            endereco_cliente=self._endereco,
            **validated_data
        )

        for dados_item in itens:
            self._criar_item_a_partir_servico(
                orcamento,
                dados_item["servico"],
                dados_item.get("quantidade")
            )

        if self._completo:
            self._avancar_orcamento_para_definicao_tecnica_ou_envio(
                orcamento,
                AcaoHistoricoOrcamentoEnum.CRIACAO
            )

        else:
            registrar_transicao(
                orcamento,
                StatusOrcamentoEnum.RASCUNHO,
                AcaoHistoricoOrcamentoEnum.CRIACAO,
                request.user
            )

        return orcamento


class ItemOrcamentoAtualizacaoSerializer(
    serializers.Serializer
):
    id = serializers.IntegerField(
        required=False,
        min_value=1
    )

    servico = serializers.PrimaryKeyRelatedField(
        queryset=Servico.objects.filter(
            ativo=True
        ),
        required=False
    )

    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        required=False,
        allow_null=True
    )

    def validate(self, dados):
        id_item = dados.get("id")
        servico = dados.get("servico")

        if (
            id_item is None
            and servico is None
        ):
            raise serializers.ValidationError(
                "Informe o id de um item existente "
                "ou um serviço para criar um novo item."
            )

        if (
            id_item is not None
            and servico is not None
        ):
            raise serializers.ValidationError(
                "Para um item existente, informe apenas "
                "o id. Para um novo item, informe o serviço."
            )

        return dados


class OrcamentoRascunhoAtualizarSerializer(
    CamposRestritosMixin,
    ValidacaoMotivoRascunhoMixin,
    AvancoOrcamentoDefinicaoTecnicaOuEnvioMixin,
    EnderecoOrcamentoMixin,
    SincronizacaoItensMixin,
    serializers.ModelSerializer
):
    # Vale na resposta da edição do rascunho.
    permissao_campos_restritos = PERMISSAO_VER_VALORES

    campos_restritos = ("valor_total",)

    cliente = serializers.PrimaryKeyRelatedField(
        queryset=Cliente.objects.filter(
            ativo=True
        ),
        required=False,
        allow_null=True
    )

    endereco_cliente = serializers.IntegerField(
        min_value=1,
        write_only=True,
        required=False,
        allow_null=True
    )

    itens = ItemOrcamentoAtualizacaoSerializer(
        many=True,
        write_only=True,
        required=False
    )

    class Meta:
        model = Orcamento

        fields = [
            "id",
            "cliente",
            "endereco_cliente",

            "motivo_rascunho",
            "descricao_motivo_rascunho",
            "observacoes",

            "itens",

            "status",
            "valor_total",
            "criado_em",
            "concluido_em",
            "data_validade",
        ]

        read_only_fields = [
            "id",
            "status",
            "valor_total",
            "criado_em",
            "concluido_em",
            "data_validade",
        ]

    def validate(self, dados):
        if (
            self.instance.status
            != StatusOrcamentoEnum.RASCUNHO.value
        ):
            raise serializers.ValidationError(
                "Somente orçamentos em rascunho "
                "podem ser alterados por esta operação."
            )

        cliente_final = dados.get(
            "cliente",
            self.instance.cliente
        )

        cliente_alterado = (
            "cliente" in dados
            and cliente_final != self.instance.cliente
        )

        endereco_foi_informado = (
            "endereco_cliente" in dados
        )

        if endereco_foi_informado:
            endereco_final = (
                self._resolver_endereco_cliente(
                    cliente_final,
                    dados.get(
                        "endereco_cliente"
                    )
                )
            )

        elif cliente_alterado:
            endereco_final = None

        else:
            endereco_final = (
                self.instance.endereco_cliente
            )

        possui_endereco = (
            endereco_final is not None
        )

        if "itens" in dados:
            itens_resolvidos = (
                self._resolver_itens(
                    self.instance,
                    dados["itens"]
                )
            )

            possui_itens = (
                len(itens_resolvidos) > 0
            )

        else:
            possui_itens = (
                self.instance.itens.exists()
            )

        completo = (
            cliente_final is not None
            and possui_endereco
            and possui_itens
        )

        if (
            completo
            and not cliente_final.ativo
        ):
            raise serializers.ValidationError({
                "cliente": (
                    "O cliente deve estar ativo para "
                    "o orçamento avançar."
                )
            })

        if not completo:
            motivo = dados.get(
                "motivo_rascunho",
                self.instance.motivo_rascunho
            )

            descricao = dados.get(
                "descricao_motivo_rascunho",
                self.instance.descricao_motivo_rascunho
            )

            self._validar_motivo_rascunho(
                motivo,
                descricao
            )

        return dados

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        # Trava só a linha do orçamento: as relações lidas junto são
        # opcionais, e o PostgreSQL não trava o lado opcional de uma junção.
        orcamento = (
            Orcamento.objects
            .select_related(
                "cliente",
                "endereco_cliente"
            )
            .select_for_update(of=("self",))
            .get(pk=instance.pk)
        )

        if (
            orcamento.status
            != StatusOrcamentoEnum.RASCUNHO.value
        ):
            raise serializers.ValidationError(
                "O orçamento não está mais "
                "em rascunho."
            )

        cliente_foi_informado = (
            "cliente" in validated_data
        )

        cliente_novo = validated_data.get(
            "cliente",
            orcamento.cliente
        )

        cliente_alterado = (
            cliente_foi_informado
            and cliente_novo != orcamento.cliente
        )

        endereco_foi_informado = (
            "endereco_cliente"
            in validated_data
        )

        endereco_id = validated_data.pop(
            "endereco_cliente",
            None
        )

        itens_foram_informados = (
            "itens" in validated_data
        )

        itens_dados = validated_data.pop(
            "itens",
            None
        )

        orcamento = super().update(
            orcamento,
            validated_data
        )

        if endereco_foi_informado:
            endereco = (
                self._resolver_endereco_cliente(
                    orcamento.cliente,
                    endereco_id
                )
            )

            orcamento.endereco_cliente = (
                endereco
            )

            orcamento.save(
                update_fields=[
                    "endereco_cliente"
                ]
            )

        elif cliente_alterado:
            orcamento.endereco_cliente = None

            orcamento.save(
                update_fields=[
                    "endereco_cliente"
                ]
            )

        if itens_foram_informados:
            itens_resolvidos = (
                self._resolver_itens(
                    orcamento,
                    itens_dados
                )
            )

            self._sincronizar_itens(
                orcamento,
                itens_resolvidos
            )

        if not self._orcamento_esta_completo(
            orcamento
        ):
            self._validar_motivo_rascunho(
                orcamento.motivo_rascunho,
                orcamento.descricao_motivo_rascunho
            )

            return orcamento

        self._avancar_orcamento_para_definicao_tecnica_ou_envio(
            orcamento,
            AcaoHistoricoOrcamentoEnum.AVANCO
        )

        return orcamento

    def _orcamento_esta_completo(
        self,
        orcamento
    ):
        return (
            orcamento.cliente is not None
            and orcamento.endereco_cliente is not None
            and orcamento.itens.exists()
        )


class ConcluirDefinicaoTecnicaSerializer(
    ValidacaoClienteAtivoOrcamentoMixin,
    ValidacaoAvaliadorMixin,
    SincronizacaoItensMixin,
    ObservacoesPropostaMixin,
    serializers.Serializer
):
    avaliador_responsavel = (
        serializers.PrimaryKeyRelatedField(
            queryset=(
                Colaborador.objects
                .select_related("usuario")
                .all()
            )
        )
    )

    data_avaliacao = serializers.DateField()

    itens = ItemOrcamentoAtualizacaoSerializer(
        many=True
    )

    observacoes = serializers.CharField(
        max_length=1000,
        allow_blank=True,
        required=False
    )

    def validate(self, dados):
        if (
            self.instance.status
            != StatusOrcamentoEnum.DEFINICAO_TECNICA.value
        ):
            raise serializers.ValidationError(
                "O orçamento não está na etapa "
                "de definição técnica."
            )

        self._validar_cliente_ativo(
            self.instance
        )

        self._validar_usuario_definicao_tecnica()

        avaliador = dados[
            "avaliador_responsavel"
        ]

        data_avaliacao = dados[
            "data_avaliacao"
        ]

        itens = dados[
            "itens"
        ]

        self._validar_elegibilidade_avaliador(
            avaliador,
            campo_erro="avaliador_responsavel"
        )

        self._validar_data_avaliacao(
            data_avaliacao
        )

        itens_resolvidos = (
            self._resolver_itens(
                self.instance,
                itens
            )
        )

        self._validar_possui_avaliacao(
            itens_resolvidos
        )

        return dados

    def _validar_usuario_definicao_tecnica(
        self
    ):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.definir_tecnica_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para realizar a definição técnica "
                "do orçamento."
            )

    def _validar_data_avaliacao(
        self,
        data_avaliacao
    ):
        if (
            data_avaliacao
            < timezone.localdate()
        ):
            raise serializers.ValidationError({
                "data_avaliacao": (
                    "A data da avaliação não pode "
                    "ser anterior à data atual."
                )
            })

    def _validar_possui_avaliacao(
        self,
        itens_resolvidos
    ):
        possui_avaliacao = any(
            dados["tipo_preco"]
            == TipoPrecoItemOrcamentoEnum.AVALIACAO.value
            for dados in itens_resolvidos
        )

        if not possui_avaliacao:
            raise serializers.ValidationError({
                "itens": (
                    "A definição técnica deve manter "
                    "pelo menos um serviço sob avaliação."
                )
            })

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        # Trava só a linha do orçamento: as relações lidas junto são
        # opcionais, e o PostgreSQL não trava o lado opcional de uma junção.
        orcamento = (
            Orcamento.objects
            .select_related(
                "cliente"
            )
            .select_for_update(of=("self",))
            .get(pk=instance.pk)
        )

        if (
            orcamento.status
            != StatusOrcamentoEnum.DEFINICAO_TECNICA.value
        ):
            raise serializers.ValidationError(
                "O orçamento não está na etapa "
                "de definição técnica."
            )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_definicao_tecnica()

        avaliador_id = (
            validated_data[
                "avaliador_responsavel"
            ].id
        )

        avaliador = (
            Colaborador.objects
            .select_related("usuario")
            .get(pk=avaliador_id)
        )

        data_avaliacao = validated_data[
            "data_avaliacao"
        ]

        itens_dados = validated_data[
            "itens"
        ]

        # Revalida dentro da transação.
        self._validar_elegibilidade_avaliador(
            avaliador,
            campo_erro="avaliador_responsavel"
        )

        self._validar_data_avaliacao(
            data_avaliacao
        )

        # Resolve novamente usando o orçamento bloqueado.
        itens_resolvidos = (
            self._resolver_itens(
                orcamento,
                itens_dados
            )
        )

        self._validar_possui_avaliacao(
            itens_resolvidos
        )

        self._sincronizar_itens(
            orcamento,
            itens_resolvidos
        )

        # Defesa final sobre o estado persistido.
        if not orcamento.itens.filter(
            tipo_preco=(
                TipoPrecoItemOrcamentoEnum
                .AVALIACAO
                .value
            )
        ).exists():
            raise serializers.ValidationError({
                "itens": (
                    "A definição técnica deve manter "
                    "pelo menos um serviço sob avaliação."
                )
            })

        orcamento.avaliador_responsavel = (
            avaliador
        )

        orcamento.data_avaliacao = (
            data_avaliacao
        )

        campos_observacoes = (
            self._aplicar_observacoes(
                orcamento,
                validated_data
            )
        )

        registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.AVALIACAO_TECNICA,
            AcaoHistoricoOrcamentoEnum.AVANCO,
            self.context["request"].user,
            campos_alterados=[
                "avaliador_responsavel",
                "data_avaliacao",
                *campos_observacoes,
            ]
        )

        return orcamento


class ItemOrcamentoAvaliacaoTecnicaLeituraSerializer(
    serializers.ModelSerializer
):
    class Meta:
        model = ItemOrcamento

        fields = [
            "id",
            "servico",
            "nome_servico",
            "descricao_servico",
            "tipo_preco",
            "unidade_medida",
            "quantidade",
        ]

        read_only_fields = fields


class OrcamentoAvaliacaoTecnicaSerializer(
    serializers.ModelSerializer
):
    avaliador_responsavel_nome = serializers.CharField(
        source="avaliador_responsavel.nome",
        read_only=True
    )

    itens = ItemOrcamentoAvaliacaoTecnicaLeituraSerializer(
        many=True,
        read_only=True
    )

    class Meta:
        model = Orcamento

        fields = [
            "id",
            "status",

            "cliente",
            "cliente_nome",

            "observacoes",

            "cep_execucao",
            "logradouro_execucao",
            "numero_execucao",
            "complemento_execucao",
            "bairro_execucao",
            "cidade_execucao",
            "estado_execucao",

            "avaliador_responsavel",
            "avaliador_responsavel_nome",
            "data_avaliacao",

            "itens",
        ]

        read_only_fields = fields


class AcessarAvaliacaoTecnicaSerializer(
    ValidacaoAvaliadorResponsavelMixin,
    serializers.Serializer
):
    """
    Confere, sem gravar nada, se o usuário pode abrir a tela da avaliação
    técnica: só o avaliador responsável, com o orçamento em avaliação
    técnica. A elegibilidade do avaliador é conferida na conclusão.
    """

    def validate(self, dados):
        self._validar_status_avaliacao_tecnica(
            self.instance
        )

        self._validar_avaliador_responsavel(
            self.instance,
            "acessar"
        )

        return dados


class ItemAvaliacaoTecnicaSerializer(
    serializers.Serializer
):
    id = serializers.IntegerField(
        min_value=1
    )

    parecer_tecnico = serializers.CharField(
        max_length=2000,
        allow_blank=False,
        trim_whitespace=True
    )


class ConcluirAvaliacaoTecnicaSerializer(
    ValidacaoClienteAtivoOrcamentoMixin,
    ValidacaoAvaliadorMixin,
    ValidacaoAvaliadorResponsavelMixin,
    serializers.Serializer
):
    itens = ItemAvaliacaoTecnicaSerializer(
        many=True
    )

    def validate(self, dados):
        self._validar_status_avaliacao_tecnica(
            self.instance
        )

        self._validar_cliente_ativo(
            self.instance
        )

        self._validar_usuario_avaliacao()

        self._validar_avaliador_responsavel(
            self.instance,
            "concluir"
        )

        # O avaliador que perdeu a elegibilidade depois da definição não
        # conclui mais a avaliação.
        self._validar_elegibilidade_avaliador(
            self.instance.avaliador_responsavel
        )

        self._resolver_itens_avaliacao(
            self.instance,
            dados["itens"]
        )

        return dados

    def _validar_usuario_avaliacao(
        self
    ):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.avaliar_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para realizar avaliações de orçamento."
            )

    def _resolver_itens_avaliacao(
        self,
        orcamento,
        itens_dados,
        bloquear=False
    ):
        queryset = (
            orcamento.itens.all()
        )

        if bloquear:
            queryset = (
                queryset.select_for_update()
            )

        itens_orcamento = {
            item.id: item
            for item in queryset
        }

        ids_avaliacao = {
            item.id
            for item in itens_orcamento.values()
            if (
                item.tipo_preco
                == TipoPrecoItemOrcamentoEnum.AVALIACAO.value
            )
        }

        if not ids_avaliacao:
            raise serializers.ValidationError({
                "itens": (
                    "O orçamento não possui itens "
                    "sob avaliação técnica."
                )
            })

        ids_recebidos = set()
        itens_resolvidos = []

        for dados_item in itens_dados:
            id_item = dados_item[
                "id"
            ]

            if id_item in ids_recebidos:
                raise serializers.ValidationError({
                    "itens": (
                        f"O item {id_item} foi informado "
                        "mais de uma vez."
                    )
                })

            item = itens_orcamento.get(
                id_item
            )

            if item is None:
                raise serializers.ValidationError({
                    "itens": (
                        f"O item {id_item} não pertence "
                        "a este orçamento."
                    )
                })

            if (
                item.tipo_preco
                != TipoPrecoItemOrcamentoEnum.AVALIACAO.value
            ):
                raise serializers.ValidationError({
                    "itens": (
                        f"O item {id_item} não é um item "
                        "sob avaliação e não pode receber "
                        "parecer técnico."
                    )
                })

            ids_recebidos.add(
                id_item
            )

            itens_resolvidos.append({
                "item": item,
                "parecer_tecnico": (
                    dados_item[
                        "parecer_tecnico"
                    ]
                ),
            })

        ids_faltantes = (
            ids_avaliacao
            - ids_recebidos
        )

        if ids_faltantes:
            raise serializers.ValidationError({
                "itens": (
                    "Todos os itens sob avaliação devem "
                    "possuir parecer técnico antes da "
                    "conclusão."
                )
            })

        return itens_resolvidos

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        # Trava só a linha do orçamento: as relações lidas junto são
        # opcionais, e o PostgreSQL não trava o lado opcional de uma junção.
        orcamento = (
            Orcamento.objects
            .select_related(
                "cliente",
                "avaliador_responsavel__usuario"
            )
            .select_for_update(of=("self",))
            .get(pk=instance.pk)
        )

        self._validar_status_avaliacao_tecnica(
            orcamento
        )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_avaliacao()

        self._validar_avaliador_responsavel(
            orcamento,
            "concluir"
        )

        self._validar_elegibilidade_avaliador(
            orcamento.avaliador_responsavel
        )

        itens_resolvidos = (
            self._resolver_itens_avaliacao(
                orcamento,
                validated_data[
                    "itens"
                ],
                bloquear=True
            )
        )

        for dados in itens_resolvidos:
            item = dados[
                "item"
            ]

            item.parecer_tecnico = (
                dados[
                    "parecer_tecnico"
                ]
            )

            item.save(
                update_fields=[
                    "parecer_tecnico",
                ]
            )

        orcamento.avaliacao_realizada_por = (
            orcamento.avaliador_responsavel
        )

        orcamento.avaliacao_concluida_em = (
            timezone.now()
        )

        registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.PRECIFICACAO,
            AcaoHistoricoOrcamentoEnum.AVANCO,
            self.context["request"].user,
            campos_alterados=[
                "avaliacao_realizada_por",
                "avaliacao_concluida_em",
            ]
        )

        return orcamento


class ReatribuirAvaliadorSerializer(
    ValidacaoClienteAtivoOrcamentoMixin,
    ValidacaoAvaliadorMixin,
    serializers.Serializer
):
    avaliador_novo = serializers.PrimaryKeyRelatedField(
        queryset=(
            Colaborador.objects
            .select_related("usuario")
            .all()
        )
    )

    motivo = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    )

    nova_data_avaliacao = serializers.DateField(
        required=False
    )

    def validate(self, dados):
        self._validar_status(
            self.instance
        )

        self._validar_cliente_ativo(
            self.instance
        )

        self._validar_usuario_reatribuicao()

        avaliador_atual = (
            self.instance.avaliador_responsavel
        )

        if avaliador_atual is None:
            raise serializers.ValidationError(
                "O orçamento não possui avaliador "
                "responsável para ser reatribuído."
            )

        avaliador_novo = dados[
            "avaliador_novo"
        ]

        if (
            avaliador_novo.id
            == avaliador_atual.id
        ):
            raise serializers.ValidationError({
                "avaliador_novo": (
                    "O novo avaliador deve ser diferente "
                    "do avaliador responsável atual."
                )
            })

        self._validar_elegibilidade_avaliador(
            avaliador_novo,
            campo_erro="avaliador_novo"
        )

        self._resolver_data_reatribuicao(
            self.instance.data_avaliacao,
            dados
        )

        return dados

    def _validar_status(
        self,
        orcamento
    ):
        if (
            orcamento.status
            != StatusOrcamentoEnum.AVALIACAO_TECNICA.value
        ):
            raise serializers.ValidationError(
                "O avaliador somente pode ser reatribuído "
                "durante a etapa de avaliação técnica."
            )

        if (
            orcamento.avaliacao_concluida_em
            is not None
        ):
            raise serializers.ValidationError(
                "A avaliação técnica já foi concluída "
                "e não pode ser reatribuída."
            )

    def _validar_usuario_reatribuicao(
        self
    ):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.reatribuir_avaliador_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para reatribuir avaliações de orçamento."
            )

    def _validar_nova_data(
        self,
        nova_data
    ):
        if (
            nova_data
            < timezone.localdate()
        ):
            raise serializers.ValidationError({
                "nova_data_avaliacao": (
                    "A nova data da avaliação não pode "
                    "ser anterior à data atual."
                )
            })

    def _resolver_data_reatribuicao(
        self,
        data_atual,
        dados
    ):
        if "nova_data_avaliacao" in dados:
            nova_data = dados[
                "nova_data_avaliacao"
            ]

            self._validar_nova_data(
                nova_data
            )

            return nova_data

        if data_atual is None:
            raise serializers.ValidationError({
                "nova_data_avaliacao": (
                    "O orçamento não possui uma data "
                    "de avaliação definida. Informe uma "
                    "nova data para a reatribuição."
                )
            })

        if (
            data_atual
            < timezone.localdate()
        ):
            raise serializers.ValidationError({
                "nova_data_avaliacao": (
                    "A data atual da avaliação já passou. "
                    "Informe uma nova data para a "
                    "reatribuição."
                )
            })

        return data_atual

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        # Trava só a linha do orçamento: as relações lidas junto são
        # opcionais, e o PostgreSQL não trava o lado opcional de uma junção.
        orcamento = (
            Orcamento.objects
            .select_related(
                "cliente",
                "avaliador_responsavel"
            )
            .select_for_update(of=("self",))
            .get(pk=instance.pk)
        )

        self._validar_status(
            orcamento
        )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_reatribuicao()

        avaliador_anterior = (
            orcamento.avaliador_responsavel
        )

        if avaliador_anterior is None:
            raise serializers.ValidationError(
                "O orçamento não possui avaliador "
                "responsável para ser reatribuído."
            )

        avaliador_novo_recebido = (
            validated_data[
                "avaliador_novo"
            ]
        )

        avaliador_novo = (
            Colaborador.objects
            .select_related("usuario")
            .get(
                pk=avaliador_novo_recebido.pk
            )
        )

        if (
            avaliador_novo.id
            == avaliador_anterior.id
        ):
            raise serializers.ValidationError({
                "avaliador_novo": (
                    "O novo avaliador deve ser diferente "
                    "do avaliador responsável atual."
                )
            })

        self._validar_elegibilidade_avaliador(
            avaliador_novo,
            campo_erro="avaliador_novo"
        )

        data_anterior = (
            orcamento.data_avaliacao
        )

        data_nova = (
            self._resolver_data_reatribuicao(
                data_anterior,
                validated_data
            )
        )

        motivo = validated_data[
            "motivo"
        ]

        request = self.context[
            "request"
        ]

        ReatribuicaoAvaliadorOrcamento.objects.create(
            orcamento=orcamento,

            avaliador_anterior=(
                avaliador_anterior
            ),

            avaliador_novo=(
                avaliador_novo
            ),

            alterado_por=(
                request.user
            ),

            motivo=motivo,

            data_anterior=(
                data_anterior
            ),

            data_nova=(
                data_nova
            ),
        )

        orcamento.avaliador_responsavel = (
            avaliador_novo
        )

        orcamento.data_avaliacao = (
            data_nova
        )

        registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.AVALIACAO_TECNICA,
            AcaoHistoricoOrcamentoEnum.REATRIBUICAO_AVALIADOR,
            request.user,
            campos_alterados=[
                "avaliador_responsavel",
                "data_avaliacao",
            ],
            motivo=motivo,
            dados={
                "avaliador_anterior": (
                    avaliador_anterior.id
                ),
                "avaliador_novo": (
                    avaliador_novo.id
                ),
                "data_anterior": data_anterior,
                "data_nova": data_nova,
            }
        )

        return orcamento


class ItemAvaliacaoPrecificacaoSerializer(
    ValidacaoSubtotalMixin,
    serializers.Serializer
):
    id = serializers.IntegerField(
        min_value=1
    )

    descricao_comercial = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    )

    unidade_medida = serializers.ChoiceField(
        choices=[
            (
                item.value,
                item.value
            )
            for item in UnidadeMedidaEnum
        ]
    )

    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        min_value=Decimal("0.01")
    )

    preco_unitario = serializers.DecimalField(
        max_digits=9,
        decimal_places=2,
        min_value=Decimal("0")
    )

    descricao_valor_zero = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    def validate(self, dados):
        unidade_medida = dados[
            "unidade_medida"
        ]

        quantidade = dados[
            "quantidade"
        ]

        preco_unitario = dados[
            "preco_unitario"
        ]

        descricao_valor_zero = dados.get(
            "descricao_valor_zero",
            ""
        )

        if (
            unidade_medida
            == UnidadeMedidaEnum.UNIDADE.value
            and quantidade
            != quantidade.to_integral_value()
        ):
            raise serializers.ValidationError({
                "quantidade": (
                    "Itens medidos por Unidade devem "
                    "possuir quantidade inteira."
                )
            })

        if (
            unidade_medida
            == UnidadeMedidaEnum.SERVICO_COMPLETO.value
            and quantidade != Decimal("1")
        ):
            raise serializers.ValidationError({
                "quantidade": (
                    "Itens definidos como Serviço completo "
                    "devem possuir quantidade igual a 1."
                )
            })

        if (
            preco_unitario == Decimal("0")
            and not descricao_valor_zero
        ):
            raise serializers.ValidationError({
                "descricao_valor_zero": (
                    "Informe o motivo para o item "
                    "possuir preço unitário igual a zero."
                )
            })

        if (
            preco_unitario > Decimal("0")
            and descricao_valor_zero
        ):
            raise serializers.ValidationError({
                "descricao_valor_zero": (
                    "A descrição de valor zero somente "
                    "deve ser informada quando o preço "
                    "unitário for igual a zero."
                )
            })

        self._validar_subtotal(
            quantidade,
            preco_unitario,
        )

        return dados


class ItemFixoPrecificacaoSerializer(
    ValidacaoFixoMixin,
    serializers.Serializer
):
    id = serializers.IntegerField(
        min_value=1,
        required=False
    )

    servico = serializers.PrimaryKeyRelatedField(
        queryset=Servico.objects.filter(
            ativo=True
        ),
        required=False
    )

    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        min_value=Decimal("0.01")
    )

    def validate(self, dados):
        id_item = dados.get(
            "id"
        )

        servico = dados.get(
            "servico"
        )

        quantidade = dados[
            "quantidade"
        ]

        if (
            id_item is None
            and servico is None
        ):
            raise serializers.ValidationError(
                "Informe o id de um item existente "
                "ou um serviço para adicionar um novo item."
            )

        if (
            id_item is not None
            and servico is not None
        ):
            raise serializers.ValidationError(
                "Informe apenas o id do item existente "
                "ou o serviço do novo item, não ambos."
            )

        if servico is not None:
            self._validar_novo_servico_fixo(
                servico,
                quantidade
            )

        return dados


class ConcluirPrecificacaoSerializer(
    ValidacaoClienteAtivoOrcamentoMixin,
    ValidacaoFixoMixin,
    ValidacaoUnicidadeServicoOrcamentoMixin,
    CriacaoItemOrcamentoMixin,
    ConclusaoComercialOrcamentoMixin,
    EnderecoOrcamentoMixin,
    ObservacoesPropostaMixin,
    serializers.Serializer
):
    itens_avaliacao = ItemAvaliacaoPrecificacaoSerializer(
        many=True
    )

    itens_fixos = ItemFixoPrecificacaoSerializer(
        many=True
    )

    observacoes = serializers.CharField(
        max_length=1000,
        allow_blank=True,
        required=False
    )

    def validate(self, dados):
        orcamento = self.instance

        self._validar_status(
            orcamento
        )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_precificacao()

        itens_orcamento = (
            self._obter_itens_orcamento(
                orcamento
            )
        )

        itens_avaliacao = (
            self._resolver_itens_avaliacao(
                itens_orcamento,
                dados["itens_avaliacao"]
            )
        )

        itens_fixos = (
            self._resolver_itens_fixos(
                itens_orcamento,
                dados["itens_fixos"]
            )
        )

        itens_finais = (
            itens_avaliacao
            + itens_fixos
        )

        servicos_ids = [
            (
                dados_item["item"].servico_id
                if "item" in dados_item
                else dados_item["servico"].id
            )
            for dados_item in itens_finais
        ]

        self._validar_servicos_unicos(
            servicos_ids,
            campo_erro=None
        )

        return dados

    def _validar_status(
        self,
        orcamento
    ):
        if (
            orcamento.status
            != StatusOrcamentoEnum.PRECIFICACAO.value
        ):
            raise serializers.ValidationError(
                "O orçamento não está na etapa "
                "de precificação."
            )

    def _validar_usuario_precificacao(
        self
    ):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.precificar_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para precificar orçamentos."
            )

    def _obter_itens_orcamento(
        self,
        orcamento,
        bloquear=False
    ):
        queryset = (
            orcamento.itens.all()
        )

        if bloquear:
            queryset = (
                queryset.select_for_update()
            )

        return {
            item.id: item
            for item in queryset
        }

    def _resolver_itens_avaliacao(
        self,
        itens_orcamento,
        itens_dados
    ):
        ids_avaliacao = {
            item.id
            for item in itens_orcamento.values()
            if (
                item.tipo_preco
                == TipoPrecoItemOrcamentoEnum.AVALIACAO.value
            )
        }

        if not ids_avaliacao:
            raise serializers.ValidationError({
                "itens_avaliacao": (
                    "O orçamento não possui itens "
                    "sob avaliação para precificação."
                )
            })

        ids_recebidos = set()
        itens_resolvidos = []

        for dados_item in itens_dados:
            id_item = dados_item[
                "id"
            ]

            if id_item in ids_recebidos:
                raise serializers.ValidationError({
                    "itens_avaliacao": (
                        f"O item {id_item} foi informado "
                        "mais de uma vez."
                    )
                })

            item = itens_orcamento.get(
                id_item
            )

            if item is None:
                raise serializers.ValidationError({
                    "itens_avaliacao": (
                        f"O item {id_item} não pertence "
                        "a este orçamento."
                    )
                })

            if (
                item.tipo_preco
                != TipoPrecoItemOrcamentoEnum.AVALIACAO.value
            ):
                raise serializers.ValidationError({
                    "itens_avaliacao": (
                        f"O item {id_item} não é um item "
                        "sob avaliação."
                    )
                })

            if not (
                item.parecer_tecnico
                and item.parecer_tecnico.strip()
            ):
                raise serializers.ValidationError({
                    "itens_avaliacao": (
                        f"O item {id_item} não possui "
                        "parecer técnico concluído."
                    )
                })

            ids_recebidos.add(
                id_item
            )

            itens_resolvidos.append({
                "item": item,

                "descricao_comercial": (
                    dados_item[
                        "descricao_comercial"
                    ]
                ),

                "unidade_medida": (
                    dados_item[
                        "unidade_medida"
                    ]
                ),

                "quantidade": (
                    dados_item[
                        "quantidade"
                    ]
                ),

                "preco_unitario": (
                    dados_item[
                        "preco_unitario"
                    ]
                ),

                "descricao_valor_zero": (
                    dados_item.get(
                        "descricao_valor_zero",
                        ""
                    )
                ),
            })

        ids_faltantes = (
            ids_avaliacao
            - ids_recebidos
        )

        if ids_faltantes:
            ids_ordenados = sorted(
                ids_faltantes
            )

            raise serializers.ValidationError({
                "itens_avaliacao": (
                    "Faltam dados de precificação "
                    "para os itens "
                    f"{', '.join(map(str, ids_ordenados))}."
                )
            })

        return itens_resolvidos

    def _resolver_itens_fixos(
        self,
        itens_orcamento,
        itens_dados,
        bloquear_servicos=False
    ):
        ids_recebidos = set()
        servicos_ids = []
        itens_resolvidos = []

        for dados_item in itens_dados:
            id_item = dados_item.get(
                "id"
            )

            quantidade = dados_item[
                "quantidade"
            ]

            if id_item is not None:
                if id_item in ids_recebidos:
                    raise serializers.ValidationError({
                        "itens_fixos": (
                            f"O item {id_item} foi informado "
                            "mais de uma vez."
                        )
                    })

                item = itens_orcamento.get(
                    id_item
                )

                if item is None:
                    raise serializers.ValidationError({
                        "itens_fixos": (
                            f"O item {id_item} não pertence "
                            "a este orçamento."
                        )
                    })

                self._validar_item_fixo_existente(
                    item,
                    quantidade,
                    campo_erro="itens_fixos"
                )

                servico_id = (
                    item.servico_id
                )

                ids_recebidos.add(
                    id_item
                )

                item_resolvido = {
                    "item": item,
                    "quantidade": quantidade,
                }

            else:
                servico = dados_item[
                    "servico"
                ]

                if bloquear_servicos:
                    servico = (
                        Servico.objects
                        .select_for_update()
                        .get(pk=servico.pk)
                    )

                self._validar_novo_servico_fixo(
                    servico,
                    quantidade,
                    campo_servico="itens_fixos",
                    campo_quantidade="itens_fixos"
                )

                servico_id = (
                    servico.id
                )

                item_resolvido = {
                    "servico": servico,
                    "quantidade": quantidade,
                }

            servicos_ids.append(
                servico_id
            )

            itens_resolvidos.append(
                item_resolvido
            )

        self._validar_servicos_unicos(
            servicos_ids,
            campo_erro="itens_fixos"
        )

        return itens_resolvidos

    def _aplicar_precificacao_avaliacao(
        self,
        itens_resolvidos
    ):
        for dados in itens_resolvidos:
            item = dados[
                "item"
            ]

            preco_unitario = dados[
                "preco_unitario"
            ]

            item.descricao_comercial = (
                dados[
                    "descricao_comercial"
                ]
            )

            item.unidade_medida = (
                dados[
                    "unidade_medida"
                ]
            )

            item.quantidade = (
                dados[
                    "quantidade"
                ]
            )

            item.preco_unitario = (
                preco_unitario
            )

            if (
                preco_unitario
                == Decimal("0")
            ):
                item.descricao_valor_zero = (
                    dados[
                        "descricao_valor_zero"
                    ]
                )

            else:
                item.descricao_valor_zero = ""

            item.save(
                update_fields=[
                    "descricao_comercial",
                    "unidade_medida",
                    "quantidade",
                    "preco_unitario",
                    "descricao_valor_zero",
                ]
            )

    def _sincronizar_itens_fixos(
        self,
        orcamento,
        itens_resolvidos
    ):
        ids_manter = [
            dados["item"].id
            for dados in itens_resolvidos
            if "item" in dados
        ]

        orcamento.itens.filter(
            tipo_preco=(
                TipoPrecoItemOrcamentoEnum
                .FIXO
                .value
            )
        ).exclude(
            id__in=ids_manter
        ).delete()

        for dados in itens_resolvidos:
            if "item" in dados:
                item = dados[
                    "item"
                ]

                quantidade = dados[
                    "quantidade"
                ]

                if (
                    item.quantidade
                    != quantidade
                ):
                    item.quantidade = (
                        quantidade
                    )

                    item.save(
                        update_fields=[
                            "quantidade",
                        ]
                    )

                continue

            self._criar_item_a_partir_servico(
                orcamento,
                dados["servico"],
                dados["quantidade"]
            )

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        # Trava só a linha do orçamento: as relações lidas junto são
        # opcionais, e o PostgreSQL não trava o lado opcional de uma junção.
        orcamento = (
            Orcamento.objects
            .select_related(
                "cliente"
            )
            .select_for_update(of=("self",))
            .get(pk=instance.pk)
        )

        self._validar_status(
            orcamento
        )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_precificacao()

        itens_orcamento = (
            self._obter_itens_orcamento(
                orcamento,
                bloquear=True
            )
        )

        itens_avaliacao = (
            self._resolver_itens_avaliacao(
                itens_orcamento,
                validated_data[
                    "itens_avaliacao"
                ]
            )
        )

        itens_fixos = (
            self._resolver_itens_fixos(
                itens_orcamento,
                validated_data[
                    "itens_fixos"
                ],
                bloquear_servicos=True
            )
        )

        itens_finais = (
            itens_avaliacao
            + itens_fixos
        )

        servicos_ids = [
            (
                dados_item["item"].servico_id
                if "item" in dados_item
                else dados_item["servico"].id
            )
            for dados_item in itens_finais
        ]

        self._validar_servicos_unicos(
            servicos_ids,
            campo_erro=None
        )

        self._aplicar_precificacao_avaliacao(
            itens_avaliacao
        )

        self._sincronizar_itens_fixos(
            orcamento,
            itens_fixos
        )

        campos_observacoes = (
            self._aplicar_observacoes(
                orcamento,
                validated_data
            )
        )

        self._concluir_orcamento_para_envio(
            orcamento,
            AcaoHistoricoOrcamentoEnum.AVANCO,
            campos_alterados=campos_observacoes
        )

        return orcamento


class RegistrarEnvioSerializer(
    ValidacaoClienteAtivoOrcamentoMixin,
    serializers.Serializer
):
    forma_envio = serializers.ChoiceField(
        choices=[
            (
                forma.value,
                forma.value
            )
            for forma
            in FormaEnvioOrcamentoEnum
        ]
    )

    def validate(self, dados):
        orcamento = self.instance

        self._validar_status(
            orcamento
        )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_envio()

        self._validar_orcamento_pronto_envio(
            orcamento
        )

        forma_envio = dados[
            "forma_envio"
        ]

        if (
            forma_envio
            == FormaEnvioOrcamentoEnum.EMAIL.value
        ):
            self._validar_envio_email(
                orcamento
            )

        return dados

    def _validar_status(
        self,
        orcamento
    ):
        if (
            orcamento.status
            != StatusOrcamentoEnum.A_ENVIAR.value
        ):
            raise serializers.ValidationError(
                "Somente orçamentos com status "
                "A enviar podem ter o envio registrado."
            )

    def _validar_usuario_envio(
        self
    ):
        request = self.context[
            "request"
        ]

        if not request.user.has_perm(
            "orcamentos.enviar_orcamento"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para enviar orçamentos."
            )

    def _validar_orcamento_pronto_envio(
        self,
        orcamento
    ):
        campos_snapshot_cliente = [
            orcamento.cliente_nome,
            orcamento.cliente_documento,
            orcamento.cliente_telefone,
        ]

        if any(
            not campo
            for campo in campos_snapshot_cliente
        ):
            raise serializers.ValidationError(
                "O orçamento não possui o snapshot "
                "completo do cliente para envio."
            )

        if orcamento.valor_total is None:
            raise serializers.ValidationError(
                "O orçamento não possui valor total definido."
            )

        if orcamento.concluido_em is None:
            raise serializers.ValidationError(
                "O orçamento ainda não foi concluído."
            )

        if orcamento.data_validade is None:
            raise serializers.ValidationError(
                "O orçamento não possui data de validade."
            )

        if (
            timezone.localdate()
            > orcamento.data_validade
        ):
            raise serializers.ValidationError(
                "O orçamento não pode ser enviado porque "
                "sua data de validade já passou."
            )

    def _validar_envio_email(
        self,
        orcamento
    ):
        if not orcamento.cliente_email:
            raise serializers.ValidationError(
                "O orçamento não possui e-mail do cliente "
                "registrado no snapshot para envio."
            )

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        # Trava só a linha do orçamento: as relações lidas junto são
        # opcionais, e o PostgreSQL não trava o lado opcional de uma junção.
        orcamento = (
            Orcamento.objects
            .select_related(
                "cliente"
            )
            .select_for_update(of=("self",))
            .get(pk=instance.pk)
        )

        self._validar_status(
            orcamento
        )

        self._validar_cliente_ativo(
            orcamento
        )

        self._validar_usuario_envio()

        self._validar_orcamento_pronto_envio(
            orcamento
        )

        forma_envio = (
            validated_data[
                "forma_envio"
            ]
        )

        if (
            forma_envio
            == FormaEnvioOrcamentoEnum.EMAIL.value
        ):
            self._validar_envio_email(
                orcamento
            )

            email_envio = (
                orcamento.cliente_email
            )

        else:
            email_envio = ""

        request = self.context[
            "request"
        ]

        orcamento.forma_envio = (
            forma_envio
        )

        orcamento.email_envio = (
            email_envio
        )

        orcamento.enviado_em = (
            timezone.now()
        )

        orcamento.enviado_por = (
            request.user
        )

        registrar_transicao(
            orcamento,
            StatusOrcamentoEnum.AGUARDANDO_APROVACAO,
            AcaoHistoricoOrcamentoEnum.ENVIO,
            request.user,
            campos_alterados=[
                "forma_envio",
                "email_envio",
                "enviado_em",
                "enviado_por",
            ],
            dados={
                "forma_envio": forma_envio,
                "email_envio": email_envio,
            }
        )

        return orcamento


class AprovarOrcamentoSerializer(
    DecisaoOrcamentoMixin,
    serializers.Serializer
):
    def validate(self, dados):
        self._validar_decisao_orcamento(
            self.instance
        )

        return dados

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        orcamento = (
            self._obter_orcamento_bloqueado_para_decisao(
                instance
            )
        )

        registrar_aprovacao(
            orcamento,
            self.context["request"].user,
            AcaoHistoricoOrcamentoEnum.DECISAO
        )

        return orcamento


class ReprovarOrcamentoSerializer(
    DecisaoOrcamentoMixin,
    serializers.Serializer
):
    motivo_reprovacao = serializers.ChoiceField(
        choices=[
            (
                item.value,
                item.value
            )
            for item in MotivoReprovacaoEnum
        ]
    )

    descricao_motivo_reprovacao = serializers.CharField(
        max_length=500,
        required=False,
        allow_blank=True,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_decisao_orcamento(
            self.instance
        )

        motivo_reprovacao = dados[
            "motivo_reprovacao"
        ]

        descricao_motivo_reprovacao = dados.get(
            "descricao_motivo_reprovacao",
            ""
        )

        self._validar_motivo_reprovacao(
            motivo_reprovacao,
            descricao_motivo_reprovacao
        )

        return dados

    def _validar_motivo_reprovacao(
        self,
        motivo_reprovacao,
        descricao_motivo_reprovacao
    ):
        if (
            motivo_reprovacao
            == MotivoReprovacaoEnum.OUTRO.value
            and not descricao_motivo_reprovacao
        ):
            raise serializers.ValidationError({
                "descricao_motivo_reprovacao": (
                    "Descreva o motivo da reprovação "
                    "quando a opção Outro for selecionada."
                )
            })

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        orcamento = (
            self._obter_orcamento_bloqueado_para_decisao(
                instance
            )
        )

        motivo_reprovacao = validated_data[
            "motivo_reprovacao"
        ]

        descricao_motivo_reprovacao = (
            validated_data.get(
                "descricao_motivo_reprovacao",
                ""
            )
        )

        self._validar_motivo_reprovacao(
            motivo_reprovacao,
            descricao_motivo_reprovacao
        )

        orcamento.motivo_reprovacao = (
            motivo_reprovacao
        )

        orcamento.descricao_motivo_reprovacao = (
            descricao_motivo_reprovacao
        )

        self._aplicar_registro_decisao(
            orcamento,
            StatusOrcamentoEnum.REPROVADO,
            campos_alterados=[
                "motivo_reprovacao",
                "descricao_motivo_reprovacao",
            ],
            dados={
                "motivo_reprovacao": (
                    motivo_reprovacao
                ),
                "descricao_motivo_reprovacao": (
                    descricao_motivo_reprovacao
                ),
            }
        )

        return orcamento


class ItemFixoPreviaReativacaoLeituraSerializer(
    serializers.Serializer
):
    id = serializers.IntegerField(read_only=True)

    servico = serializers.IntegerField(read_only=True)

    nome_servico = serializers.CharField(read_only=True)

    unidade_medida = serializers.CharField(read_only=True)

    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        read_only=True
    )

    preco_unitario_atual = serializers.DecimalField(
        max_digits=9,
        decimal_places=2,
        read_only=True
    )

    preco_unitario_catalogo = serializers.DecimalField(
        max_digits=9,
        decimal_places=2,
        read_only=True
    )

    preco_unitario_novo = serializers.DecimalField(
        max_digits=9,
        decimal_places=2,
        read_only=True
    )

    subtotal_atual = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True
    )

    subtotal_novo = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True
    )

    preco_alterado = serializers.BooleanField(read_only=True)

    aviso = serializers.CharField(read_only=True)


class ItemAvaliacaoPreviaReativacaoLeituraSerializer(
    serializers.Serializer
):
    id = serializers.IntegerField(read_only=True)

    servico = serializers.IntegerField(read_only=True)

    nome_servico = serializers.CharField(read_only=True)

    descricao_comercial = serializers.CharField(read_only=True)

    unidade_medida = serializers.CharField(read_only=True)

    quantidade = serializers.DecimalField(
        max_digits=7,
        decimal_places=2,
        read_only=True
    )

    preco_unitario = serializers.DecimalField(
        max_digits=9,
        decimal_places=2,
        read_only=True
    )

    subtotal = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True
    )


class PreviaReativacaoLeituraSerializer(
    serializers.Serializer
):
    id = serializers.IntegerField(read_only=True)

    status_atual = serializers.CharField(read_only=True)

    status_resultante = serializers.CharField(read_only=True)

    precos_alterados = serializers.BooleanField(read_only=True)

    exige_precificacao = serializers.BooleanField(read_only=True)

    valor_total_atual = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True
    )

    valor_total_novo = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True
    )

    data_validade_atual = serializers.DateField(read_only=True)

    data_validade_nova = serializers.DateField(read_only=True)

    itens_fixos = ItemFixoPreviaReativacaoLeituraSerializer(
        many=True,
        read_only=True
    )

    itens_avaliacao = ItemAvaliacaoPreviaReativacaoLeituraSerializer(
        many=True,
        read_only=True
    )


class PreviaReativacaoSerializer(
    AprovacaoOrcamentoReprovadoMixin,
    serializers.Serializer
):
    """
    Confere se o orçamento pode ser reativado ou, se estiver reprovado,
    aprovado, e calcula a prévia, sem gravar. A permissão própria e o
    motivo só são exigidos na confirmação. A prévia também informa se a
    confirmação vai exigir a permissão de precificar, sem conferi-la.
    """

    def validate(self, dados):
        orcamento = self.instance

        if (orcamento.status == StatusOrcamentoEnum.REPROVADO.value):
            self._validar_reprovado_aprovavel(
                orcamento
            )

            calculo = calcular_aprovacao_de_reprovado(
                orcamento
            )

            status_resultante = status_apos_aprovacao_de_reprovado(
                calculo
            )

        else:
            self._validar_orcamento_reativavel(
                orcamento
            )

            calculo = calcular_reativacao(
                orcamento
            )

            status_resultante = status_apos_reativacao(
                orcamento,
                calculo
            )

        self._validar_limite_reativacao(
            calculo
        )

        self.previa = {
            **calculo,
            "id": orcamento.id,
            "status_atual": orcamento.status,
            "status_resultante": status_resultante.value,
            "exige_precificacao": renovacao_mantem_preco_sem_respaldo(
                calculo
            ),
        }

        return dados


class ReativarOrcamentoSerializer(
    ReativacaoOrcamentoMixin,
    serializers.Serializer
):
    motivo = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_orcamento_reativavel(
            self.instance
        )

        self._validar_usuario_reativacao()

        calculo = calcular_reativacao(
            self.instance
        )

        self._validar_usuario_preco_sem_respaldo(
            calculo
        )

        self._validar_limite_reativacao(
            calculo
        )

        return dados

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        orcamento = (
            Orcamento.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        self._validar_orcamento_reativavel(
            orcamento
        )

        self._validar_usuario_reativacao()

        calculo = calcular_reativacao(
            orcamento,
            bloquear=True
        )

        self._validar_usuario_preco_sem_respaldo(
            calculo
        )

        self._validar_limite_reativacao(
            calculo
        )

        aplicar_reativacao(
            orcamento,
            calculo,
            self.context["request"].user,
            validated_data["motivo"]
        )

        return orcamento


class AprovarOrcamentoReprovadoSerializer(
    AprovacaoOrcamentoReprovadoMixin,
    ValidacaoUsuarioDecisaoMixin,
    serializers.Serializer
):
    motivo = serializers.CharField(
        max_length=500,
        allow_blank=False,
        trim_whitespace=True
    )

    def validate(self, dados):
        self._validar_reprovado_aprovavel(
            self.instance
        )

        self._validar_usuario_decisao()

        calculo = calcular_aprovacao_de_reprovado(
            self.instance
        )

        self._validar_usuario_preco_sem_respaldo(
            calculo
        )

        self._validar_limite_reativacao(
            calculo
        )

        return dados

    @transaction.atomic
    def update(
        self,
        instance,
        validated_data
    ):
        orcamento = (
            Orcamento.objects
            .select_for_update()
            .get(pk=instance.pk)
        )

        self._validar_reprovado_aprovavel(
            orcamento
        )

        self._validar_usuario_decisao()

        calculo = calcular_aprovacao_de_reprovado(
            orcamento,
            bloquear=True
        )

        self._validar_usuario_preco_sem_respaldo(
            calculo
        )

        self._validar_limite_reativacao(
            calculo
        )

        aplicar_aprovacao_de_reprovado(
            orcamento,
            calculo,
            self.context["request"].user,
            validated_data["motivo"]
        )

        return orcamento

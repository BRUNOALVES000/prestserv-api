from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.fields import DateTimeField
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from colaboradores.models import Colaborador
from colaboradores.serializers import ColaboradorElegivelLeituraSerializer
from config.permissoes import PermissaoPadraoGlobal

from .enums import FormaEnvioOrcamentoEnum, StatusOrcamentoEnum
from .models import (
    HistoricoOrcamento,
    Orcamento,
    ReatribuicaoAvaliadorOrcamento,
)
from .pdfs import gerar_pdf_orcamento
from .emails import enviar_orcamento_email
from .serializers import (
    AcessarAvaliacaoTecnicaSerializer,
    ConcluirAvaliacaoTecnicaSerializer,
    ConcluirDefinicaoTecnicaSerializer,
    ConcluirPrecificacaoSerializer,
    OrcamentoAvaliacaoTecnicaSerializer,
    OrcamentoCriarSerializer,
    OrcamentoDetalheSerializer,
    OrcamentoListaSerializer,
    OrcamentoRascunhoAtualizarSerializer,
    ReatribuicaoAvaliadorLeituraSerializer,
    ReatribuirAvaliadorSerializer,
    RegistrarEnvioSerializer,
    AprovarOrcamentoSerializer,
    ReprovarOrcamentoSerializer,
    PreviaReativacaoLeituraSerializer,
    PreviaReativacaoSerializer,
    ReativarOrcamentoSerializer,
    HistoricoOrcamentoLeituraSerializer,
    AprovarOrcamentoReprovadoSerializer,
    obter_mensagem_inelegibilidade_avaliador,
)
from .visibilidade import VisibilidadeOrcamentoMixin


def formatar_data_hora(
    valor
):
    # As respostas montadas à mão usam o mesmo campo dos serializers, para
    # a data e a hora saírem no fuso da API, como no detalhe do orçamento.
    return DateTimeField().to_representation(
        valor
    )


class OrcamentoListarCriarView(
    VisibilidadeOrcamentoMixin,
    generics.ListCreateAPIView
):
    permission_classes = (IsAuthenticated, PermissaoPadraoGlobal,)
    queryset = Orcamento.objects.select_related("cliente").prefetch_related("itens").all()

    def get_serializer_class(self):
        if self.request.method == "GET":
            return OrcamentoListaSerializer
        return OrcamentoCriarSerializer


class OrcamentoDetalharAtualizarRascunhoView(
    VisibilidadeOrcamentoMixin,
    generics.RetrieveUpdateAPIView
):
    http_method_names = [
        "get",
        "patch",
    ]

    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente",
            "endereco_cliente",
            "avaliador_responsavel",
            "avaliacao_realizada_por",
            "enviado_por__colaborador",
            "decisao_registrada_por__colaborador",
            "ordem_servico",
        )
        .prefetch_related(
            "itens"
        )
        .all()
    )

    def get_serializer_class(self):
        if self.request.method == "GET":
            return OrcamentoDetalheSerializer

        return OrcamentoRascunhoAtualizarSerializer


class OrcamentoAvaliadoresElegiveisView(
    APIView
):
    # O queryset de Orcamento faz o PermissaoPadraoGlobal exigir
    # view_orcamento; a lista em si é de colaboradores.
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .all()
    )

    def get(
        self,
        request
    ):
        # A lista serve à escolha do avaliador, na definição técnica e na
        # reatribuição: quem não faz nenhuma das duas não a recebe.
        if not (
            request.user.has_perm(
                "orcamentos.definir_tecnica_orcamento"
            )
            or request.user.has_perm(
                "orcamentos.reatribuir_avaliador_orcamento"
            )
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para escolher o avaliador do orçamento."
            )

        colaboradores = (
            Colaborador.objects
            .select_related("usuario")
            .order_by("nome", "id")
        )

        # A mesma regra da definição técnica e da reatribuição decide quem
        # entra, então a lista traz exatamente os avaliadores que elas
        # aceitam.
        avaliadores = [
            colaborador
            for colaborador in colaboradores
            if obter_mensagem_inelegibilidade_avaliador(colaborador) is None
        ]

        serializer = ColaboradorElegivelLeituraSerializer(
            avaliadores,
            many=True
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class OrcamentoConcluirDefinicaoTecnicaView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (IsAuthenticated,)
    queryset = Orcamento.objects.select_related("cliente").prefetch_related("itens").all()

    def post(self, request, pk):
        orcamento = get_object_or_404(self.get_queryset(), pk=pk)

        serializer = (
            ConcluirDefinicaoTecnicaSerializer(
                orcamento,
                data=request.data,
                context={
                    "request": request
                }
            )
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "detail": (
                    "Definição técnica concluída "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoAvaliacaoTecnicaView(
    VisibilidadeOrcamentoMixin,
    generics.RetrieveAPIView
):
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "avaliador_responsavel"
        )
        .prefetch_related(
            "itens"
        )
        .all()
    )

    serializer_class = (
        OrcamentoAvaliacaoTecnicaSerializer
    )

    def retrieve(
        self,
        request,
        *args,
        **kwargs
    ):
        orcamento = self.get_object()

        # A tela é só do avaliador responsável, com o orçamento em avaliação
        # técnica. As checagens ficam num serializer para o erro de status
        # sair em non_field_errors, como nas ações.
        serializer = AcessarAvaliacaoTecnicaSerializer(
            orcamento,
            data={},
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        return Response(
            self.get_serializer(
                orcamento
            ).data,
            status=status.HTTP_200_OK
        )


class OrcamentoConcluirAvaliacaoTecnicaView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente",
            "avaliador_responsavel__usuario"
        )
        .prefetch_related(
            "itens"
        )
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = (
            ConcluirAvaliacaoTecnicaSerializer(
                orcamento,
                data=request.data,
                context={
                    "request": request
                }
            )
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "detail": (
                    "Avaliação técnica concluída "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoReatribuicoesAvaliadorView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    # O queryset de Orcamento faz o PermissaoPadraoGlobal exigir
    # view_orcamento.
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .all()
    )

    def get(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        reatribuicoes = (
            ReatribuicaoAvaliadorOrcamento.objects
            .select_related(
                "avaliador_anterior",
                "avaliador_novo",
                "alterado_por"
            )
            .filter(
                orcamento=orcamento
            )
        )

        serializer = (
            ReatribuicaoAvaliadorLeituraSerializer(
                reatribuicoes,
                many=True
            )
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class OrcamentoReatribuirAvaliadorView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente",
            "avaliador_responsavel"
        )
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = (
            ReatribuirAvaliadorSerializer(
                orcamento,
                data=request.data,
                context={
                    "request": request
                }
            )
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "detail": (
                    "Avaliador reatribuído "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoConcluirPrecificacaoView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente"
        )
        .prefetch_related(
            "itens"
        )
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = (
            ConcluirPrecificacaoSerializer(
                orcamento,
                data=request.data,
                context={
                    "request": request
                }
            )
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "detail": (
                    "Precificação concluída "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoPdfView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .prefetch_related(
            "itens"
        )
        .all()
    )

    def get(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        try:
            pdf = gerar_pdf_orcamento(
                orcamento
            )

        except ValueError as erro:
            return Response(
                {
                    "detail": str(erro)
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        download = (
            request.query_params
            .get(
                "download",
                ""
            )
            .lower()
            in {
                "1",
                "true",
                "sim",
            }
        )

        tipo_disposicao = (
            "attachment"
            if download
            else "inline"
        )

        nome_arquivo = (
            f"orcamento_{orcamento.id}.pdf"
        )

        response = HttpResponse(
            pdf,
            content_type="application/pdf"
        )

        response[
            "Content-Disposition"
        ] = (
            f'{tipo_disposicao}; '
            f'filename="{nome_arquivo}"'
        )

        return response


class OrcamentoRegistrarEnvioView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente"
        )
        .prefetch_related(
            "itens"
        )
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = (
            RegistrarEnvioSerializer(
                orcamento,
                data=request.data,
                context={
                    "request": request
                }
            )
        )

        serializer.is_valid(
            raise_exception=True
        )

        forma_envio = (
            serializer.validated_data[
                "forma_envio"
            ]
        )

        if (
            forma_envio
            == FormaEnvioOrcamentoEnum.EMAIL.value
        ):
            enviar_orcamento_email(
                orcamento,
                orcamento.cliente_email
            )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "forma_envio": (
                    orcamento.forma_envio
                ),
                "email_envio": (
                    orcamento.email_envio
                ),
                "enviado_em": formatar_data_hora(
                    orcamento.enviado_em
                ),
                "detail": (
                    "Envio do orçamento "
                    "registrado com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoAprovarView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = AprovarOrcamentoSerializer(
            orcamento,
            data={},
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "decisao_em": formatar_data_hora(orcamento.decisao_em),
                "decisao_registrada_por": (
                    orcamento.decisao_registrada_por_id
                ),
                "detail": (
                    "Orçamento aprovado com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoReprovarView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = (
            ReprovarOrcamentoSerializer(
                orcamento,
                data=request.data,
                context={
                    "request": request
                }
            )
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "motivo_reprovacao": (
                    orcamento.motivo_reprovacao
                ),
                "descricao_motivo_reprovacao": (
                    orcamento
                    .descricao_motivo_reprovacao
                ),
                "decisao_em": formatar_data_hora(
                    orcamento.decisao_em
                ),
                "decisao_registrada_por": (
                    orcamento
                    .decisao_registrada_por_id
                ),
                "detail": (
                    "Orçamento reprovado "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoPreviaReativacaoView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente"
        )
        .all()
    )

    def get(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = PreviaReativacaoSerializer(
            orcamento,
            data={},
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        return Response(
            PreviaReativacaoLeituraSerializer(
                serializer.previa
            ).data,
            status=status.HTTP_200_OK
        )


class OrcamentoReativarView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente"
        )
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = ReativarOrcamentoSerializer(
            orcamento,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "detail": (
                    "Orçamento reativado "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrcamentoAprovarReprovadoView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        Orcamento.objects
        .select_related(
            "cliente"
        )
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = AprovarOrcamentoReprovadoSerializer(
            orcamento,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        orcamento = serializer.save()

        # Se algum preço mudou, a proposta precisa ser reenviada antes
        # da decisão.
        if (
            orcamento.status
            == StatusOrcamentoEnum.A_ENVIAR.value
        ):
            detail = (
                "Os preços do orçamento foram atualizados. "
                "Reenvie a proposta ao cliente antes de "
                "registrar a aprovação."
            )

        else:
            detail = "Orçamento aprovado com sucesso."

        return Response(
            {
                "id": orcamento.id,
                "status": orcamento.status,
                "detail": detail,
            },
            status=status.HTTP_200_OK
        )


class OrcamentoHistoricoView(
    VisibilidadeOrcamentoMixin,
    APIView
):
    # O queryset de Orcamento faz o PermissaoPadraoGlobal exigir
    # view_orcamento.
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        Orcamento.objects
        .all()
    )

    def get(
        self,
        request,
        pk
    ):
        orcamento = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        registros = (
            HistoricoOrcamento.objects
            .select_related(
                "usuario__colaborador"
            )
            .filter(
                orcamento=orcamento
            )
        )

        serializer = HistoricoOrcamentoLeituraSerializer(
            registros,
            many=True
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

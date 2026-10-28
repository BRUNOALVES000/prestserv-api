from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from colaboradores.models import Colaborador
from colaboradores.serializers import ColaboradorElegivelLeituraSerializer
from config.permissoes import PermissaoPadraoGlobal

from .models import ConclusaoOrdemServico, HistoricoOrdemServico, OrdemServico
from .serializers import (
    CancelarOrdemServicoSerializer,
    ConcluirOrdemServicoSerializer,
    ConclusaoOrdemServicoSerializer,
    ContinuarOrdemServicoSerializer,
    DefinirOrdemServicoSerializer,
    HistoricoOrdemServicoLeituraSerializer,
    IniciarOrdemServicoSerializer,
    OrdemServicoDetalheSerializer,
    OrdemServicoListaSerializer,
    PausarOrdemServicoSerializer,
    RedefinirOrdemServicoSerializer,
    obter_mensagem_inelegibilidade_tecnico,
)
from .visibilidade import VisibilidadeOrdemServicoMixin


class OrdemServicoListarView(
    VisibilidadeOrdemServicoMixin,
    generics.ListAPIView
):
    # Sem filtro por status: a lista vem na ordem padrão da OS, com as em
    # aberto antes das encerradas, e o front filtra por status. Ela traz só
    # as ordens de serviço que o usuário pode ver.
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        OrdemServico.objects
        .select_related(
            "orcamento",
            "tecnico_responsavel",
        )
        .all()
    )

    serializer_class = OrdemServicoListaSerializer


class OrdemServicoDetalharView(
    VisibilidadeOrdemServicoMixin,
    generics.RetrieveAPIView
):
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        OrdemServico.objects
        .select_related(
            "orcamento",
            "tecnico_responsavel",
            "cancelado_por__colaborador",
        )
        .prefetch_related(
            "orcamento__itens"
        )
        .all()
    )

    serializer_class = OrdemServicoDetalheSerializer


class OrdemServicoHistoricoView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    # O queryset de OrdemServico faz o PermissaoPadraoGlobal exigir
    # view_ordemservico.
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def get(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        registros = (
            HistoricoOrdemServico.objects
            .select_related(
                "usuario__colaborador"
            )
            .filter(
                ordem_servico=ordem_servico
            )
        )

        serializer = HistoricoOrdemServicoLeituraSerializer(
            registros,
            many=True
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class OrdemServicoTecnicosElegiveisView(
    APIView
):
    # O queryset de OrdemServico faz o PermissaoPadraoGlobal exigir
    # view_ordemservico; a lista em si é de colaboradores.
    permission_classes = (
        IsAuthenticated,
        PermissaoPadraoGlobal,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def get(
        self,
        request
    ):
        # A lista serve à escolha do técnico, na definição e na redefinição:
        # quem não define ordens de serviço não a recebe.
        if not request.user.has_perm(
            "ordens_servico.definir_ordem_servico"
        ):
            raise PermissionDenied(
                "O usuário não possui permissão "
                "para definir ordens de serviço."
            )

        colaboradores = (
            Colaborador.objects
            .select_related("usuario")
            .order_by("nome", "id")
        )

        # A mesma regra da definição e da redefinição decide quem entra,
        # então a lista traz exatamente os técnicos que elas aceitam.
        tecnicos = [
            colaborador
            for colaborador in colaboradores
            if obter_mensagem_inelegibilidade_tecnico(colaborador) is None
        ]

        serializer = ColaboradorElegivelLeituraSerializer(
            tecnicos,
            many=True
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class OrdemServicoDefinirView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = DefinirOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço definida "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrdemServicoRedefinirView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = RedefinirOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço redefinida "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrdemServicoIniciarView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = IniciarOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço iniciada "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrdemServicoPausarView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = PausarOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço pausada "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrdemServicoContinuarView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = ContinuarOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço retomada "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrdemServicoConclusaoView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    # Leitura e edição da Conclusão, sem PUT e sem DELETE.
    http_method_names = [
        "get",
        "patch",
    ]

    queryset = (
        OrdemServico.objects
        .all()
    )

    def get_permissions(self):
        # Na leitura, o queryset de OrdemServico faz o PermissaoPadraoGlobal
        # exigir view_ordemservico. Na edição, ele exigiria
        # change_ordemservico: a permissão de execução e o técnico
        # responsável são conferidos no serializer, como nas ações.
        if self.request.method == "GET":
            return [
                IsAuthenticated(),
                PermissaoPadraoGlobal(),
            ]

        return [
            IsAuthenticated(),
        ]

    def _obter_conclusao(self, pk):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        # Toda OS nasce com a Conclusão. Sem ela, a resposta é 404, e não
        # um erro interno.
        return get_object_or_404(
            ConclusaoOrdemServico.objects
            .select_related(
                "ordem_servico",
                "atualizado_por__colaborador",
            ),
            ordem_servico=ordem_servico
        )

    def get(
        self,
        request,
        pk
    ):
        conclusao = self._obter_conclusao(pk)

        serializer = ConclusaoOrdemServicoSerializer(
            conclusao
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def patch(
        self,
        request,
        pk
    ):
        conclusao = self._obter_conclusao(pk)

        serializer = ConclusaoOrdemServicoSerializer(
            conclusao,
            data=request.data,
            partial=True,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        serializer.save()

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )


class OrdemServicoConcluirView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = ConcluirOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço concluída "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )


class OrdemServicoCancelarView(
    VisibilidadeOrdemServicoMixin,
    APIView
):
    permission_classes = (
        IsAuthenticated,
    )

    queryset = (
        OrdemServico.objects
        .all()
    )

    def post(
        self,
        request,
        pk
    ):
        ordem_servico = get_object_or_404(
            self.get_queryset(),
            pk=pk
        )

        serializer = CancelarOrdemServicoSerializer(
            ordem_servico,
            data=request.data,
            context={
                "request": request
            }
        )

        serializer.is_valid(
            raise_exception=True
        )

        ordem_servico = serializer.save()

        return Response(
            {
                "id": ordem_servico.id,
                "status": ordem_servico.status,
                "detail": (
                    "Ordem de serviço cancelada "
                    "com sucesso."
                ),
            },
            status=status.HTTP_200_OK
        )

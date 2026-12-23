from django.db.models import Q
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.roles import Capability
from audit.service import Actor

from . import services
from .models import Category, Medicine, StockMovement, StockStatus
from .operations import AdjustStock, IssueStock, ReceiveStock
from .serializers import (
    AdjustSerializer,
    BatchSerializer,
    CategorySerializer,
    IssueSerializer,
    MedicineSerializer,
    MovementSerializer,
    ReceiveSerializer,
)


def choice_param(request, name, choices):
    value = request.query_params.get(name)
    if value and value not in choices:
        raise ValidationError({name: [f"Use one of: {', '.join(choices)}."]})
    return value


def id_param(request, name):
    value = request.query_params.get(name)
    if value and not (value.isascii() and value.isdigit() and len(value) < 19):
        raise ValidationError({name: ["Use a numeric id."]})
    return value


class CategoryViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    pagination_class = None
    capabilities = {
        "list": Capability.VIEW_INVENTORY,
        "create": Capability.MANAGE_MEDICINES,
    }

    def perform_create(self, serializer):
        serializer.instance = services.create_category(
            Actor.from_request(self.request), **serializer.validated_data
        )


class MedicineViewSet(viewsets.ModelViewSet):
    serializer_class = MedicineSerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]
    capabilities = {
        "list": Capability.VIEW_INVENTORY,
        "retrieve": Capability.VIEW_INVENTORY,
        "batches": Capability.VIEW_INVENTORY,
        "create": Capability.MANAGE_MEDICINES,
        "partial_update": Capability.MANAGE_MEDICINES,
        "destroy": Capability.MANAGE_MEDICINES,
        "restore": Capability.MANAGE_MEDICINES,
        "receive": Capability.RECEIVE_STOCK,
        "issue": Capability.ISSUE_STOCK,
        "adjust": Capability.ADJUST_STOCK,
    }
    orderings = {"name", "code", "available"}

    def get_queryset(self):
        queryset = Medicine.objects.select_related("category").with_stock()
        if self.action != "list":
            return queryset
        params = self.request.query_params
        queryset = queryset.filter(is_active=params.get("archived") != "true")
        for word in params.get("search", "").replace("\x00", "").split():
            queryset = queryset.filter(
                Q(name__icontains=word)
                | Q(code__icontains=word)
                | Q(strength__icontains=word)
                | Q(manufacturer__icontains=word)
            )
        if category := id_param(self.request, "category"):
            queryset = queryset.filter(category_id=category)
        if status := choice_param(self.request, "status", StockStatus.values):
            queryset = queryset.with_status(status)
        ordering = params.get("ordering", "name")
        if ordering.lstrip("-") not in self.orderings:
            raise ValidationError({"ordering": [f"Use one of: {', '.join(sorted(self.orderings))}."]})
        return queryset.order_by(ordering, "strength", "pk")

    @property
    def actor(self):
        return Actor.from_request(self.request)

    def _fresh(self, medicine):
        """Reload so the response carries current stock figures."""
        return self.get_queryset().get(pk=medicine.pk)

    def perform_create(self, serializer):
        medicine = services.create_medicine(self.actor, **serializer.validated_data)
        serializer.instance = self._fresh(medicine)

    def perform_update(self, serializer):
        medicine = services.update_medicine(
            self.actor, serializer.instance, **serializer.validated_data
        )
        serializer.instance = self._fresh(medicine)

    def perform_destroy(self, medicine):
        """DELETE archives, because past movements still refer to the medicine."""
        services.set_archived(self.actor, medicine, True)

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        medicine = services.set_archived(self.actor, self.get_object(), False)
        return Response(self.get_serializer(self._fresh(medicine)).data)

    @action(detail=True)
    def batches(self, request, pk=None):
        return Response(BatchSerializer(self.get_object().batches.all(), many=True).data)

    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        return self._run(ReceiveStock, ReceiveSerializer)

    @action(detail=True, methods=["post"])
    def issue(self, request, pk=None):
        return self._run(IssueStock, IssueSerializer)

    @action(detail=True, methods=["post"])
    def adjust(self, request, pk=None):
        return self._run(AdjustStock, AdjustSerializer)

    def _run(self, operation_class, form_class):
        medicine = self.get_object()
        form = form_class(data=self.request.data, context={"medicine": medicine})
        form.is_valid(raise_exception=True)
        operation = operation_class(
            medicine, user=self.request.user, actor=self.actor, **form.validated_data
        )
        movements = operation.execute()
        return Response(
            {
                "medicine": self.get_serializer(self._fresh(medicine)).data,
                "movements": MovementSerializer(movements, many=True).data,
            },
            status=201,
        )


class MovementViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = MovementSerializer
    capabilities = {"list": Capability.VIEW_INVENTORY}

    def get_queryset(self):
        queryset = StockMovement.objects.select_related("batch__medicine", "user")
        if medicine := id_param(self.request, "medicine"):
            queryset = queryset.filter(batch__medicine_id=medicine)
        if kind := choice_param(self.request, "kind", StockMovement.Kind.values):
            queryset = queryset.filter(kind=kind)
        return queryset


class SummaryView(APIView):
    capabilities = {"get": Capability.VIEW_INVENTORY}

    def get(self, request):
        active = Medicine.objects.filter(is_active=True).with_stock()
        return Response(
            {
                "medicines": active.count(),
                "low": active.with_status(StockStatus.LOW).count(),
                "out": active.with_status(StockStatus.OUT).count(),
                "with_expired": active.filter(expired__gt=0).count(),
            }
        )

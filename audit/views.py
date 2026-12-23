from datetime import datetime, time, timedelta

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.roles import Capability
from config.exceptions import AuditUnavailable

from .repository import AuditStoreError, get_repository


class AuditFilterSerializer(serializers.Serializer):
    username = serializers.CharField(required=False, allow_blank=True, max_length=150)
    action = serializers.CharField(required=False, allow_blank=True, max_length=50)
    entity_type = serializers.CharField(required=False, allow_blank=True, max_length=50)
    entity_id = serializers.CharField(required=False, allow_blank=True, max_length=50)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False, help_text="Included in the results.")
    page = serializers.IntegerField(default=1, min_value=1, max_value=100000)
    page_size = serializers.IntegerField(default=25, min_value=1, max_value=100)

    def validate(self, attrs):
        start, end = attrs.get("date_from"), attrs.get("date_to")
        if start and end and start > end:
            raise serializers.ValidationError({"date_to": ["Must be on or after the start date."]})
        return attrs


class AuditEventView(APIView):
    """Read the audit trail. No endpoint changes or removes events."""

    capabilities = {"get": Capability.VIEW_AUDIT}

    def get(self, request):
        # Empty query values mean "no filter".
        given = {key: value for key, value in request.query_params.items() if value}
        form = AuditFilterSerializer(data=given)
        form.is_valid(raise_exception=True)
        filters = dict(form.validated_data)
        page, size = filters.pop("page"), filters.pop("page_size")
        if "date_from" in filters:
            filters["since"] = self._midnight(filters.pop("date_from"))
        if "date_to" in filters:
            filters["until"] = self._midnight(filters.pop("date_to") + timedelta(days=1))
        try:
            total, events = get_repository().search(
                filters=filters, offset=(page - 1) * size, limit=size
            )
        except AuditStoreError as error:
            raise AuditUnavailable() from error
        return Response({"count": total, "page": page, "page_size": size, "results": events})

    @staticmethod
    def _midnight(day):
        return timezone.make_aware(datetime.combine(day, time.min))

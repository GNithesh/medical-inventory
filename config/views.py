from django.db import DatabaseError, connection
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.repository import AuditStoreError, get_repository


class HealthView(APIView):
    """Report whether each database answers."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        checks = {"postgresql": self._postgres(), "mongodb": self._mongo()}
        return Response(checks, status=200 if all(checks.values()) else 503)

    @staticmethod
    def _postgres():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            return True
        except DatabaseError:
            return False

    @staticmethod
    def _mongo():
        try:
            get_repository().ping()
            return True
        except AuditStoreError:
            return False

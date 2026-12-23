from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.views import exception_handler as drf_exception_handler

from audit.service import Actor, record


class Conflict(APIException):
    """The request is well formed but the current state does not allow it."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "The current state does not allow this."
    default_code = "conflict"


class AuditUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The audit store can't be reached. Check that MongoDB is running."
    default_code = "audit_unavailable"


def exception_handler(exc, context):
    """Use DRF's responses, and put refused requests on the audit trail."""
    response = drf_exception_handler(exc, context)
    request = context.get("request")
    if isinstance(exc, PermissionDenied) and request and request.user.is_authenticated:
        record(
            Actor.from_request(request),
            action="access.denied",
            summary=f"Refused {request.method} {request.path}",
        )
    return response

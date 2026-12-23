"""Record audit events and deliver them to the audit store."""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone

from .models import AuditOutbox
from .repository import AuditStoreError, get_repository

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Actor:
    """Who did something, copied at the time so later edits don't rewrite history."""

    user_id: int | None
    username: str
    role: str
    ip: str | None = None

    @classmethod
    def of(cls, user, request=None):
        ip = request.META.get("REMOTE_ADDR") if request else None
        return cls(user.pk, user.username, user.role, ip)

    @classmethod
    def from_request(cls, request):
        return cls.of(request.user, request)

    @classmethod
    def anonymous(cls, request, username):
        return cls(None, username, "", request.META.get("REMOTE_ADDR"))

    def as_dict(self):
        return {"id": self.user_id, "username": self.username, "role": self.role, "ip": self.ip}


def diff(before, instance, fields):
    """Return {field: {from, to}} for the fields that differ from ``before``."""
    changes = {}
    for name in fields:
        old, new = _plain(before.get(name)), _plain(getattr(instance, name))
        if old != new:
            changes[name] = {"from": old, "to": new}
    return changes


def _plain(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)


def record(actor, *, action, summary, entity=None, changes=None):
    """Queue an event with the current transaction, then deliver after commit."""
    event_id = uuid.uuid4()
    event = {
        "id": str(event_id),
        "timestamp": timezone.now().isoformat(),
        "actor": actor.as_dict(),
        "action": action,
        "summary": summary,
        "entity": None,
        "changes": changes or {},
    }
    if entity:
        kind, pk, label = entity
        event["entity"] = {"type": kind, "id": str(pk), "label": label}
    AuditOutbox.objects.create(event_id=event_id, payload=event)
    transaction.on_commit(deliver_quietly)


def deliver_pending(batch_size=200):
    """Copy the oldest queued events to the store. Return how many were sent."""
    with transaction.atomic():
        rows = list(
            AuditOutbox.objects.select_for_update(skip_locked=True).order_by("created_at")[:batch_size]
        )
        if rows:
            get_repository().append([row.payload for row in rows])
            AuditOutbox.objects.filter(pk__in=[row.pk for row in rows]).delete()
    return len(rows)


def deliver_quietly():
    """A store outage must not fail a change that is already committed."""
    try:
        deliver_pending()
    except AuditStoreError as error:
        logger.error("Audit events stay queued, the store is unavailable: %s", error)

import uuid

from django.db import models


class AuditOutbox(models.Model):
    """Audit events waiting to be copied to MongoDB.

    The row is written in the same PostgreSQL transaction as the change it
    describes. Either both are saved or neither is, even if MongoDB is down.
    """

    event_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]

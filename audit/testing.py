"""An audit store that lives in memory, for tests."""

from .repository import AuditRepository, AuditStoreError


class InMemoryAuditRepository(AuditRepository):
    def __init__(self):
        self.events = {}
        self.online = True

    def append(self, events):
        self.ping()
        for event in events:
            self.events.setdefault(event["id"], event)

    def search(self, *, filters, offset, limit):
        self.ping()
        found = sorted(self.events.values(), key=lambda e: e["timestamp"], reverse=True)
        return len(found), found[offset : offset + limit]

    def ping(self):
        if not self.online:
            raise AuditStoreError("offline")

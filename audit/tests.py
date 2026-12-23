import uuid
from datetime import timedelta
from unittest import mock, skipUnless

from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from accounts.roles import Role
from audit.models import AuditOutbox
from audit.repository import AuditStoreError, MongoAuditRepository
from audit.service import deliver_pending
from audit.testing import InMemoryAuditRepository
from config.testing import ApiTest


class DeliveryTests(ApiTest):
    def setUp(self):
        super().setUp()
        self.store = InMemoryAuditRepository()
        for target in ("audit.service.get_repository", "audit.views.get_repository"):
            patcher = mock.patch(target, return_value=self.store)
            patcher.start()
            self.addCleanup(patcher.stop)

    def change_shelf(self, value):
        with self.captureOnCommitCallbacks(execute=True):
            return self.as_role(Role.MANAGER).patch(self.url(), {"location": value})

    def test_events_reach_the_store_after_commit(self):
        self.change_shelf("B2")
        self.assertEqual(AuditOutbox.objects.count(), 0)
        event = next(iter(self.store.events.values()))
        self.assertEqual(event["changes"], {"location": {"from": "", "to": "B2"}})
        self.assertEqual(event["actor"]["username"], "manager")

    def test_outage_keeps_the_change_and_queues_the_event(self):
        self.store.online = False
        with self.assertLogs("audit.service", "ERROR"):
            self.assertEqual(self.change_shelf("B2").status_code, 200)
        self.assertEqual(AuditOutbox.objects.count(), 1)

        self.store.online = True
        self.change_shelf("B3")
        self.assertEqual(AuditOutbox.objects.count(), 0)
        self.assertEqual(len(self.store.events), 2)

    def test_failed_change_leaves_no_event(self):
        response = self.as_role(Role.PHARMACIST).post(self.url("issue"), {"quantity": 5})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.audited("stock.issue"), [])

    def test_only_admin_and_auditor_can_read(self):
        for role in Role:
            expected = 200 if role in (Role.ADMIN, Role.AUDITOR) else 403
            self.assertEqual(self.as_role(role).get("/api/audit/").status_code, expected, role)

    def test_events_cannot_be_changed_through_the_api(self):
        client = self.as_role(Role.ADMIN)
        for method in ("post", "put", "patch", "delete"):
            self.assertIn(getattr(client, method)("/api/audit/", {}).status_code, (403, 405))

    def test_store_outage_is_reported_when_reading(self):
        self.store.online = False
        self.assertEqual(self.as_role(Role.AUDITOR).get("/api/audit/").status_code, 503)

    def test_bad_filters_are_rejected(self):
        client = self.as_role(Role.AUDITOR)
        for query in ("page=0", "date_from=soon", "date_from=2026-02-02&date_to=2026-01-01"):
            self.assertEqual(client.get(f"/api/audit/?{query}").status_code, 400, query)


def mongo_is_running():
    try:
        MongoAuditRepository().ping()
        return True
    except AuditStoreError:
        return False


@skipUnless(mongo_is_running(), "MongoDB is not running")
class MongoRepositoryTests(TestCase):
    """Runs against a real MongoDB server, in a database it creates and drops."""

    def setUp(self):
        name = f"mims_test_{uuid.uuid4().hex[:12]}"
        self.repository = MongoAuditRepository(settings.MONGO_URI, name)
        self.addCleanup(self.repository._client.drop_database, name)
        self.now = timezone.now()

    def event(self, minutes, username="asha", action="stock.issue"):
        return {
            "id": str(uuid.uuid4()),
            "timestamp": (self.now + timedelta(minutes=minutes)).isoformat(),
            "actor": {"username": username},
            "action": action,
            "entity": {"type": "medicine", "id": "7"},
        }

    def test_newest_first_with_paging(self):
        events = [self.event(i) for i in range(5)]
        self.repository.append(events)
        total, found = self.repository.search(filters={}, offset=1, limit=2)
        self.assertEqual(total, 5)
        self.assertEqual([e["id"] for e in found], [events[3]["id"], events[2]["id"]])

    def test_same_event_twice_is_stored_once_and_not_overwritten(self):
        event = self.event(0)
        self.repository.append([event])
        self.repository.append([{**event, "action": "tampered"}])
        total, found = self.repository.search(filters={}, offset=0, limit=10)
        self.assertEqual((total, found[0]["action"]), (1, "stock.issue"))

    def test_filters(self):
        self.repository.append([self.event(0), self.event(10, "ravi"), self.event(20, action="auth.login")])
        for filters, expected in [
            ({"username": "ravi"}, 1),
            ({"action": "stock.issue"}, 2),
            ({"entity_id": "7", "entity_type": "medicine"}, 3),
            ({"since": self.now + timedelta(minutes=5)}, 2),
            ({"until": self.now + timedelta(minutes=5)}, 1),
        ]:
            total, _ = self.repository.search(filters=filters, offset=0, limit=10)
            self.assertEqual(total, expected, filters)

    def test_unreachable_server_raises_our_error(self):
        with self.assertRaises(AuditStoreError):
            MongoAuditRepository("mongodb://localhost:1", "x").ping()


class RollbackTests(ApiTest):
    def test_delivery_failure_keeps_rows(self):
        self.stock("B1", 5, 30)
        store = InMemoryAuditRepository()
        store.online = False
        with mock.patch("audit.service.get_repository", return_value=store):
            with self.assertRaises(AuditStoreError):
                deliver_pending()
        self.assertEqual(AuditOutbox.objects.count(), 1)

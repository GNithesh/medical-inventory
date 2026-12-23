import threading
from io import StringIO
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from rest_framework.exceptions import ValidationError as ApiValidationError

from accounts.models import User
from accounts.roles import Role
from config.testing import ApiTest, in_days
from inventory.models import Batch, Category, Medicine, StockMovement
from inventory.operations import IssueStock, ReceiveStock, StockOperation


class ReceiveTests(ApiTest):
    def receive(self, **changes):
        body = {"batch_number": "b1", "expiry_date": in_days(60).isoformat(), "quantity": 40, **changes}
        return self.as_role(Role.MANAGER).post(self.url("receive"), body)

    def test_new_batch_then_top_up(self):
        self.assertEqual(self.receive().status_code, 201)
        response = self.receive(quantity=10)
        self.assertEqual(response.data["medicine"]["available"], 50)
        self.assertEqual(response.data["movements"][0]["balance"], 50)
        self.assertEqual(Batch.objects.get().number, "B1")

    def test_rejects_bad_deliveries(self):
        self.receive()
        for change in (
            {"quantity": 0}, {"quantity": -5}, {"quantity": 1.5}, {"batch_number": ""},
            {"batch_number": "B9", "expiry_date": in_days(-1).isoformat()},
            {"expiry_date": in_days(61).isoformat()},
        ):
            self.assertEqual(self.receive(**change).status_code, 400, change)
        self.assertEqual(Batch.objects.count(), 1)

    def test_expiry_today_is_still_usable(self):
        self.assertEqual(self.receive(expiry_date=in_days(0).isoformat()).data["medicine"]["available"], 40)


class IssueTests(ApiTest):
    def issue(self, **body):
        return self.as_role(Role.PHARMACIST).post(self.url("issue"), body)

    def test_earliest_expiry_goes_first_and_spills_over(self):
        late, early = self.stock("LATE", 50, 200), self.stock("EARLY", 30, 20)
        response = self.issue(quantity=45, note="Ward 3")
        self.assertEqual(
            [(m["batch_number"], m["change"]) for m in response.data["movements"]],
            [("EARLY", -30), ("LATE", -15)],
        )
        late.refresh_from_db()
        early.refresh_from_db()
        self.assertEqual((early.quantity, late.quantity), (0, 35))
        event = self.audited("stock.issue")[0]
        self.assertEqual(event["changes"]["batch LATE"], {"from": 50, "to": 35})

    def test_expired_units_are_never_issued(self):
        batch = self.stock("OLD", 30, 5)
        Batch.objects.filter(pk=batch.pk).update(expiry_date=in_days(-1))
        self.stock("NEW", 10, 90)
        self.assertEqual(self.issue(quantity=11).status_code, 400)
        self.assertEqual(self.issue(quantity=1, batch=batch.pk).status_code, 400)
        self.assertEqual(self.issue(quantity=10).status_code, 201)

    def test_too_many_changes_nothing(self):
        batch = self.stock("B1", 10, 90)
        response = self.issue(quantity=11)
        self.assertIn("Only 10", response.data["quantity"][0])
        batch.refresh_from_db()
        self.assertEqual(batch.quantity, 10)

    def test_batch_of_another_medicine_is_refused(self):
        other = Medicine.objects.create(code="X", name="X", form="tablet", category=self.category)
        batch = Batch.objects.create(medicine=other, number="X1", expiry_date=in_days(9), quantity=5)
        self.stock("B1", 10, 90)
        self.assertEqual(self.issue(quantity=1, batch=batch.pk).status_code, 400)


class AdjustTests(ApiTest):
    def adjust(self, **body):
        return self.as_role(Role.MANAGER).post(self.url("adjust"), body)

    def test_sets_the_counted_quantity(self):
        batch = self.stock("B1", 10, 90)
        response = self.adjust(batch=batch.pk, counted=7, note="3 broken")
        self.assertEqual(response.data["movements"][0]["change"], -3)
        self.assertEqual(response.data["medicine"]["on_hand"], 7)

    def test_needs_a_reason_and_a_difference(self):
        batch = self.stock("B1", 10, 90)
        self.assertEqual(self.adjust(batch=batch.pk, counted=7).status_code, 400)
        self.assertEqual(self.adjust(batch=batch.pk, counted=10, note="Count").status_code, 400)


class MedicineTests(ApiTest):
    def test_status_and_filters_agree(self):
        client = self.as_role(Role.AUDITOR)

        def status():
            row = client.get(self.url()).data["status"]
            self.assertEqual(client.get(f"/api/medicines/?status={row}").data["count"], 1)
            return row

        self.assertEqual(status(), "out")
        self.stock("B1", 49, 90)
        self.assertEqual(status(), "low")
        self.stock("B1", 1, 90)
        self.assertEqual(status(), "ok")

    def test_search_matches_every_word(self):
        client = self.as_role(Role.AUDITOR)
        for text, count in (("amox 500", 1), ("amx", 1), ("amox 250", 0), ("%", 0)):
            self.assertEqual(client.get("/api/medicines/", {"search": text}).data["count"], count, text)

    def test_bad_query_values_get_400(self):
        client = self.as_role(Role.AUDITOR)
        for query in ("medicines/?status=x", "medicines/?category=x", "medicines/?ordering=password",
                      "movements/?kind=x", "movements/?medicine=x"):
            self.assertEqual(client.get(f"/api/{query}").status_code, 400, query)

    def test_duplicate_code_ignores_case(self):
        body = {"code": "amx-500", "name": "Copy", "form": "tablet", "category": self.category.pk}
        self.assertEqual(self.as_role(Role.MANAGER).post("/api/medicines/", body).status_code, 400)

    def test_edit_records_only_what_changed(self):
        self.as_role(Role.MANAGER).patch(self.url(), {"name": "Amoxicillin", "reorder_level": 80})
        changes = self.audited("medicine.updated")[0]["changes"]
        self.assertEqual(changes, {"reorder_level": {"from": 50, "to": 80}})

    def test_archive_needs_empty_shelves(self):
        client = self.as_role(Role.ADMIN)
        self.stock("B1", 5, 90)
        self.assertEqual(client.delete(self.url()).status_code, 409)
        client.post(self.url("issue"), {"quantity": 5})
        self.assertEqual(client.delete(self.url()).status_code, 204)
        self.assertEqual(client.get("/api/medicines/").data["count"], 0)
        self.assertEqual(client.get("/api/medicines/?archived=true").data["count"], 1)
        body = {"batch_number": "B2", "expiry_date": in_days(9).isoformat(), "quantity": 1}
        self.assertEqual(client.post(self.url("receive"), body).status_code, 409)
        self.assertTrue(client.post(self.url("restore")).data["is_active"])


class ModelRuleTests(ApiTest):
    def test_batch_guards_its_quantity(self):
        batch = Batch(number="B", quantity=5)
        for call in (lambda: batch.remove(6), lambda: batch.add(0), lambda: batch.remove(-1)):
            with self.assertRaises(ValidationError):
                call()
        self.assertEqual(batch.quantity, 5)

    def test_database_refuses_negative_stock(self):
        batch = self.stock("B1", 5, 9)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Batch.objects.filter(pk=batch.pk).update(quantity=-1)

    def test_movements_are_write_once(self):
        self.stock("B1", 5, 9)
        movement = StockMovement.objects.get()
        for call in (movement.save, movement.delete):
            with self.assertRaises(ValidationError):
                call()

    def test_operation_base_class_is_abstract(self):
        with self.assertRaises(TypeError):
            StockOperation(self.medicine, user=None)


class ConcurrencyTests(TransactionTestCase):
    def test_simultaneous_issues_cannot_oversell(self):
        user = User.objects.create_user("p", role=Role.ADMIN)
        medicine = Medicine.objects.create(
            code="A", name="A", form="tablet", category=Category.objects.create(name="C")
        )
        ReceiveStock(
            medicine, user=user, batch_number="B", expiry_date=in_days(9), quantity=10
        ).execute()
        results, barrier = [], threading.Barrier(5)

        def issue():
            try:
                barrier.wait()
                IssueStock(medicine, user=user, quantity=4).execute()
                results.append("issued")
            except ApiValidationError:
                results.append("refused")
            finally:
                connection.close()

        with mock.patch("audit.service.deliver_pending"):
            threads = [threading.Thread(target=issue) for _ in range(5)]
            [thread.start() for thread in threads]
            [thread.join() for thread in threads]
        self.assertEqual(sorted(results), ["issued"] * 2 + ["refused"] * 3)
        self.assertEqual(Batch.objects.get().quantity, 2)


class SeedTests(TestCase):
    def test_runs_once_and_then_refuses(self):
        call_command("seed_demo", password="Sample-pass-42", stdout=StringIO())
        self.assertEqual(Medicine.objects.count(), 14)
        with self.assertRaises(CommandError):
            call_command("seed_demo", password="Sample-pass-42")

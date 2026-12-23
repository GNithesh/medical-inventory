from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from accounts.roles import Role
from audit.models import AuditOutbox
from inventory.models import Category, Medicine
from inventory.operations import ReceiveStock

PASSWORD = "Correct-horse-77"


def in_days(days):
    return timezone.localdate() + timedelta(days=days)


class ApiTest(APITestCase):
    """One user per role, one medicine, and shortcuts for calling the API."""

    @classmethod
    def setUpTestData(cls):
        cls.users = {
            role: User.objects.create_user(role.value, password=PASSWORD, role=role) for role in Role
        }
        cls.category = Category.objects.create(name="Antibiotics")
        cls.medicine = Medicine.objects.create(
            code="AMX-500", name="Amoxicillin", strength="500 mg", form="capsule",
            category=cls.category, unit="capsule", reorder_level=50,
        )

    def setUp(self):
        cache.clear()

    def as_role(self, role):
        self.client.force_authenticate(self.users[role])
        return self.client

    def stock(self, number, quantity, days):
        ReceiveStock(
            self.medicine, user=self.users[Role.MANAGER],
            batch_number=number, expiry_date=in_days(days), quantity=quantity,
        ).execute()
        return self.medicine.batches.get(number=number)

    def url(self, action=""):
        return f"/api/medicines/{self.medicine.pk}/" + (f"{action}/" if action else "")

    def audited(self, action):
        return [r.payload for r in AuditOutbox.objects.all() if r.payload["action"] == action]

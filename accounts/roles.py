"""The whole access policy, in one place."""

from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Administrator"
    MANAGER = "manager", "Inventory manager"
    PHARMACIST = "pharmacist", "Pharmacist"
    AUDITOR = "auditor", "Auditor"


class Capability(models.TextChoices):
    VIEW_INVENTORY = "inventory.view"
    MANAGE_MEDICINES = "medicine.manage"
    RECEIVE_STOCK = "stock.receive"
    ISSUE_STOCK = "stock.issue"
    ADJUST_STOCK = "stock.adjust"
    VIEW_AUDIT = "audit.view"
    MANAGE_USERS = "user.manage"


ROLE_CAPABILITIES = {
    Role.ADMIN: frozenset(Capability),
    Role.MANAGER: frozenset(
        {
            Capability.VIEW_INVENTORY,
            Capability.MANAGE_MEDICINES,
            Capability.RECEIVE_STOCK,
            Capability.ADJUST_STOCK,
        }
    ),
    Role.PHARMACIST: frozenset({Capability.VIEW_INVENTORY, Capability.ISSUE_STOCK}),
    Role.AUDITOR: frozenset({Capability.VIEW_INVENTORY, Capability.VIEW_AUDIT}),
}

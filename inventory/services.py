"""Changes to medicine records. Stock changes live in operations.py."""

from django.db import transaction
from django.db.models import Sum

from audit.service import diff, record
from config.exceptions import Conflict

from .models import Category, Medicine

TRACKED = [
    "code", "name", "strength", "form", "category",
    "manufacturer", "unit", "location", "reorder_level",
]


def _entity(medicine):
    return ("medicine", medicine.pk, str(medicine))


@transaction.atomic
def create_category(actor, **fields):
    category = Category.objects.create(**fields)
    record(
        actor,
        action="category.created",
        entity=("category", category.pk, category.name),
        summary=f"Added category {category.name}",
    )
    return category


@transaction.atomic
def create_medicine(actor, **fields):
    medicine = Medicine.objects.create(**fields)
    record(
        actor,
        action="medicine.created",
        entity=_entity(medicine),
        summary=f"Added {medicine}",
        changes=diff({}, medicine, TRACKED),
    )
    return medicine


@transaction.atomic
def update_medicine(actor, medicine, **fields):
    medicine = Medicine.objects.select_for_update().get(pk=medicine.pk)
    before = {name: getattr(medicine, name) for name in TRACKED}
    for name, value in fields.items():
        setattr(medicine, name, value)
    changes = diff(before, medicine, TRACKED)
    if changes:
        medicine.save()
        record(
            actor,
            action="medicine.updated",
            entity=_entity(medicine),
            summary=f"Updated {medicine}",
            changes=changes,
        )
    return medicine


@transaction.atomic
def set_archived(actor, medicine, archived):
    medicine = Medicine.objects.select_for_update().get(pk=medicine.pk)
    if medicine.is_active == (not archived):
        return medicine
    if archived and medicine.batches.aggregate(total=Sum("quantity"))["total"]:
        raise Conflict("Units are still in stock. Issue them or adjust them to zero first.")
    medicine.is_active = not archived
    medicine.save(update_fields=["is_active", "updated_at"])
    verb = "archived" if archived else "restored"
    record(
        actor,
        action=f"medicine.{verb}",
        entity=_entity(medicine),
        summary=f"{verb.capitalize()} {medicine}",
    )
    return medicine

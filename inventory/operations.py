"""Stock operations.

StockOperation.execute() is the only path that changes stock. It takes the lock,
applies the change, writes the movements and records the audit event. Each
subclass decides which batches change and by how much.
"""

from abc import ABC, abstractmethod

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit.service import Actor, record
from config.exceptions import Conflict

from .models import Batch, Medicine, StockMovement


def units(count, medicine):
    """Format a count such as '20 x tablet' without guessing at plurals."""
    return f"{count} x {medicine.unit}"


class StockOperation(ABC):
    kind: StockMovement.Kind

    def __init__(self, medicine, *, user, actor=None, note=""):
        self.medicine = medicine
        self.user = user
        self.actor = actor or Actor.of(user)
        self.note = note

    @transaction.atomic
    def execute(self):
        # Locking the medicine makes operations on it run one after another, so
        # two people can't issue the same units.
        self.medicine = Medicine.objects.select_for_update().get(pk=self.medicine.pk)
        if not self.medicine.is_active:
            raise Conflict("This medicine is archived. Restore it before changing its stock.")
        movements = [self._apply(batch, change) for batch, change in self.plan()]
        record(
            self.actor,
            action=f"stock.{self.kind.value}",
            entity=("medicine", self.medicine.pk, str(self.medicine)),
            summary=self.describe(movements),
            changes={
                f"batch {m.batch.number}": {"from": m.balance - m.change, "to": m.balance}
                for m in movements
            },
        )
        return movements

    @abstractmethod
    def plan(self):
        """Return a list of (batch, signed change). Runs while the lock is held."""

    @abstractmethod
    def describe(self, movements):
        """Return one line for the audit trail."""

    def _apply(self, batch, change):
        try:
            batch.add(change) if change > 0 else batch.remove(-change)
        except DjangoValidationError as error:
            raise ValidationError({"quantity": error.messages}) from error
        batch.save(update_fields=["quantity", "updated_at"])
        return StockMovement.objects.create(
            batch=batch,
            kind=self.kind,
            change=change,
            balance=batch.quantity,
            note=self.note,
            user=self.user,
        )


class ReceiveStock(StockOperation):
    """Add a delivery to a new or existing batch."""

    kind = StockMovement.Kind.RECEIVE

    def __init__(self, medicine, *, batch_number, expiry_date, quantity, **kwargs):
        super().__init__(medicine, **kwargs)
        self.batch_number = batch_number
        self.expiry_date = expiry_date
        self.quantity = quantity

    def plan(self):
        if self.expiry_date < timezone.localdate():
            raise ValidationError({"expiry_date": ["This batch has already expired."]})
        batch, created = Batch.objects.get_or_create(
            medicine=self.medicine,
            number=self.batch_number,
            defaults={"expiry_date": self.expiry_date},
        )
        if not created and batch.expiry_date != self.expiry_date:
            raise ValidationError(
                {"expiry_date": [f"Batch {batch.number} is on record with expiry {batch.expiry_date}."]}
            )
        return [(batch, self.quantity)]

    def describe(self, movements):
        return f"Received {units(self.quantity, self.medicine)} of {self.medicine}"


class IssueStock(StockOperation):
    """Take units out, using the batch that expires first unless one is named."""

    kind = StockMovement.Kind.ISSUE

    def __init__(self, medicine, *, quantity, batch=None, **kwargs):
        super().__init__(medicine, **kwargs)
        self.quantity = quantity
        self.batch = batch

    def plan(self):
        usable = Batch.objects.filter(
            medicine=self.medicine, quantity__gt=0, expiry_date__gte=timezone.localdate()
        )
        if self.batch is not None:
            usable = usable.filter(pk=self.batch.pk)
        steps, remaining = [], self.quantity
        for batch in usable.order_by("expiry_date", "pk"):
            taken = min(batch.quantity, remaining)
            steps.append((batch, -taken))
            remaining -= taken
            if remaining == 0:
                return steps
        available = self.quantity - remaining
        raise ValidationError({"quantity": [f"Only {available} unexpired units are available."]})

    def describe(self, movements):
        return f"Issued {units(self.quantity, self.medicine)} of {self.medicine}"


class AdjustStock(StockOperation):
    """Set a batch to the number of units actually counted on the shelf."""

    kind = StockMovement.Kind.ADJUST

    def __init__(self, medicine, *, batch, counted, **kwargs):
        super().__init__(medicine, **kwargs)
        self.batch = batch
        self.counted = counted

    def plan(self):
        batch = Batch.objects.get(pk=self.batch.pk, medicine=self.medicine)
        change = self.counted - batch.quantity
        if change == 0:
            raise ValidationError({"counted": [f"The record already says {self.counted}."]})
        return [(batch, change)]

    def describe(self, movements):
        change = movements[0].change
        return f"Adjusted {self.medicine} by {change:+d} x {self.medicine.unit}: {self.note}"

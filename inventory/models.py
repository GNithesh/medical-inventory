from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q, Sum
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Category(models.Model):
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                name="category_name_unique",
                violation_error_message="This category already exists.",
            )
        ]

    def __str__(self):
        return self.name


class StockStatus(models.TextChoices):
    OK = "ok", "In stock"
    LOW = "low", "Below reorder level"
    OUT = "out", "Out of stock"


class MedicineQuerySet(models.QuerySet):
    def with_stock(self):
        """Add on_hand, expired and available. Expired units can't be issued."""
        today = timezone.localdate()
        return self.annotate(
            on_hand=Coalesce(Sum("batches__quantity"), 0),
            expired=Coalesce(
                Sum("batches__quantity", filter=Q(batches__expiry_date__lt=today)), 0
            ),
        ).annotate(available=F("on_hand") - F("expired"))

    def with_status(self, status):
        """Filter a with_stock() queryset. Mirrors Medicine.status_for."""
        return {
            StockStatus.OUT: self.filter(available=0),
            StockStatus.LOW: self.filter(available__gt=0, available__lt=F("reorder_level")),
            StockStatus.OK: self.filter(available__gt=0, available__gte=F("reorder_level")),
        }[status]


class Medicine(TimestampedModel):
    class Form(models.TextChoices):
        TABLET = "tablet", "Tablet"
        CAPSULE = "capsule", "Capsule"
        LIQUID = "liquid", "Oral liquid"
        INJECTION = "injection", "Injection"
        INHALER = "inhaler", "Inhaler"
        TOPICAL = "topical", "Cream or ointment"
        DROPS = "drops", "Drops"
        OTHER = "other", "Other"

    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    strength = models.CharField(max_length=50, blank=True)
    form = models.CharField(max_length=20, choices=Form.choices)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="medicines")
    manufacturer = models.CharField(max_length=120, blank=True)
    unit = models.CharField(max_length=30, default="tablet", help_text="What one unit of stock is.")
    location = models.CharField(max_length=50, blank=True)
    reorder_level = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    objects = MedicineQuerySet.as_manager()

    class Meta:
        ordering = ["name", "strength", "pk"]

    def __str__(self):
        return f"{self.name} {self.strength}".strip()

    def status_for(self, available):
        if available == 0:
            return StockStatus.OUT
        return StockStatus.LOW if available < self.reorder_level else StockStatus.OK


class Batch(TimestampedModel):
    """Units of a medicine that share a batch number and expiry date.

    Quantity changes only through add() and remove(), which keep it from going
    below zero. The database constraint is the second line of defence.
    """

    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="batches")
    number = models.CharField(max_length=50)
    expiry_date = models.DateField()
    quantity = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["expiry_date", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["medicine", "number"], name="batch_unique_per_medicine")
        ]

    def __str__(self):
        return self.number

    @property
    def is_expired(self):
        """A batch can be used up to and including its expiry date."""
        return self.expiry_date < timezone.localdate()

    def add(self, units):
        self._require_positive(units)
        self.quantity += units

    def remove(self, units):
        self._require_positive(units)
        if units > self.quantity:
            raise ValidationError(f"Batch {self.number} has only {self.quantity} units.")
        self.quantity -= units

    @staticmethod
    def _require_positive(units):
        if units <= 0:
            raise ValidationError("Quantity must be greater than zero.")


class StockMovement(models.Model):
    """One change to one batch. Movements are written once and never edited."""

    class Kind(models.TextChoices):
        RECEIVE = "receive", "Received"
        ISSUE = "issue", "Issued"
        ADJUST = "adjust", "Adjusted"

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    change = models.IntegerField()
    balance = models.PositiveIntegerField(help_text="Units left in the batch afterwards.")
    note = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Stock movements can't be edited.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movements can't be deleted.")

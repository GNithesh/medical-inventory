from rest_framework import serializers

from .models import Batch, Category, Medicine, StockMovement

MAX_UNITS = 1_000_000


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]

    def validate_name(self, name):
        if Category.objects.filter(name__iexact=name).exists():
            raise serializers.ValidationError("This category already exists.")
        return name


class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Batch
        fields = ["id", "number", "expiry_date", "quantity", "is_expired"]


class MedicineSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    form_label = serializers.CharField(source="get_form_display", read_only=True)
    on_hand = serializers.IntegerField(read_only=True)
    expired = serializers.IntegerField(read_only=True)
    available = serializers.IntegerField(read_only=True)
    status = serializers.SerializerMethodField()

    class Meta:
        model = Medicine
        fields = [
            "id", "code", "name", "strength", "form", "form_label", "category", "category_name",
            "manufacturer", "unit", "location", "reorder_level", "is_active",
            "on_hand", "expired", "available", "status", "created_at", "updated_at",
        ]
        read_only_fields = ["is_active"]
        extra_kwargs = {"reorder_level": {"max_value": MAX_UNITS}}

    def get_status(self, medicine):
        return medicine.status_for(medicine.available)

    def validate_code(self, code):
        code = code.upper()
        others = Medicine.objects.filter(code=code)
        if self.instance:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError("Another medicine uses this code.")
        return code


class MovementSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source="get_kind_display")
    medicine = serializers.IntegerField(source="batch.medicine_id")
    medicine_name = serializers.CharField(source="batch.medicine.__str__")
    unit = serializers.CharField(source="batch.medicine.unit")
    batch_number = serializers.CharField(source="batch.number")
    username = serializers.CharField(source="user.username")

    class Meta:
        model = StockMovement
        fields = [
            "id", "kind", "kind_label", "medicine", "medicine_name", "unit", "batch_number",
            "change", "balance", "note", "username", "created_at",
        ]


class BatchField(serializers.PrimaryKeyRelatedField):
    """Accept only batches that belong to the medicine in the URL."""

    def get_queryset(self):
        return Batch.objects.filter(medicine=self.context["medicine"])


class ReceiveSerializer(serializers.Serializer):
    batch_number = serializers.CharField(max_length=50)
    expiry_date = serializers.DateField()
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_UNITS)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)

    def validate_batch_number(self, number):
        return number.upper()


class IssueSerializer(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_UNITS)
    batch = BatchField(required=False, allow_null=True)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class AdjustSerializer(serializers.Serializer):
    batch = BatchField()
    counted = serializers.IntegerField(min_value=0, max_value=MAX_UNITS)
    note = serializers.CharField(max_length=200)

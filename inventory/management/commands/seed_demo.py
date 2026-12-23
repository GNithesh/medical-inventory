from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from accounts.roles import Role
from accounts.services import create_user
from audit.service import Actor
from inventory.models import Batch, Medicine
from inventory.operations import IssueStock, ReceiveStock
from inventory.services import create_category, create_medicine

USERS = [
    ("admin", "Asha", "Menon", Role.ADMIN),
    ("manager", "Ravi", "Kapoor", Role.MANAGER),
    ("pharmacist", "Leela", "Thomas", Role.PHARMACIST),
    ("auditor", "Daniel", "Joseph", Role.AUDITOR),
]

# code, name, strength, form, category, unit, shelf, reorder level,
# [(days until expiry, units received)], units issued. Sample values only.
MEDICINES = [
    ("PAR-500", "Paracetamol", "500 mg", "tablet", "Pain and fever", "tablet", "A1", 400, [(120, 300), (420, 700)], 180),
    ("IBU-400", "Ibuprofen", "400 mg", "tablet", "Pain and fever", "tablet", "A1", 200, [(300, 250)], 95),
    ("AMX-500", "Amoxicillin", "500 mg", "capsule", "Antibiotics", "capsule", "B2", 300, [(75, 120), (380, 200)], 90),
    ("AZI-250", "Azithromycin", "250 mg", "tablet", "Antibiotics", "tablet", "B2", 60, [(500, 150)], 24),
    ("CEF-1G", "Ceftriaxone", "1 g", "injection", "Antibiotics", "vial", "B4", 50, [(200, 40)], 22),
    ("MET-500", "Metformin", "500 mg", "tablet", "Diabetes", "tablet", "C1", 500, [(260, 600), (540, 600)], 210),
    ("INS-REG", "Insulin, regular", "100 IU/ml", "injection", "Diabetes", "vial", "Fridge 1", 30, [(90, 25)], 6),
    ("AML-5", "Amlodipine", "5 mg", "tablet", "Heart and blood pressure", "tablet", "C3", 200, [(430, 480)], 60),
    ("ATO-20", "Atorvastatin", "20 mg", "tablet", "Heart and blood pressure", "tablet", "C3", 200, [(330, 260)], 30),
    ("SAL-INH", "Salbutamol", "100 mcg/dose", "inhaler", "Respiratory", "inhaler", "D1", 20, [(210, 14)], 14),
    ("ORS-SAC", "Oral rehydration salts", "20.5 g", "other", "Fluids", "sachet", "E1", 100, [(600, 350)], 85),
    ("NS-500", "Sodium chloride 0.9%", "500 ml", "injection", "Fluids", "bag", "E3", 80, [(280, 160)], 48),
    ("HYD-CRM", "Hydrocortisone", "1%", "topical", "Skin", "tube", "F1", 15, [(150, 40)], 11),
    ("CIP-EYE", "Ciprofloxacin", "0.3%", "drops", "Eye and ear", "bottle", "F2", 12, [(1, 10), (190, 20)], 0),
]


class Command(BaseCommand):
    help = "Fill an empty database with sample staff, medicines and stock."

    def add_arguments(self, parser):
        parser.add_argument("--password", required=True, help="Password for all four sample accounts.")

    @transaction.atomic
    def handle(self, *args, **options):
        names = [username for username, *_ in USERS]
        if Medicine.objects.exists() or User.objects.filter(username__in=names).exists():
            raise CommandError("There is data here already, so nothing was added.")

        system = Actor(None, "seed_demo", "system")
        staff = {
            username: create_user(
                system,
                username=username,
                first_name=first,
                last_name=last,
                role=role,
                password=options["password"],
            )
            for username, first, last, role in USERS
        }
        manager, pharmacist = staff["manager"], staff["pharmacist"]
        today, categories = timezone.localdate(), {}

        for code, name, strength, form, group, unit, shelf, reorder, deliveries, issued in MEDICINES:
            if group not in categories:
                categories[group] = create_category(Actor.of(manager), name=group)
            medicine = create_medicine(
                Actor.of(manager),
                code=code, name=name, strength=strength, form=form,
                category=categories[group], unit=unit, location=shelf, reorder_level=reorder,
            )
            for index, (days, quantity) in enumerate(deliveries, start=1):
                ReceiveStock(
                    medicine, user=manager, note="Opening stock",
                    batch_number=f"{code}-{index:02d}",
                    expiry_date=today + timedelta(days=days), quantity=quantity,
                ).execute()
            if issued:
                IssueStock(medicine, user=pharmacist, quantity=issued, note="Outpatient counter").execute()

        # Receiving expired stock is refused, so age one batch to show that state.
        Batch.objects.filter(number="CIP-EYE-01").update(expiry_date=today - timedelta(days=9))

        self.stdout.write(
            f"Added {len(MEDICINES)} medicines and the accounts {', '.join(names)}."
        )

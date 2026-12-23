from django.db import transaction
from rest_framework.authtoken.models import Token

from audit.service import diff, record
from config.exceptions import Conflict

from .models import User
from .roles import Role

TRACKED = ["first_name", "last_name", "email", "role", "is_active"]


@transaction.atomic
def create_user(actor, *, password, **fields):
    user = User(**fields)
    user.set_password(password)
    user.save()
    record(
        actor,
        action="user.created",
        entity=("user", user.pk, user.username),
        summary=f"Created {user.username} as {user.get_role_display()}",
        changes=diff({}, user, TRACKED),
    )
    return user


@transaction.atomic
def update_user(actor, user, *, password=None, **fields):
    # Lock every active administrator so two requests can't each remove the
    # other's last remaining administrator.
    admins = set(
        User.objects.select_for_update()
        .filter(role=Role.ADMIN, is_active=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    user = User.objects.select_for_update().get(pk=user.pk)
    before = {name: getattr(user, name) for name in TRACKED}
    for name, value in fields.items():
        setattr(user, name, value)

    if admins == {user.pk} and (user.role != Role.ADMIN or not user.is_active):
        raise Conflict("This is the only active administrator. Add another one first.")

    if password:
        user.set_password(password)
    user.save()
    if password or not user.is_active:
        Token.objects.filter(user=user).delete()

    changes = diff(before, user, TRACKED)
    if password:
        changes["password"] = {"from": "hidden", "to": "changed"}
    if changes:
        record(
            actor,
            action="user.updated",
            entity=("user", user.pk, user.username),
            summary=f"Updated {user.username}",
            changes=changes,
        )
    return user

from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.db import models

from .roles import ROLE_CAPABILITIES, Role


class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra):
        extra.setdefault("role", Role.ADMIN)
        return super().create_superuser(username, email, password, **extra)


class User(AbstractUser):
    """A staff account. What it may do depends only on its role."""

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.AUDITOR)

    objects = UserManager()

    class Meta:
        ordering = ["username"]

    @property
    def capabilities(self):
        return ROLE_CAPABILITIES.get(self.role, frozenset())

    def can(self, capability):
        return self.is_active and capability in self.capabilities

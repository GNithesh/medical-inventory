from django.urls import include, path
from rest_framework.routers import DefaultRouter

from accounts.views import LoginView, LogoutView, MeView, PasswordView, TokenView, UserViewSet
from audit.views import AuditEventView
from config.views import HealthView
from frontend.views import app
from inventory.views import CategoryViewSet, MedicineViewSet, MovementViewSet, SummaryView

router = DefaultRouter()
router.include_root_view = False
router.register("categories", CategoryViewSet)
router.register("medicines", MedicineViewSet, basename="medicine")
router.register("movements", MovementViewSet, basename="movement")
router.register("users", UserViewSet)

api = [
    path("auth/login/", LoginView.as_view(), name="login"),
    path("auth/logout/", LogoutView.as_view(), name="logout"),
    path("auth/token/", TokenView.as_view(), name="token"),
    path("auth/me/", MeView.as_view(), name="me"),
    path("auth/password/", PasswordView.as_view(), name="password"),
    path("summary/", SummaryView.as_view(), name="summary"),
    path("audit/", AuditEventView.as_view(), name="audit"),
    path("health/", HealthView.as_view(), name="health"),
    path("", include(router.urls)),
]

urlpatterns = [path("api/", include(api)), path("", app, name="app")]

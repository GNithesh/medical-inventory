from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework import mixins, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from audit.service import Actor, record

from .models import User
from .roles import Capability
from .serializers import (
    CredentialsSerializer,
    MeSerializer,
    PasswordChangeSerializer,
    UserSerializer,
    check_password_strength,
)
from .services import create_user, update_user


class CredentialsView(APIView):
    """Shared username and password check for both ways of signing in."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def check(self, request):
        form = CredentialsSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        user = authenticate(request, **form.validated_data)
        if user is None:
            name = form.validated_data["username"]
            record(
                Actor.anonymous(request, name),
                action="auth.login_failed",
                summary=f"Failed sign-in for {name}",
            )
            raise ValidationError({"detail": "That username and password don't match."})
        return user


@method_decorator(csrf_protect, name="dispatch")
class LoginView(CredentialsView):
    """Start a browser session."""

    def post(self, request):
        user = self.check(request)
        login(request._request, user)
        record(Actor.of(user, request), action="auth.login", summary="Signed in")
        return Response(MeSerializer(user).data)


class TokenView(CredentialsView):
    """Issue a token for API clients that don't use cookies."""

    def post(self, request):
        user = self.check(request)
        token, _ = Token.objects.get_or_create(user=user)
        record(Actor.of(user, request), action="auth.token_issued", summary="Requested an API token")
        return Response({"token": token.key})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        record(Actor.from_request(request), action="auth.logout", summary="Signed out")
        logout(request._request)
        return Response(status=204)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(MeSerializer(request.user).data)


class PasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        form = PasswordChangeSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        user = request.user
        if not user.check_password(form.validated_data["current_password"]):
            raise ValidationError({"current_password": ["That isn't your current password."]})
        check_password_strength(form.validated_data["password"], user)
        user = update_user(
            Actor.from_request(request), user, password=form.validated_data["password"]
        )
        update_session_auth_hash(request._request, user)
        return Response(status=204)


class UserViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Accounts are deactivated, never deleted, so old records keep their owner."""

    queryset = User.objects.all()
    serializer_class = UserSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]
    capabilities = dict.fromkeys(
        ["list", "retrieve", "create", "partial_update"], Capability.MANAGE_USERS
    )

    def perform_create(self, serializer):
        serializer.instance = create_user(
            Actor.from_request(self.request), **serializer.validated_data
        )

    def perform_update(self, serializer):
        serializer.instance = update_user(
            Actor.from_request(self.request), serializer.instance, **serializer.validated_data
        )

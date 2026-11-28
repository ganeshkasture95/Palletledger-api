from django.contrib.auth import authenticate
from django.contrib.auth.models import update_last_login
from rest_framework import mixins, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from config.exceptions import DomainError

from . import services
from .models import User
from .permissions import IsAdmin
from .serializers import (
    LoginSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)

def invalid_credentials() -> DomainError:
    return DomainError("INVALID_CREDENTIALS", "Invalid username or password.")


class LoginView(APIView):
    permission_classes = [AllowAny]
    # No authentication here: a stale token header must not block someone from logging in.
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        # authenticate() returns None for a wrong password, an unknown user AND an inactive
        # user, so all three get the same answer (no hint about which usernames exist).
        user = authenticate(
            request,
            username=data.validated_data["username"],
            password=data.validated_data["password"],
        )
        if user is None:
            raise invalid_credentials()
        token, _ = Token.objects.get_or_create(user=user)
        update_last_login(None, user)
        return Response({"token": token.key, "user": UserSerializer(user).data})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(key=getattr(request.auth, "key", None)).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class UserViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Admin-only user management. No DELETE: removing access = deactivating."""

    permission_classes = [IsAdmin]
    queryset = User.objects.order_by("username")
    serializer_class = UserSerializer
    http_method_names = ["get", "post", "patch", "head", "options"]

    def create(self, request, *args, **kwargs):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        target = self.get_object()
        changes = UserUpdateSerializer(data=request.data)
        changes.is_valid(raise_exception=True)
        user = services.update_user(actor=request.user, target=target, **changes.validated_data)
        return Response(UserSerializer(user).data)

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        target = self.get_object()
        serializer = SetPasswordSerializer(data=request.data, context={"target": target})
        serializer.is_valid(raise_exception=True)
        services.set_user_password(target=target, password=serializer.validated_data["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)

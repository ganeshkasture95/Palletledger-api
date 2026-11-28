from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework import serializers

from config.exceptions import DomainError

from .models import User, normalize_username
from .services import ASSIGNABLE_ROLES

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,30}$"


def username_taken_error(username: str) -> DomainError:
    return DomainError(
        "USERNAME_TAKEN",
        f'The username "{username}" is already taken.',
        fields={"username": ["This username is already taken."]},
    )


def check_password_policy(password: str, user: User) -> None:
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError({"password": list(exc.messages)})


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username", "role", "is_active", "last_login", "date_joined")
        read_only_fields = fields


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=256, trim_whitespace=False, write_only=True)


class UserCreateSerializer(serializers.Serializer):
    username = serializers.RegexField(
        USERNAME_PATTERN,
        error_messages={"invalid": "Use 3-30 characters: letters, numbers, dot, dash or underscore."},
    )
    role = serializers.ChoiceField(choices=[(r.value, r.label) for r in ASSIGNABLE_ROLES])
    password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate_username(self, value):
        value = normalize_username(value)
        if User.objects.filter(username=value).exists():
            raise username_taken_error(value)
        return value

    def validate(self, attrs):
        check_password_policy(attrs["password"], User(username=attrs["username"], role=attrs["role"]))
        return attrs

    def create(self, validated_data):
        try:
            return User.objects.create_user(
                username=validated_data["username"],
                password=validated_data["password"],
                role=validated_data["role"],
            )
        except IntegrityError:  # lost a race with an identical create
            raise username_taken_error(validated_data["username"])


class UserUpdateSerializer(serializers.Serializer):
    # Any valid role is accepted here; the service decides what is allowed (ADMIN -> INVALID_ROLE).
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide a role or is_active to change.")
        return attrs


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(trim_whitespace=False, write_only=True)

    def validate_password(self, value):
        check_password_policy(value, self.context["target"])
        return value

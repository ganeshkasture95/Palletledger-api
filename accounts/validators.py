"""Password rules from the brief: 12-128 characters, no whitespace (min length is Django's own validator)."""

from django.core.exceptions import ValidationError

MAX_PASSWORD_LENGTH = 128


class MaximumLengthValidator:
    def __init__(self, max_length: int = MAX_PASSWORD_LENGTH):
        self.max_length = max_length

    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(
                f"This password is too long. It must contain at most {self.max_length} characters.",
                code="password_too_long",
            )

    def get_help_text(self):
        return f"Your password must contain at most {self.max_length} characters."


class NoWhitespaceValidator:
    def validate(self, password, user=None):
        if any(ch.isspace() for ch in password):
            raise ValidationError("Passwords can't contain spaces or other whitespace.", code="password_has_whitespace")

    def get_help_text(self):
        return "Your password can't contain spaces."

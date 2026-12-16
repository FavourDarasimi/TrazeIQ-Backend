from django.core.exceptions import ValidationError as DjangoValidationError

from rest_framework import serializers

from .validators import validate_new_password, validate_username


def validate_email_lower(value: str) -> str:
    return (value or "").strip().lower()


class RequestOTPSerializer(serializers.Serializer):
    """Step 1 of signup: ask for a code at an unused address."""

    email = serializers.EmailField()

    def validate_email(self, value):
        return validate_email_lower(value)


class VerifyOTPSerializer(serializers.Serializer):
    """Step 2 of signup: prove ownership of the address with the emailed code."""

    email = serializers.CharField(required=False, allow_blank=True)
    identifier = serializers.CharField(required=False, allow_blank=True)
    otp = serializers.CharField(max_length=6, min_length=6)

    def validate(self, attrs):
        raw = (attrs.get("email") or attrs.get("identifier") or "").strip().lower()
        if not raw:
            raise serializers.ValidationError({"email": ["An email or identifier is required."]})
        from .services import resolve_account_email
        email = resolve_account_email(raw) if "@" not in raw else raw
        attrs["email"] = validate_email_lower(email)
        return attrs


class CompleteRegistrationSerializer(serializers.Serializer):
    """Step 3 of signup: choose the password and finish creating the account.

    The registration_token was returned by verify-otp; it is single-use.
    """

    registration_token = serializers.CharField()
    username = serializers.CharField(min_length=3, max_length=30)
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate_username(self, value):
        value = (value or "").strip().lower()
        try:
            validate_username(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        return value

    def validate_password(self, value):
        if len(value) < 8:
            raise serializers.ValidationError(
                "Password must be at least 8 characters."
            )
        return validate_new_password(value)

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."}
            )
        return attrs


class UserOutputSerializer(serializers.Serializer):
    """Read-only shape of a user for response bodies."""

    email = serializers.EmailField(read_only=True)
    username = serializers.CharField(read_only=True)
    name = serializers.SerializerMethodField()
    email_verified = serializers.BooleanField(read_only=True)
    auth_provider = serializers.CharField(read_only=True)
    # Drives the staff-gated Platform admin UI. Harmless to expose: it reveals
    # no capability by itself — /api/v1/admin/* re-checks is_staff server-side.
    is_staff = serializers.BooleanField(read_only=True)

    def get_name(self, obj) -> str:
        return obj.username or obj.first_name or obj.email.split("@")[0]


class DetailResponseSerializer(serializers.Serializer):
    """Generic message body: ``{"detail": "<message>"}``."""

    detail = serializers.CharField()


class AuthSessionSerializer(serializers.Serializer):
    """Signed-in response. The JWT access + refresh tokens are set as httpOnly
    cookies, never returned in this body."""

    user = UserOutputSerializer()


class LoginSerializer(serializers.Serializer):
    """Email address or username plus password — resolved server-side."""

    identifier = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def validate_identifier(self, value):
        return (value or "").strip().lower()


class GoogleAuthSerializer(serializers.Serializer):
    email = serializers.EmailField()
    name = serializers.CharField(required=False, allow_blank=True, default="")
    id_token = serializers.CharField(
        required=False, allow_blank=True, write_only=True, default=""
    )

    def validate_email(self, value):
        return validate_email_lower(value)


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.CharField(required=False, allow_blank=True)
    identifier = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        raw = (attrs.get("email") or attrs.get("identifier") or "").strip().lower()
        if not raw:
            raise serializers.ValidationError({"email": ["An email or identifier is required."]})
        from .services import resolve_account_email
        email = resolve_account_email(raw) if "@" not in raw else raw
        attrs["email"] = validate_email_lower(email)
        return attrs


class ResetPasswordSerializer(serializers.Serializer):
    email = serializers.CharField(required=False, allow_blank=True)
    identifier = serializers.CharField(required=False, allow_blank=True)
    otp = serializers.CharField(max_length=6, min_length=6, required=False)
    reset_token = serializers.CharField(required=False, allow_blank=True)
    new_password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(required=False, write_only=True, allow_blank=True)

    def validate(self, attrs):
        raw = (attrs.get("email") or attrs.get("identifier") or "").strip().lower()
        if not raw:
            raise serializers.ValidationError({"email": ["An email or identifier is required."]})
        from .services import resolve_account_email
        email = resolve_account_email(raw) if "@" not in raw else raw
        attrs["email"] = validate_email_lower(email)
        code = attrs.get("otp") or attrs.get("reset_token")
        if not code or len(code) != 6:
            raise serializers.ValidationError({"otp": ["A 6-digit verification code or reset_token is required."]})
        attrs["otp"] = code
        attrs["new_password"] = validate_new_password(attrs["new_password"])

        confirm = attrs.get("confirm_password")
        if confirm and confirm != attrs["new_password"]:
            raise serializers.ValidationError({"confirm_password": ["Passwords do not match."]})
        return attrs

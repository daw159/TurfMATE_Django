"""Store user accounts and help create them."""

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models


class UserManager(BaseUserManager):
    """Create user and admin accounts that sign in with an email address."""
    @classmethod
    def normalize_email(cls, email):
        """Remove spaces at the ends of the email and make all letters small."""
        return super().normalize_email(email).strip().lower()

    def create_user(self, email, password=None, **fields):
        """Create a user account with the email and password."""
        if not email or not email.strip():
            raise ValueError("An email address is required.")
        user = self.model(email=self.normalize_email(email), **fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **fields):
        """Create an admin account with full access."""
        for field in ("is_staff", "is_superuser"):
            if fields.setdefault(field, True) is not True:
                raise ValueError(f"{field} must be True for a superuser.")
        fields.setdefault("role", User.Role.SUPER_ADMIN)
        return self.create_user(email, password, **fields)


class User(AbstractUser):
    """Store the user's name, email, phone number, and role."""
    class Role(models.TextChoices):
        """List the roles a user can have."""
        CUSTOMER = "customer", "Customer"
        OWNER = "owner", "Owner"
        STAFF = "staff", "Staff"
        SUPER_ADMIN = "super_admin", "Super Admin"

    username = None
    first_name = None
    last_name = None
    name = models.CharField(max_length=100)
    email = models.EmailField(unique=True, db_collation="utf8mb4_0900_as_ci")
    phone = models.CharField(max_length=30, blank=True)
    role = models.CharField(max_length=16, choices=Role, default=Role.CUSTOMER)
    must_change_password = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]
    objects = UserManager()

    class Meta:
        """Limit each user to one of the allowed roles."""
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=["customer", "owner", "staff", "super_admin"]),
                name="user_role_valid",
            )
        ]

    def save(self, *args, **kwargs):
        """Put the email in its usual form before saving the account."""
        self.email = UserManager.normalize_email(self.email)
        super().save(*args, **kwargs)

    def get_full_name(self):
        """Return the user's saved name."""
        return self.name

    def get_short_name(self):
        """Use the saved name when a short name is needed."""
        return self.name

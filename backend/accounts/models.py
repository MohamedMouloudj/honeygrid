from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Custom user model from day one.

    It adds nothing yet, but changing AUTH_USER_MODEL after the first migration
    is painful, so we start with our own class.
    """

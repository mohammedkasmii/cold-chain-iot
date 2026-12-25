"""Slow down password guessing on the login page and the admin: 10 failures, then 15 minutes of waiting.

Counted per user name, in Django's cache: with several web processes and the default in-memory cache,
each process counts on its own.
"""

import hashlib

from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.core.cache import cache
from django.dispatch import receiver

MAX_FAILURES = 10
WAIT_SECONDS = 15 * 60


def key(username):
    return "login-failures-" + hashlib.sha256(str(username).lower().encode()).hexdigest()


class LoginLimitBackend(ModelBackend):
    """Django's usual backend, which refuses even the right password while the user name is blocked."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is not None and cache.get(key(username), 0) >= MAX_FAILURES:
            return None
        return super().authenticate(request, username=username, password=password, **kwargs)


@receiver(user_login_failed)
def count_failure(sender, credentials, **kwargs):
    name = key(credentials.get("username", ""))
    if not cache.add(name, 1, timeout=WAIT_SECONDS):
        try:
            cache.incr(name)
        except ValueError:  # expired just now
            cache.add(name, 1, timeout=WAIT_SECONDS)


@receiver(user_logged_in)
def reset(sender, user, **kwargs):
    cache.delete(key(user.get_username()))

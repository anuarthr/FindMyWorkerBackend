"""
Limits that count by account: how many times something can be tried with one email.

The throttles of rest_framework count by session or by address. These count by the email that
was typed, wherever the request comes from and whether or not the account exists, so the
answer does not tell which emails have one.

The counters live in a cache of their own ('account_limits' in the settings). The emails are
never written there, only a hash.
"""
import time
from contextlib import contextmanager
from threading import Lock

from django.core.cache import caches
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import Throttled


class AccountLimit:
    """At most ``times`` uses of one account in any ``seconds``, whoever makes them."""

    timer = time.time

    def __init__(self, name, times, seconds):
        self.name = name
        self.times = times
        self.seconds = seconds
        # Reading a counter and writing it back is one step. The lock covers one process, like
        # the cache in memory, and production has only one.
        self._lock = Lock()

    def take(self, email):
        """Note one use and return its moment, or raise Throttled when there are none left."""
        key, now = self._key(email), self.timer()
        with self._lock:
            uses = [moment for moment in self._cache.get(key, []) if moment > now - self.seconds]
            if len(uses) >= self.times:
                raise Throttled(wait=uses[0] + self.seconds - now)
            self._cache.set(key, [*uses, now], self.seconds)
        return now

    def give_back(self, email, moment):
        """Forget the use that take() noted at that moment, and no other."""
        key = self._key(email)
        with self._lock:
            uses = self._cache.get(key, [])
            if moment in uses:
                uses.remove(moment)
                self._cache.set(key, uses, self.seconds)

    def clear(self, email):
        """Forget every use of the account."""
        with self._lock:
            self._cache.delete(self._key(email))

    @contextmanager
    def counting(self, email, failure):
        """
        Run the block and count it only if it raises ``failure``.

        The use is noted before the block and given back after it. Noting it at the end would
        let through every attempt that arrives while the first ones are being checked.
        """
        moment = self.take(email)
        failed = False
        try:
            yield
        except failure:
            failed = True
            raise
        finally:
            if not failed:
                self.give_back(email, moment)

    def _key(self, email):
        # upper() and not lower(): it is how the database compares emails, and it joins letters
        # that lower() keeps apart, such as the dotless «ı» and the «i». Every way of typing the
        # email of one account has to reach the same counter.
        digest = salted_hmac('users.account_limits', email.upper(), algorithm='sha256').hexdigest()
        return f'{self.name}:{digest}'

    @property
    def _cache(self):
        return caches['account_limits']


# Wrong passwords. The free server falls asleep after 15 minutes without visits and forgets the
# counters, so a longer wait would promise something that it does not keep.
login_failures = AccountLimit('login-failures', times=5, seconds=15 * 60)

# Links to choose another password: each request sends an email to that address.
password_reset_requests = AccountLimit('password-reset', times=3, seconds=60 * 60)

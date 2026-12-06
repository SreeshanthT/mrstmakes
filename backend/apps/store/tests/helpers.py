"""Test helpers for store customer accounts (#337)."""
import datetime
import secrets

from django.utils import timezone

from apps.store import accounts
from apps.store.models import StoreAccount, StoreSession


def sign_in(client, email="anu@example.com", method="code") -> StoreAccount:
    """An account for `email` (made if missing) and a session cookie on the test client, as a real sign-in sets."""
    account, _ = StoreAccount.objects.get_or_create(email=email, defaults={"verified_at": timezone.now()})
    key = secrets.token_urlsafe(32)
    StoreSession.objects.create(account=account, key_hash=accounts._key_hash(key), method=method,
                                expires_at=timezone.now() + datetime.timedelta(days=1))
    client.cookies[accounts.COOKIE] = key
    return account

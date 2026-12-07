"""Store customer accounts (docs/04 "Customer accounts", docs/06 "/store/account/"; #337).

A customer signs in with a 6-digit code emailed to them, or with a password. The first code sign-in creates the
account (its email is then verified) and links the earlier website customers with that email, so their orders show.
A signed-in browser holds a random key in an HttpOnly cookie; the table keeps its SHA-256. Accounts are never staff
users: the account views read only this cookie, and staff views never read it."""
import datetime
import hashlib
import hmac
import logging
import secrets

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission

from apps.core.exceptions import DomainError

from .models import StoreAccount, StoreAddress, StoreLoginCode, StoreSession

log = logging.getLogger(__name__)

COOKIE = "msm_account"
COOKIE_PATH = "/api/v1/store/"
SESSION_DAYS = 30
CODE_MINUTES = 10
CODE_TRIES = 5
CODES_PER_HOUR = 5
CODES_PER_DAY = 20  # with 5 tries each: at most 100 guesses a day at one email's 1,000,000 codes
MAX_ADDRESSES = 10
_dummy = []


def _dummy_hash() -> str:
    """A real hash to check against when there is no account, so an unknown email takes as long as a wrong
    password (made once, on first use)."""
    if not _dummy:
        _dummy.append(make_password(secrets.token_urlsafe(16)))
    return _dummy[0]


def _invalid(fields: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", fields, status_code=400)


def clean_email(value) -> str:
    return str(value or "").strip().lower()


def _code_hash(email: str, code: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


# ---- the session cookie ----------------------------------------------------------------------------------------

class StoreAccountAuthentication(BaseAuthentication):
    """The account behind the `msm_account` cookie, or nobody. Only on store views: never the staff token."""

    def authenticate(self, request):
        key = request.COOKIES.get(COOKIE)
        if not key or len(key) > 100:
            return None
        session = (StoreSession.objects.select_related("account")
                   .filter(key_hash=_key_hash(key), expires_at__gt=timezone.now(), account__active=True).first())
        if session is None:
            return None
        return session.account, session


class SignedInAccount(BasePermission):
    """A store view for a signed-in customer (`public_store` too, as every store view sets). Signed out: 401
    `sign_in_required`."""

    def has_permission(self, request, view):
        if getattr(view, "public_store", False) is not True:
            return False
        if not isinstance(request.user, StoreAccount):
            raise DomainError("sign_in_required", "Please sign in to continue.", {}, status_code=401)
        return True


def start_session(response, account: StoreAccount, method: str) -> None:
    """Sign this browser in: a new session row and its cookie on `response`."""
    key = secrets.token_urlsafe(32)
    StoreSession.objects.filter(account=account, expires_at__lte=timezone.now()).delete()
    StoreSession.objects.create(account=account, key_hash=_key_hash(key), method=method,
                                expires_at=timezone.now() + datetime.timedelta(days=SESSION_DAYS))
    StoreAccount.objects.filter(pk=account.pk).update(last_login_at=timezone.now())
    response.set_cookie(COOKIE, key, max_age=SESSION_DAYS * 86400, path=COOKIE_PATH, httponly=True,
                        samesite="Lax", secure=not settings.DEBUG)


def end_session(request, response) -> None:
    key = request.COOKIES.get(COOKIE)
    if key:
        StoreSession.objects.filter(key_hash=_key_hash(key)).delete()
    response.delete_cookie(COOKIE, path=COOKIE_PATH, samesite="Lax")


# ---- sign-in by code -------------------------------------------------------------------------------------------

def send_code(email: str) -> None:
    """Email a fresh 6-digit code (the older ones for this email stop working). At most CODES_PER_HOUR an hour per
    email (429 too_many_codes). Answers the same whether or not an account exists."""
    from django.core.mail import EmailMultiAlternatives
    from django.template.loader import render_to_string

    email = clean_email(email)
    now = timezone.now()
    recent = StoreLoginCode.objects.filter(email=email, created_at__gt=now - datetime.timedelta(days=1))
    if recent.filter(created_at__gt=now - datetime.timedelta(hours=1)).count() >= CODES_PER_HOUR \
            or recent.count() >= CODES_PER_DAY:
        raise DomainError("too_many_codes", "Too many codes asked for; try again later.", {}, status_code=429)
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        StoreLoginCode.objects.filter(created_at__lt=now - datetime.timedelta(days=2)).delete()  # past the daily cap
        StoreLoginCode.objects.filter(email=email, used_at__isnull=True).update(used_at=now)
        StoreLoginCode.objects.create(email=email, code_hash=_code_hash(email, code),
                                      expires_at=now + datetime.timedelta(minutes=CODE_MINUTES))
    context = {"code": code, "minutes": CODE_MINUTES}
    message = EmailMultiAlternatives(f"{code} is your Mr. ST Makes sign-in code",
                                     render_to_string("store/email/sign_in_code.txt", context), to=[email])
    message.attach_alternative(render_to_string("store/email/sign_in_code.html", context), "text/html")
    try:
        message.send()
    except Exception as exc:  # noqa: BLE001 - SMTP, network: the customer asks again
        log.warning("The sign-in code could not be sent (%s)", type(exc).__name__)
        raise DomainError("email_failed", "We could not send the email just now; please try again.", {},
                          status_code=503) from None


def verify_code(email: str, code: str) -> StoreAccount:
    """The account for a right code (made on its first sign-in). A wrong code counts a try (5, then the code is
    dead); an expired, used or unknown one is 400 `bad_code`."""
    email = clean_email(email)
    code = "".join(str(code or "").split())
    now = timezone.now()
    with transaction.atomic():
        row = (StoreLoginCode.objects.select_for_update()
               .filter(email=email, used_at__isnull=True, expires_at__gt=now).order_by("-id").first())
        ok = row is not None and row.tries < CODE_TRIES and hmac.compare_digest(row.code_hash, _code_hash(email, code))
        if row is not None:
            if ok:
                row.used_at = now  # under the lock: a second request with the same code finds it used
            else:
                row.tries += 1
                if row.tries >= CODE_TRIES:
                    row.used_at = now
            row.save(update_fields=["tries", "used_at"])
    if not ok:
        raise DomainError("bad_code", "That code is wrong or has expired. Ask for a new one.",
                          {"code": ["Wrong or expired code."]}, status_code=400)
    try:
        with transaction.atomic():
            account, created = StoreAccount.objects.get_or_create(email=email, defaults={"verified_at": now})
            if created:
                _link_earlier_customers(account)
    except IntegrityError:  # made at the same moment by another sign-in
        account = StoreAccount.objects.get(email=email)
    if not account.active:
        raise DomainError("account_closed", "This account is closed. Please contact us.", {}, status_code=403)
    return account


def _link_earlier_customers(account: StoreAccount) -> None:
    """The website customers who ordered with this (now verified) email before the account existed are its own."""
    from apps.sales.models import Customer

    Customer.objects.filter(email__iexact=account.email, store_account__isnull=True,
                            source_channel__code="website").update(store_account=account)


# ---- passwords -------------------------------------------------------------------------------------------------

def login(email: str, password: str) -> StoreAccount:
    """The account for a right email and password; else 400 `bad_credentials`, the same for an unknown email."""
    account = StoreAccount.objects.filter(email=clean_email(email), active=True).first()
    stored = account.password if account and account.password else _dummy_hash()
    if not check_password(str(password or ""), stored) or account is None or not account.password:
        raise DomainError("bad_credentials", "Wrong email or password.", {}, status_code=400)
    return account


def set_password(account: StoreAccount, session: StoreSession, *, new_password, current_password="") -> None:
    """Set or change the password. The current one is needed, unless there is none yet or this browser signed in by
    a code (a forgotten password). The account's other sessions end."""
    if account.password and session.method != StoreSession.Method.CODE \
            and not check_password(str(current_password or ""), account.password):
        raise _invalid({"current_password": ["Wrong password."]})
    try:
        validate_password(str(new_password or ""))
    except ValidationError as exc:
        raise _invalid({"new_password": list(exc.messages)}) from None
    account.password = make_password(str(new_password))
    account.save(update_fields=["password", "updated_at"])
    StoreSession.objects.filter(account=account).exclude(pk=session.pk).delete()


# ---- profile and address book ----------------------------------------------------------------------------------

def update_profile(account: StoreAccount, *, name=None, phone=None) -> StoreAccount:
    fields = []
    if name is not None:
        account.name = " ".join(str(name).split())[:120]
        fields.append("name")
    if phone is not None:
        account.phone = phone
        fields.append("phone")
    if fields:
        account.save(update_fields=[*fields, "updated_at"])
    return account


def _own_address(account, address_id) -> StoreAddress:
    address = StoreAddress.objects.filter(account=account, pk=address_id).first()
    if address is None:
        raise NotFound("Address not found.")
    return address


@transaction.atomic
def save_address(account: StoreAccount, values: dict, *, address_id=None, make_default=None) -> StoreAddress:
    """Add (address_id None) or change an address. The first one is the default; making another the default
    moves it."""
    StoreAccount.objects.select_for_update().filter(pk=account.pk).first()  # one change to the book at a time
    if address_id is None:
        if StoreAddress.objects.filter(account=account).count() >= MAX_ADDRESSES:
            raise _invalid({"address": [f"At most {MAX_ADDRESSES} addresses; remove one first."]})
        address = StoreAddress(account=account)
        make_default = make_default or not StoreAddress.objects.filter(account=account).exists()
    else:
        address = _own_address(account, address_id)
    for field, value in values.items():
        setattr(address, field, value)
    if make_default:
        StoreAddress.objects.filter(account=account, is_default=True).exclude(pk=address.pk) \
            .update(is_default=False)
        address.is_default = True
    address.save()
    return address


@transaction.atomic
def remove_address(account: StoreAccount, address_id) -> None:
    StoreAccount.objects.select_for_update().filter(pk=account.pk).first()
    address = _own_address(account, address_id)
    was_default = address.is_default
    address.delete()
    if was_default:
        nxt = StoreAddress.objects.filter(account=account).order_by("id").first()
        if nxt:
            nxt.is_default = True
            nxt.save(update_fields=["is_default", "updated_at"])


def remember_address(account: StoreAccount, *, name, phone, address: dict) -> None:
    """A ship-to used at checkout goes into the address book, unless it is already there or the book is full."""
    values = {"name": name, "phone": phone, "line1": address["line1"], "line2": address.get("line2", ""),
              "city": address["city"], "state": address["state"], "pincode": address["pincode"]}
    StoreAccount.objects.select_for_update().filter(pk=account.pk).first()  # the count and the add together
    if StoreAddress.objects.filter(account=account, **values).exists():
        return
    if StoreAddress.objects.filter(account=account).count() >= MAX_ADDRESSES:
        return
    save_address(account, values)


def address_json(address: StoreAddress) -> dict:
    """As a customer's address_json (docs/05 "customer"): only the lines filled in."""
    out = {"line1": address.line1, "city": address.city, "state": address.state, "pincode": address.pincode}
    if address.line2:
        out["line2"] = address.line2
    return out


# ---- orders ----------------------------------------------------------------------------------------------------

def account_orders(account: StoreAccount) -> list[dict]:
    """The account's website orders, newest first (at most 50): items, status, payment and tracking."""
    from django.db.models import Prefetch

    from apps.fulfilment.models import Shipment
    from apps.sales.models import SalesOrder

    from .services import WEBSITE

    orders = (SalesOrder.objects.filter(customer__store_account=account, channel__code=WEBSITE)
              .order_by("-placed_at", "-id")
              .prefetch_related("items__product", Prefetch("shipments", queryset=Shipment.objects.order_by("id")))
              [:50])
    return [{"order_no": o.order_no, "public_token": o.public_token, "placed_at": o.placed_at, "status": o.status,
             "payment_status": o.payment_status, "payment_mode": o.payment_mode or "razorpay", "total": o.total,
             "items": [{"name": i.product.name, "qty": i.qty} for i in o.items.all()],
             "shipments": [{"carrier": s.carrier, "awb": s.awb, "status": s.status, "shipped_at": s.shipped_at}
                           for s in o.shipments.all()]}
            for o in orders]

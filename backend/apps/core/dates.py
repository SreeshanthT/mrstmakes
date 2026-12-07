"""Day parameters of the reports and the audit log: strictly YYYY-MM-DD, within a sane range, as a 400 otherwise."""
import datetime
import re

from .exceptions import DomainError

FIRST_DAY, LAST_DAY = datetime.date(2000, 1, 1), datetime.date(2999, 12, 31)
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _invalid(name, message):
    return DomainError("validation_error", "Some inputs are not valid", {name: [message]}, status_code=400)


def parse_day(params, name, default=None) -> datetime.date | None:
    """The day in query parameter `name`, or `default` when it is missing or blank."""
    value = (params.get(name) or "").strip()
    if not value:
        return default
    if not _DAY.match(value):
        raise _invalid(name, "Use YYYY-MM-DD.")
    try:
        day = datetime.date.fromisoformat(value)
    except ValueError:
        raise _invalid(name, "Use YYYY-MM-DD.") from None
    if not FIRST_DAY <= day <= LAST_DAY:
        raise _invalid(name, "Out of range.")
    return day


def check_order(date_from, date_to) -> None:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise _invalid("from", "After 'to'.")

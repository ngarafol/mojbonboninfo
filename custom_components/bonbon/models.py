"""Data model and portal payload parsing.

Deliberately free of Home Assistant imports: this is the part that breaks when
bonbon redeploys the portal, so it stays small and unit-testable with plain
pytest.

Payload shapes come from the portal's own bundle (prfl/main.bundle.js):

    POST /msisdn_data/list-all   -> {"status": {...}, "data": [ {number}, ... ]}
    POST /profile/status         -> {"status": {...}, "packages": [...], "spending_hrk": ...}
    POST /package/list-all2      -> {"status": {...}, "can_activate": {...}, "packages": [...]}

The per-number endpoints answer HTTP 200 with `status.success == 0` and a
Croatian explanation when the portal cannot manage a number (expired, not
registered, ...). That is not an integration failure: the number is still
listed, it just has no balance or packages to show.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

_NEVER = 2147483647  # the portal's "no expiry" epoch
_NO_VALUE = ("nije dostupno", "n/a", "-")

_UNIT_ALIASES = {
    "gb": "GB",
    "gigabajt": "GB",
    "mb": "MB",
    "min": "min",
    "minuta": "min",
    "minutes": "min",
    "sms": "SMS",
    "kom": "SMS",
}


class PayloadError(ValueError):
    """Raised when the portal answers with something we do not understand."""


@dataclass(slots=True)
class Package:
    """One active package (internet, minutes, SMS, ...)."""

    name: str
    remaining: float | None = None
    total: float | None = None
    unit: str | None = None
    expires: date | None = None
    auto_renew: bool | None = None
    percentage: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialise for entity attributes."""
        return {
            "name": self.name,
            "remaining": self.remaining,
            "total": self.total,
            "unit": self.unit,
            "expires": self.expires.isoformat() if self.expires else None,
            "auto_renew": self.auto_renew,
            "percentage": self.percentage,
        }


@dataclass(slots=True)
class PhoneNumber:
    """One phone number and its current state."""

    msisdn: str
    label: str | None = None
    balance: float | None = None
    spending: float | None = None
    currency: str = "EUR"
    valid_until: date | None = None
    packages: list[Package] = field(default_factory=list)
    postpaid: bool = False
    portal_message: str | None = None

    @property
    def slug(self) -> str:
        """Stable, readable identifier used in entity ids."""
        return re.sub(r"\D", "", self.msisdn) or self.msisdn

    @property
    def details_available(self) -> bool:
        """True when the portal returned balance/packages for this number."""
        return self.portal_message is None

    def as_dict(self) -> dict[str, Any]:
        """Serialise for entity attributes and the card."""
        return {
            "msisdn": self.msisdn,
            "label": self.label,
            "balance": self.balance,
            "spending": self.spending,
            "currency": self.currency,
            "valid_until": self.valid_until.isoformat() if self.valid_until else None,
            "packages": [package.as_dict() for package in self.packages],
            "postpaid": self.postpaid,
            "portal_message": self.portal_message,
        }


@dataclass(slots=True)
class NumberDetails:
    """What the portal answered for one number's balance and packages."""

    profile: dict[str, Any] | None = None
    packages: dict[str, Any] | None = None
    message: str | None = None


@dataclass(slots=True)
class Account:
    """All numbers behind one login."""

    numbers: list[PhoneNumber]
    refreshed_at: datetime


def account_from_api(
    numbers_payload: Any,
    details: dict[str, NumberDetails],
    *,
    refreshed_at: datetime,
) -> Account:
    """Merge /msisdn_data/list-all with the per-number detail answers."""
    items = _items(numbers_payload)
    if not items:
        raise PayloadError("no numbers in /msisdn_data/list-all")

    account = Account(numbers=[], refreshed_at=refreshed_at)
    for item in items:  # noqa: PLR1702
        number = _parse_number(item)
        if number is None:
            continue
        detail = details.get(number.msisdn) or details.get(number.slug)
        if detail is not None:
            try:
                _merge_details(number, detail)
            except (AttributeError, TypeError, ValueError) as err:
                raise PayloadError(
                    f"cannot read details for {number.msisdn}: {err}"
                ) from err
        account.numbers.append(number)
    if not account.numbers:
        raise PayloadError("no parsable numbers in /msisdn_data/list-all")
    return account


def _items(payload: Any) -> list[dict[str, Any]]:
    """Return the list of number dicts from the response envelope."""
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
    return []


def _parse_number(item: dict[str, Any]) -> PhoneNumber | None:
    """Parse one entry of /msisdn_data/list-all."""
    msisdn = _str(item.get("msisdn")) or _str(item.get("number"))
    if not msisdn:
        return None

    postpaid = _str(item.get("postpaid_flag")) in ("1", "true")
    extra = item.get("extra") if isinstance(item.get("extra"), dict) else {}
    number = PhoneNumber(
        msisdn=_clean_msisdn(msisdn),
        label=_str(item.get("number_nickname")) or _str(item.get("display_text")),
        spending=_as_float(item.get("spending_hrk")),
        valid_until=_expiry_date(item),
        postpaid=postpaid,
    )
    if isinstance(extra.get("expirationDate"), str):
        number.valid_until = _as_date(extra["expirationDate"]) or number.valid_until
    return number


def _expiry_date(item: dict[str, Any]) -> date | None:
    """Expiry from sim_expire_timestamp, ignoring the "never" sentinel."""
    timestamp = _as_float(item.get("sim_expire_timestamp"))
    if not timestamp or timestamp >= _NEVER:
        return None
    try:
        return datetime.fromtimestamp(timestamp).date()
    except (OSError, ValueError):
        return None


def _merge_details(number: PhoneNumber, detail: NumberDetails) -> None:
    """Fold /profile/status and /package/list-all2 into the number."""
    if detail.message:
        number.portal_message = detail.message

    profile = detail.profile or {}
    packages_payload = detail.packages or {}

    currency = _str(profile.get("primary_currency")) or _str(
        packages_payload.get("primary_currency")
    )
    if currency:
        number.currency = currency.upper()

    spending = _first_float(profile, ("spending_eur", "spending_hrk"))
    if spending is not None:
        number.spending = spending

    can_activate = packages_payload.get("can_activate")
    balance = (
        _as_float(can_activate.get("balance"))
        if isinstance(can_activate, dict)
        else None
    )
    if balance is None:
        balance = _as_float(profile.get("balance"))
    number.balance = balance

    number.packages = _active_packages(profile.get("packages"))


def _active_packages(categories: Any) -> list[Package]:
    """Flatten the portal's categories into the packages that are really on.

    `/profile/status` groups packages by category ("Internet", "Razgovori", ...)
    and each category holds `options`; only an option with `active_flag` is
    actually on the number. Inactive ones are literally named "Nije aktivno".
    """
    if not isinstance(categories, list):
        return []

    packages: list[Package] = []
    for category in categories:
        if not isinstance(category, dict):
            continue
        for option in category.get("options") or []:
            if not isinstance(option, dict) or not option.get("active_flag"):
                continue
            package = _package_from_option(option)
            if package is not None:
                packages.append(package)
    return packages


def _package_from_option(option: dict[str, Any]) -> Package | None:
    """One active option -> Package; returns None for placeholder rows."""
    name = _str(option.get("name")) or _str(option.get("short_name"))
    if not name or name.lower() in ("nije aktivno", "none"):
        return None

    remaining, total, unit, percentage = _quota(option)
    return Package(
        name=name,
        remaining=remaining,
        total=total,
        unit=unit,
        percentage=percentage,
        expires=_as_date(option.get("expiration_date")),
    )


def _quota(
    option: dict[str, Any],
) -> tuple[float | None, float | None, str | None, float | None]:
    """Read the amount out of the option's progress bars.

    The portal does not put data quotas in a numeric field: they sit in the bar
    labels (`text_right_label_arr: ["4", "GB"]`, or "4 GB" as a string), while
    `predefined_value` describes the period in days. Left label is what is
    left, right label is the package size.
    """
    bars = option.get("progress_bar")
    if not isinstance(bars, list):
        return None, None, None, None

    for bar in bars:
        if not isinstance(bar, dict):
            continue

        left = _amount(bar.get("text_left_label_arr")) or _amount(
            bar.get("text_left_label")
        )
        right = _amount(bar.get("text_right_label_arr")) or _amount(
            bar.get("text_right_label")
        )
        numeric = _numeric_amount(bar)
        if not (left or right or numeric):
            continue

        unit = (left or right or numeric or (None, None))[1]
        # a lone number is what is left; only the right label is the size
        total = (right or (None, None))[0]
        remaining = (left or numeric or (None, None))[0]
        percentage = _as_float(bar.get("percentage"))
        if remaining is None and total is not None:
            # only the size is known: a full bar means the whole package
            remaining = (
                total
                if percentage is None or percentage >= 100
                else round(total * percentage / 100, 3)
            )
        return remaining, total, unit, percentage

    return None, None, None, None


def _amount(value: Any) -> tuple[float | None, str | None] | None:
    """Parse ("4", "GB") or "4 GB" into a number and a unit."""
    if isinstance(value, list):
        parts = [part for part in value if isinstance(part, (str, int, float))]
        text = " ".join(str(part) for part in parts)
    elif isinstance(value, str):
        text = value
    else:
        return None

    match = re.match(r"\s*([\d.,]+)\s*([A-Za-zČĆŠŽčćšž]{1,6})", text.strip())
    if not match:
        return None
    unit = _unit(match.group(2))
    number = _as_float(match.group(1))
    if unit is None or number is None:
        return None
    return number, unit


def _numeric_amount(bar: dict[str, Any]) -> tuple[float | None, str | None] | None:
    """Some payloads do send a plain value/unit pair."""
    unit = _unit(bar.get("predefined_value_unit"))
    value = _as_float(bar.get("predefined_value"))
    if unit is None or value is None:
        return None
    return value, unit


def _unit(value: Any) -> str | None:
    """Map a portal unit string to a short label, ignoring time units."""
    text = _str(value)
    if not text:
        return None
    key = text.strip().lower()
    if key in ("day", "days", "dan", "dana", "month", "months", "mjesec"):
        return None
    if key in _UNIT_ALIASES:
        return _UNIT_ALIASES[key]
    if re.fullmatch(r"[a-z]{1,4}", key) and key in ("gb", "mb", "tb", "kb"):
        return key.upper()
    return text if len(text) <= 4 else None


def _clean_msisdn(value: str) -> str:
    """Normalise a phone number to +digits (the portal sends 385...)."""
    digits = re.sub(r"[^\d+]", "", value)
    if digits.startswith("00"):
        digits = f"+{digits[2:]}"
    elif digits.startswith("0"):
        digits = f"+385{digits[1:]}"
    elif not digits.startswith("+"):
        digits = f"+{digits}"
    return digits


def _str(value: Any) -> str | None:
    """Return a stripped string or None."""
    if isinstance(value, str):
        text = value.strip()
        if text and text.lower() not in _NO_VALUE:
            return text
    return None


def _first_float(raw: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    """Return the first numeric value found for any of `keys`."""
    for key in keys:
        value = _as_float(raw.get(key))
        if value is not None:
            return value
    return None


def _as_bool(value: Any) -> bool | None:
    """Coerce the portal's 0/1 flags to bool."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "da")
    return None


def _as_float(value: Any) -> float | None:
    """Coerce a JSON value to float, accepting Croatian formatting."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().replace(" ", "").replace("€", "")
        if "," in cleaned and "." in cleaned:
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", ".")
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _as_date(value: Any) -> date | None:
    """Coerce a JSON value to a date."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text or text.lower() in _NO_VALUE:
            return None
        for fmt in ("%d.%m.%Y.", "%d.%m.%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None

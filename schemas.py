"""Validation rules shared by the REST API and the voice agent's tool calls.

Validation lives here (server side) so the voice agent's output is never trusted blindly.
"""
import re
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Sex = Literal["Male", "Female", "Other", "Decline to Answer"]

US_STATES = frozenset({
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
    "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT",
    "VA", "WA", "WV", "WI", "WY", "DC",
})

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z '\-]*$")
ZIP_RE = re.compile(r"^\d{5}(-\d{4})?$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MEMBER_ID_RE = re.compile(r"^[A-Za-z0-9\-]{3,30}$")
UNSAFE_RE = re.compile(r"[<>{}\[\]\\;`]")  # basic sanitization against markup/injection characters

REQUIRED_FIELDS = (
    "first_name", "last_name", "date_of_birth", "sex", "phone_number",
    "address_line_1", "city", "state", "zip_code",
)


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def parse_dob(value) -> date:
    """Accept MM/DD/YYYY (voice and forms) or ISO YYYY-MM-DD, and reject future dates."""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        parsed = value
    else:
        text = str(value).strip()
        parsed = None
        for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            raise ValueError("must be a valid date in MM/DD/YYYY format")
    if parsed > date.today():
        raise ValueError("cannot be in the future")
    if parsed.year < 1900:
        raise ValueError("is not a plausible date of birth")
    return parsed


def normalize_phone(value) -> str | None:
    """Strip formatting and return 10 digits. Accepts a leading US country code 1."""
    if _is_empty(value):
        return None
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    if len(digits) != 10 or digits[0] in "01" or digits[3] in "01":
        raise ValueError("must be a valid 10-digit U.S. phone number")
    return digits


def _text(value):
    if _is_empty(value):
        return None
    value = " ".join(value.split())
    if UNSAFE_RE.search(value):
        raise ValueError("contains characters that are not allowed")
    return value


def _name(value):
    if _is_empty(value):
        return None
    value = " ".join(value.split())
    if not NAME_RE.match(value):
        raise ValueError("may contain only letters, spaces, hyphens, and apostrophes")
    return value


def _email(value):
    if _is_empty(value):
        return None
    value = value.strip().lower()
    if len(value) > 254 or not EMAIL_RE.match(value):
        raise ValueError("must be a valid email address")
    return value


def _state(value):
    if _is_empty(value):
        return None
    value = value.strip().upper()
    if value not in US_STATES:
        raise ValueError("must be a valid 2-letter U.S. state abbreviation")
    return value


def _zip(value):
    if _is_empty(value):
        return None
    value = value.strip()
    if not ZIP_RE.match(value):
        raise ValueError("must be a 5-digit ZIP or ZIP+4 code")
    return value


def _member_id(value):
    if _is_empty(value):
        return None
    value = value.strip()
    if not MEMBER_ID_RE.match(value):
        raise ValueError("must be 3-30 letters or digits")
    return value


class PatientFields(BaseModel):
    """All patient fields, optional. Validators here apply to create and update alike."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    first_name: str | None = Field(default=None, max_length=50)
    last_name: str | None = Field(default=None, max_length=50)
    date_of_birth: date | None = None
    sex: Sex | None = None
    phone_number: str | None = None
    email: str | None = Field(default=None, max_length=254)
    address_line_1: str | None = Field(default=None, max_length=200)
    address_line_2: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    state: str | None = None
    zip_code: str | None = None
    insurance_provider: str | None = Field(default=None, max_length=100)
    insurance_member_id: str | None = Field(default=None, max_length=30)
    preferred_language: str | None = Field(default=None, max_length=50)
    emergency_contact_name: str | None = Field(default=None, max_length=100)
    emergency_contact_phone: str | None = None

    @field_validator("first_name", "last_name")
    @classmethod
    def _check_names(cls, v):
        return _name(v)

    @field_validator("date_of_birth", mode="before")
    @classmethod
    def _check_dob(cls, v):
        return None if _is_empty(v) else parse_dob(v)

    @field_validator("phone_number", "emergency_contact_phone")
    @classmethod
    def _check_phones(cls, v):
        return normalize_phone(v)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v):
        return _email(v)

    @field_validator("state")
    @classmethod
    def _check_state(cls, v):
        return _state(v)

    @field_validator("zip_code")
    @classmethod
    def _check_zip(cls, v):
        return _zip(v)

    @field_validator("insurance_member_id")
    @classmethod
    def _check_member_id(cls, v):
        return _member_id(v)

    @field_validator(
        "address_line_1", "address_line_2", "city", "insurance_provider",
        "emergency_contact_name", "preferred_language",
    )
    @classmethod
    def _check_text(cls, v):
        return _text(v)


class PatientCreate(PatientFields):
    first_name: str = Field(min_length=1, max_length=50)
    last_name: str = Field(min_length=1, max_length=50)
    date_of_birth: date
    sex: Sex
    phone_number: str
    address_line_1: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    state: str
    zip_code: str
    preferred_language: str | None = Field(default="English", max_length=50)

    @model_validator(mode="after")
    def _required_present(self):
        missing = [f for f in REQUIRED_FIELDS if _is_empty(getattr(self, f))]
        if missing:
            raise ValueError(f"{missing[0]} is required")
        return self


class PatientUpdate(PatientFields):
    """Partial update: only fields the caller actually sent are changed."""

    @model_validator(mode="after")
    def _has_changes(self):
        if not self.model_fields_set:
            raise ValueError("provide at least one field to update")
        for f in REQUIRED_FIELDS:
            if f in self.model_fields_set and _is_empty(getattr(self, f)):
                raise ValueError(f"{f} cannot be cleared")
        return self


class PatientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    patient_id: UUID
    first_name: str
    last_name: str
    date_of_birth: date
    sex: str
    phone_number: str
    email: str | None = None
    address_line_1: str
    address_line_2: str | None = None
    city: str
    state: str
    zip_code: str
    insurance_provider: str | None = None
    insurance_member_id: str | None = None
    preferred_language: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

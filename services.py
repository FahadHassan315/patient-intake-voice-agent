"""Data-access layer. Both the REST routes and the voice agent call these functions."""
import json
import logging
from datetime import date, datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models import Patient
from schemas import PatientCreate, PatientUpdate

log = logging.getLogger("services")


class DuplicateError(Exception):
    """Raised when an active patient already uses the phone number."""

    def __init__(self, existing: Patient):
        super().__init__("duplicate phone number")
        self.existing = existing


def _active():
    return Patient.deleted_at.is_(None)


def get_patient(db: Session, patient_id: UUID) -> Patient | None:
    return db.scalar(select(Patient).where(Patient.patient_id == patient_id, _active()))


def find_by_phone(db: Session, phone: str) -> Patient | None:
    return db.scalar(
        select(Patient).where(Patient.phone_number == phone, _active()).order_by(Patient.created_at)
    )


def list_patients(
    db: Session,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
) -> list[Patient]:
    stmt = select(Patient).where(_active())
    if last_name:
        stmt = stmt.where(func.lower(Patient.last_name) == last_name.strip().lower())
    if date_of_birth:
        stmt = stmt.where(Patient.date_of_birth == date_of_birth)
    if phone_number:
        stmt = stmt.where(Patient.phone_number == phone_number)
    return list(db.scalars(stmt.order_by(Patient.created_at)).all())


def create_patient(db: Session, data: PatientCreate) -> Patient:
    existing = find_by_phone(db, data.phone_number)
    if existing:
        raise DuplicateError(existing)
    patient = Patient(**data.model_dump())
    db.add(patient)
    db.commit()
    db.refresh(patient)
    # Observability: the final collected payload goes to stdout.
    log.info("PATIENT_CREATED payload=%s", json.dumps(data.model_dump(mode="json")))
    return patient


def update_patient(db: Session, patient_id: UUID, data: PatientUpdate) -> Patient | None:
    patient = get_patient(db, patient_id)
    if patient is None:
        return None
    changes = data.model_dump(exclude_unset=True)
    new_phone = changes.get("phone_number")
    if new_phone and new_phone != patient.phone_number:
        other = find_by_phone(db, new_phone)
        if other and other.patient_id != patient.patient_id:
            raise DuplicateError(other)
    for key, value in changes.items():
        setattr(patient, key, value)
    db.commit()
    db.refresh(patient)
    log.info("PATIENT_UPDATED id=%s changes=%s", patient_id, json.dumps(changes, default=str))
    return patient


def soft_delete_patient(db: Session, patient_id: UUID) -> Patient | None:
    patient = get_patient(db, patient_id)
    if patient is None:
        return None
    patient.deleted_at = datetime.now(timezone.utc)
    db.commit()
    return patient


SEED_PATIENTS = [
    {
        "first_name": "Maria", "last_name": "Gonzalez", "date_of_birth": "07/22/1978", "sex": "Female",
        "phone_number": "3125550147", "email": "maria.g@example.com", "address_line_1": "100 Main St",
        "city": "Chicago", "state": "IL", "zip_code": "60601", "insurance_provider": "Blue Shield",
        "insurance_member_id": "BS12345678", "preferred_language": "Spanish",
    },
    {
        "first_name": "Daniel", "last_name": "O'Connor", "date_of_birth": "11/03/1990", "sex": "Male",
        "phone_number": "4155550199", "address_line_1": "55 Market St", "address_line_2": "Apt 4B",
        "city": "San Francisco", "state": "CA", "zip_code": "94105-1234",
    },
]


def seed_demo(db: Session) -> None:
    """Insert two demo patients, only if the table is empty."""
    if db.scalar(select(func.count()).select_from(Patient)):
        return
    for row in SEED_PATIENTS:
        db.add(Patient(**PatientCreate.model_validate(row).model_dump()))
    db.commit()

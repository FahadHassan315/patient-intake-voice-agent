"""Handles Vapi tool calls. Each tool maps onto the same service layer the REST API uses."""
import json
import logging
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session

import services
from schemas import PatientCreate, PatientFields, PatientUpdate, normalize_phone

log = logging.getLogger("voice")


def _validation_result(exc: ValidationError) -> dict:
    err = exc.errors()[0]
    field = ".".join(str(part) for part in err.get("loc", ())) or "input"
    msg = err.get("msg", "is invalid").replace("Value error, ", "")
    message = msg if field == "input" else f"{field} {msg}"
    return {"ok": False, "error_type": "validation", "field": field, "message": message}


def _known_fields(args: dict) -> dict:
    # The LLM sometimes adds stray keys. Drop them instead of failing the whole save.
    return {k: v for k, v in args.items() if k in PatientFields.model_fields}


def _parse_args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return {}


def dispatch(name: str, args: dict, db: Session) -> dict:
    try:
        if name == "lookup_patient_by_phone":
            phone = normalize_phone(args.get("phone_number"))
            if phone is None:
                return {"ok": False, "error_type": "validation", "field": "phone_number",
                        "message": "phone_number is required"}
            found = services.find_by_phone(db, phone)
            if found is None:
                return {"ok": True, "found": False}
            return {"ok": True, "found": True, "patient_id": str(found.patient_id),
                    "first_name": found.first_name, "last_name": found.last_name}

        if name == "create_patient":
            patient = services.create_patient(db, PatientCreate.model_validate(_known_fields(args)))
            return {"ok": True, "patient_id": str(patient.patient_id), "first_name": patient.first_name}

        if name == "update_patient":
            patient_id = UUID(str(args.get("patient_id", "")))
            update = PatientUpdate.model_validate(_known_fields(args))
            patient = services.update_patient(db, patient_id, update)
            if patient is None:
                return {"ok": False, "error_type": "not_found", "message": "No record found for that patient"}
            return {"ok": True, "patient_id": str(patient.patient_id), "first_name": patient.first_name}

        return {"ok": False, "error_type": "unknown_tool", "message": f"Unknown tool {name}"}

    except ValidationError as exc:
        return _validation_result(exc)
    except ValueError as exc:
        return {"ok": False, "error_type": "validation", "message": str(exc)}
    except services.DuplicateError as exc:
        existing = exc.existing
        return {
            "ok": False, "error_type": "duplicate", "patient_id": str(existing.patient_id),
            "first_name": existing.first_name, "last_name": existing.last_name,
            "message": "A record with this phone number already exists",
        }
    except Exception:
        db.rollback()
        log.exception("Tool %s failed", name)
        return {"ok": False, "error_type": "server",
                "message": "The record could not be saved right now."}


def handle_tool_calls(payload: dict, db: Session) -> dict:
    message = payload.get("message", {})
    calls = message.get("toolCallList") or message.get("toolCalls") or []
    results = []
    for call in calls:
        fn = call.get("function") or {}
        name = fn.get("name") or call.get("name")
        args = _parse_args(fn.get("arguments", call.get("arguments")))
        result = dispatch(name, args, db)
        log.info("TOOL %s -> ok=%s", name, result.get("ok"))
        results.append({"toolCallId": call.get("id"), "result": json.dumps(result)})
    return {"results": results}

"""Patient Registration API + Vapi webhook + dashboard.

Run locally:  uvicorn main:app --reload
"""
import logging
import os
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

import models  # noqa: F401  (registers the table with Base)
import services
import voice
from db import Base, SessionLocal, engine, get_db
from schemas import PatientCreate, PatientOut, PatientUpdate, normalize_phone, parse_dob

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("api")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if os.getenv("SEED_DEMO") == "1":
        db = SessionLocal()
        try:
            services.seed_demo(db)
        finally:
            db.close()
    yield


app = FastAPI(title="Patient Registration API", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")


# ---------- response envelope: { "data": ..., "error": ... } ----------

def ok(data, status: int = 200) -> JSONResponse:
    return JSONResponse({"data": data, "error": None}, status_code=status)


def fail(status: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(
        {"data": None, "error": {"code": code, "message": message, "details": details}},
        status_code=status,
    )


def serialize(patient) -> dict:
    return PatientOut.model_validate(patient).model_dump(mode="json")


def duplicate_response(exc: services.DuplicateError) -> JSONResponse:
    return fail(422, "duplicate_patient", "A patient with this phone number already exists")


@app.exception_handler(RequestValidationError)
async def handle_validation(request, exc: RequestValidationError):
    errors = exc.errors()
    if any(e.get("type") == "json_invalid" for e in errors):
        return fail(400, "bad_request", "Request body is not valid JSON")
    details = [
        {"field": ".".join(str(p) for p in e["loc"][1:]) or None, "message": e["msg"]}
        for e in errors
    ]
    return fail(422, "validation_error", "One or more fields are invalid", details)


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request, exc: StarletteHTTPException):
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error")
    return fail(exc.status_code, code, str(exc.detail))


@app.exception_handler(Exception)
async def handle_unexpected(request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return fail(500, "internal_error", "Something went wrong. Please try again.")


# ---------- routes ----------

@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(os.path.join(BASE_DIR, "static", "index.html"))


@app.get("/health")
def health():
    return ok({"status": "up"})


@app.get("/patients")
def list_patients(
    last_name: str | None = Query(None, max_length=50),
    date_of_birth: str | None = Query(None, max_length=10),
    phone_number: str | None = Query(None, max_length=20),
    db: Session = Depends(get_db),
):
    try:
        dob = parse_dob(date_of_birth) if date_of_birth else None
        phone = normalize_phone(phone_number) if phone_number else None
    except ValueError as exc:
        return fail(422, "validation_error", f"Filter {exc}")
    rows = services.list_patients(db, last_name=last_name, date_of_birth=dob, phone_number=phone)
    return ok([serialize(r) for r in rows])


@app.get("/patients/{patient_id}")
def get_patient(patient_id: UUID, db: Session = Depends(get_db)):
    patient = services.get_patient(db, patient_id)
    if patient is None:
        return fail(404, "not_found", "Patient not found")
    return ok(serialize(patient))


@app.post("/patients")
def create_patient(body: PatientCreate, db: Session = Depends(get_db)):
    try:
        patient = services.create_patient(db, body)
    except services.DuplicateError as exc:
        return duplicate_response(exc)
    return ok(serialize(patient), status=201)


@app.put("/patients/{patient_id}")
def update_patient(patient_id: UUID, body: PatientUpdate, db: Session = Depends(get_db)):
    try:
        patient = services.update_patient(db, patient_id, body)
    except services.DuplicateError as exc:
        return duplicate_response(exc)
    if patient is None:
        return fail(404, "not_found", "Patient not found")
    return ok(serialize(patient))


@app.delete("/patients/{patient_id}")
def delete_patient(patient_id: UUID, db: Session = Depends(get_db)):
    patient = services.soft_delete_patient(db, patient_id)
    if patient is None:
        return fail(404, "not_found", "Patient not found")
    return ok({"patient_id": str(patient.patient_id), "deleted_at": patient.deleted_at.isoformat()})


@app.post("/vapi/webhook")
async def vapi_webhook(request: Request, db: Session = Depends(get_db)):
    expected = os.getenv("VAPI_WEBHOOK_SECRET")
    if expected and request.headers.get("x-vapi-secret") != expected:
        return fail(401, "unauthorized", "Invalid webhook secret")
    try:
        payload = await request.json()
    except ValueError:
        return fail(400, "bad_request", "Webhook body is not valid JSON")

    message = payload.get("message", {})
    kind = message.get("type")
    if kind == "tool-calls":
        return voice.handle_tool_calls(payload, db)
    if kind == "end-of-call-report":
        log.info("CALL_ENDED call_id=%s transcript=%s",
                 message.get("call", {}).get("id"), message.get("transcript"))
    return {"ok": True}

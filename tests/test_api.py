import json
import os
import tempfile

# Must be set before importing the app so the engine points at a throwaway database.
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(tempfile.mkdtemp(), 'test.db')}"
os.environ.pop("VAPI_WEBHOOK_SECRET", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def valid(phone="2125550123", **overrides):
    data = {
        "first_name": "Jane", "last_name": "Doe", "date_of_birth": "04/12/1985", "sex": "Female",
        "phone_number": phone, "address_line_1": "12 Main St", "city": "Austin",
        "state": "TX", "zip_code": "73301",
    }
    data.update(overrides)
    return data


def test_create_then_get_and_list(client):
    r = client.post("/patients", json=valid("2125550123"))
    assert r.status_code == 201
    body = r.json()
    assert body["error"] is None
    pid = body["data"]["patient_id"]
    assert client.get(f"/patients/{pid}").status_code == 200
    listed = client.get("/patients", params={"last_name": "doe"}).json()["data"]
    assert any(p["patient_id"] == pid for p in listed)


def test_rejects_future_dob(client):
    r = client.post("/patients", json=valid("3125550147", date_of_birth="01/01/2999"))
    assert r.status_code == 422


def test_rejects_three_digit_phone(client):
    assert client.post("/patients", json=valid("555")).status_code == 422


def test_rejects_bad_state_and_zip(client):
    assert client.post("/patients", json=valid("4155550199", state="ZZ")).status_code == 422
    assert client.post("/patients", json=valid("4155550199", zip_code="1234")).status_code == 422


def test_duplicate_phone_is_rejected(client):
    assert client.post("/patients", json=valid("6175550111")).status_code == 201
    r = client.post("/patients", json=valid("6175550111", first_name="Other"))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "duplicate_patient"


def test_soft_delete_hides_patient(client):
    pid = client.post("/patients", json=valid("7025550122")).json()["data"]["patient_id"]
    assert client.delete(f"/patients/{pid}").status_code == 200
    assert client.get(f"/patients/{pid}").status_code == 404


def test_partial_update(client):
    pid = client.post("/patients", json=valid("8135550133")).json()["data"]["patient_id"]
    r = client.put(f"/patients/{pid}", json={"city": "Dallas"})
    assert r.status_code == 200
    assert r.json()["data"]["city"] == "Dallas"


def test_vapi_create_tool_call(client):
    payload = {"message": {"type": "tool-calls", "toolCallList": [
        {"id": "call_1", "function": {"name": "create_patient", "arguments": valid("2025550123")}}
    ]}}
    r = client.post("/vapi/webhook", json=payload)
    result = json.loads(r.json()["results"][0]["result"])
    assert result["ok"] is True
    assert result["first_name"] == "Jane"

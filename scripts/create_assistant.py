"""Create the Vapi assistant that powers the intake agent.

Usage:
    VAPI_API_KEY=... PUBLIC_BASE_URL=https://your-app.onrender.com python scripts/create_assistant.py

Vapi's API changes over time. If the request is rejected, compare the body below with
https://docs.vapi.ai and fix the field names. The prompt lives in prompts/system_prompt.md.
"""
import os
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
PROMPT = (ROOT / "prompts" / "system_prompt.md").read_text(encoding="utf-8")


def s(description: str) -> dict:
    return {"type": "string", "description": description}


def tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


PHONE = s("10-digit U.S. phone number, digits only, including area code")
PATIENT_PROPS = {
    "first_name": s("Legal first name"),
    "last_name": s("Legal last name"),
    "date_of_birth": s("Date of birth in MM/DD/YYYY format"),
    "sex": {"type": "string", "enum": ["Male", "Female", "Other", "Decline to Answer"]},
    "phone_number": PHONE,
    "email": s("Optional email address"),
    "address_line_1": s("Street address"),
    "address_line_2": s("Apartment, suite, or unit (optional)"),
    "city": s("City"),
    "state": s("2-letter U.S. state abbreviation"),
    "zip_code": s("5-digit ZIP or ZIP+4"),
    "insurance_provider": s("Insurance company name (optional)"),
    "insurance_member_id": s("Insurance member ID (optional)"),
    "preferred_language": s("Preferred language, default English (optional)"),
    "emergency_contact_name": s("Emergency contact full name (optional)"),
    "emergency_contact_phone": s("Emergency contact 10-digit phone (optional)"),
}
REQUIRED_FIELDS = [
    "first_name", "last_name", "date_of_birth", "sex", "phone_number",
    "address_line_1", "city", "state", "zip_code",
]

TOOLS = [
    tool(
        "lookup_patient_by_phone",
        "Check whether a patient record already exists for this phone number.",
        {"phone_number": PHONE},
        ["phone_number"],
    ),
    tool(
        "create_patient",
        "Save a NEW patient record. Call only after the caller has confirmed every field.",
        PATIENT_PROPS,
        REQUIRED_FIELDS,
    ),
    tool(
        "update_patient",
        "Update an EXISTING patient record. Call only after the caller confirmed the changes. Send only changed fields.",
        {"patient_id": s("ID returned by lookup_patient_by_phone"), **PATIENT_PROPS},
        ["patient_id"],
    ),
]


def main() -> None:
    api_key = os.environ["VAPI_API_KEY"]
    base_url = os.environ["PUBLIC_BASE_URL"].rstrip("/")
    secret = os.getenv("VAPI_WEBHOOK_SECRET")

    body = {
        "name": "Patient Registration Intake",
        "firstMessage": "Thanks for calling. I can help you get registered today. "
                        "What's the best phone number to reach you?",
        "model": {
            "provider": os.getenv("LLM_PROVIDER", "groq"),
            "model": os.getenv("LLM_MODEL", "llama-3.3-70b-versatile"),
            "temperature": 0.3,
            "messages": [{"role": "system", "content": PROMPT}],
            "tools": TOOLS,
        },
        "voice": {"provider": "vapi", "voiceId": "Elliot"},
        "transcriber": {"provider": "deepgram", "model": "nova-2", "language": "en"},
        "serverUrl": f"{base_url}/vapi/webhook",
        "endCallFunctionEnabled": True,
    }
    if secret:
        body["serverUrlSecret"] = secret

    resp = httpx.post(
        "https://api.vapi.ai/assistant",
        headers={"Authorization": f"Bearer {api_key}"},
        json=body,
        timeout=30,
    )
    if resp.status_code >= 300:
        print(resp.status_code, resp.text)
        raise SystemExit(1)
    print("Assistant created:", resp.json().get("id"))
    print("Next: in the Vapi dashboard, buy a US number and assign this assistant to it.")


if __name__ == "__main__":
    main()

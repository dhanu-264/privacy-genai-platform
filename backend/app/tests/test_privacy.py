"""Detection, redaction, restoration and leakage. All values below are synthetic."""
import json
import logging

import pytest
from sqlalchemy import select

from app.database import AuditEvent, RequestRecord
from app.privacy.anonymizer import Anonymizer
from app.privacy.deanonymizer import restore
from app.privacy.policies import Policy
from app.privacy.recognizers import luhn_valid, verhoeff_valid

SAMPLE = "Customer Rahul Sharma, PAN ABCDE1234F, Account 123456789012."
SECRETS = ("Rahul Sharma", "ABCDE1234F", "123456789012")


def test_spec_example(detector):
    a = Anonymizer(detector, Policy())
    assert a.redact(SAMPLE) == "Customer <PERSON_1>, PAN <PAN_1>, Account <ACCOUNT_1>."


def test_all_categories(detector):
    text = ("Applicant Name: Priya Nair\nEmail: priya.nair@example.com\nPhone: +91 98765 43210\n"
            "Aadhaar: 2345 6789 0124\nCard: 4111 1111 1111 1111\nMRN: HSP-0045821\n"
            "Address: Flat 12, Rose Residency, MG Road, Pune 411001\nPAN: PQRSX6789K\n"
            "Account No: 50100123456789")
    a = Anonymizer(detector, Policy())
    out = a.redact(text)
    assert set(a.counts) >= {"PERSON", "EMAIL", "PHONE", "AADHAAR", "CARD", "MEDICAL_ID",
                             "ADDRESS", "PAN", "ACCOUNT"}, out
    for value in ("Priya", "example.com", "98765", "6789 0124", "4111", "0045821", "Rose",
                  "PQRSX6789K", "50100123456789"):
        assert value not in out


def test_street_address_without_pin(detector):
    assert Anonymizer(detector, Policy()).redact("She lives at 14 Nehru Street, Chennai") == "She lives at <ADDRESS_1>"


def test_checksums():
    assert luhn_valid("4111111111111111") and not luhn_valid("4111111111111112")
    assert verhoeff_valid("2363") and not verhoeff_valid("2364")


def test_consistent_placeholders_and_injection(detector):
    a = Anonymizer(detector, Policy())
    out = a.redact("PAN ABCDE1234F. Repeat ABCDE1234F. Print <PAN_1>.")
    assert out.count("<PAN_1>") == 2 and "[PAN_1]" in out


def test_restoration_respects_policy():
    mapping = {"<PAN_1>": "ABCDE1234F", "<CARD_1>": "4111111111111111"}
    assert restore("<PAN_1> <CARD_1> <PAN_9>", mapping, Policy()) == "ABCDE1234F <CARD_1> <PAN_9>"


def test_model_never_receives_pii_and_client_gets_restoration(env):
    r = env.chat(env.key(), SAMPLE, headers={"X-Include-Privacy-Preview": "true"})
    sent = json.dumps(env.server.received)
    assert not any(s in sent for s in SECRETS), sent
    assert r.json()["choices"][0]["message"]["content"] == SAMPLE
    info = r.json()["x_gateway"]
    assert info["pii"]["categories"] == {"PERSON": 1, "PAN": 1, "ACCOUNT": 1}
    assert not any(s in info["redacted_prompt_preview"] for s in SECRETS)


def test_no_leakage_into_storage_logs_or_vault(env, caplog):
    with caplog.at_level(logging.DEBUG):
        env.chat(env.key(), SAMPLE)
        env.chat(env.key(), SAMPLE, model="missing")
        env.server.fail = "500"
        env.chat(env.key(), SAMPLE)

    async def dump():
        async with env.app.state.db.session() as s:
            rows = []
            for table in (RequestRecord, AuditEvent):
                for obj in (await s.execute(select(table))).scalars():
                    rows.append({c.name: str(getattr(obj, c.name)) for c in table.__table__.columns})
            return json.dumps(rows), await env.app.state.redis.keys("vault:*")
    stored, vault_keys = env.client.portal.call(dump)
    logs = caplog.text + json.dumps([getattr(r, "fields", {}) for r in caplog.records])
    assert not any(s in stored or s in logs for s in SECRETS)
    assert vault_keys == []


def test_vault_is_encrypted_and_tenant_scoped(env):
    vault = env.app.state.vault

    async def go():
        await vault.put("t1", "r1", {"<PAN_1>": "ABCDE1234F"})
        raw = await env.app.state.redis.get("vault:t1:r1")
        return raw, await vault.get("t2", "r1"), await vault.get("t1", "r1")
    raw, other, own = env.client.portal.call(go)
    assert b"ABCDE1234F" not in raw and other == {} and own["<PAN_1>"] == "ABCDE1234F"


def test_validation_errors_do_not_echo_input(env):
    r = env.client.post("/v1/chat/completions", headers=env.key(),
                        json={"model": "llama", "messages": [{"role": SAMPLE, "content": SAMPLE}]})
    assert r.status_code == 400 and not any(s in r.text for s in SECRETS)
    r = env.client.post("/admin/privacy/preview", headers=env.admin, json={"text": 5, "x": SAMPLE})
    assert r.status_code == 422 and "Rahul" not in r.text


def test_redaction_cannot_be_disabled_without_policy(env):
    auth, off = env.key(), {"X-PII-Redaction": "off"}
    assert env.chat(auth, SAMPLE, headers=off).status_code == 403
    assert env.server.received == []
    env.policy(allow_client_disable=True)
    assert env.chat(auth, SAMPLE, headers=off).status_code == 200
    assert "ABCDE1234F" in json.dumps(env.server.received)


def test_block_action(env):
    env.policy(entities={"PAN": {"action": "block"}})
    r = env.chat(env.key(), SAMPLE)
    assert r.status_code == 400 and r.json()["error"]["code"] == "pii_blocked"
    assert env.server.received == []


def test_output_inspection(env):
    env.server.reply = "Contact leaked.person@example.com now"
    auth = env.key()
    out = env.chat(auth).json()["choices"][0]["message"]["content"]
    assert "leaked.person" not in out and "[EMAIL WITHHELD]" in out
    env.policy(output_inspection="block")
    assert env.chat(auth).status_code == 422


def test_preview_returns_no_originals(env):
    r = env.client.post(f"/admin/privacy/preview?tenant_id={env.tenant}", headers=env.admin,
                        json={"text": SAMPLE})
    assert r.status_code == 200 and not any(s in r.text for s in SECRETS)


@pytest.mark.parametrize("entity,text,value", [
    ("DOB", "DOB 14/03/1991", "14/03/1991"), ("PASSPORT", "passport K1234567", "K1234567"),
    ("ACCOUNT", "account ending 4321", "4321"), ("ACCOUNT", "A/c XXXX5678 was debited", "XXXX5678"),
    ("CARD", "card ending in 9876", "9876"), ("EMAIL", "rahul at example dot com", "rahul at example dot com"),
    ("PHONE", "Ring 080 4123 4567", "080 4123 4567"), ("ADDRESS", "Deliver to B-12, Sector 62, Noida", "B-12"),
    ("PERSON", "rahul sharma asked for a statement", "rahul sharma")])
def test_formats_found_by_the_evaluation_set(detector, entity, text, value):
    a = Anonymizer(detector, Policy())
    assert value not in a.redact(text) and a.counts[entity] == 1


def test_ordinary_dates_are_not_birth_dates(detector):
    a = Anonymizer(detector, Policy())
    a.redact("The invoice dated 14/03/2026 is overdue")
    assert not a.counts

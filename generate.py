"""Generate the deterministic Payer Proof sample fixtures."""
import base64
import copy
import json
from pathlib import Path

ISSUE = 1800000000
AMOUNT = 2500000
PAYER = "0x" + "1" * 40
SELLER = "0x" + "2" * 40
TOKEN = "0x" + "3" * 40
OTHER = "0x" + "4" * 40
NONCE = "0x" + "a" * 64

TERMS = {
    "x402Version": 2,
    "resource": {
        "url": "https://api.example.com/download",
        "description": "Synthetic empty-body download request",
        "mimeType": "application/json",
    },
    "accepted": {
        "scheme": "exact",
        "network": "eip155:8453",
        "amount": str(AMOUNT),
        "asset": TOKEN,
        "payTo": SELLER,
        "maxTimeoutSeconds": 190,
        "extra": {"assetTransferMethod": "eip3009", "name": "USD Coin", "version": "2"},
    },
    "payload": {
        "signature": "0x" + "00" * 65,
        "authorization": {
            "from": PAYER,
            "to": SELLER,
            "value": str(AMOUNT),
            "validAfter": str(ISSUE - 10),
            "validBefore": str(ISSUE + 180),
            "nonce": NONCE,
        },
    },
}

def encode(payload):
    return base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()

def pay(payload=None, at=0, body_hex="", header=None):
    return {
        "op": "pay",
        "now": ISSUE + at,
        "request": {
            "method": "POST",
            "headers": {"PAYMENT-SIGNATURE": encode(payload or TERMS) if header is None else header},
            "body_hex": body_hex,
        },
    }

def mutate(changes):
    p = copy.deepcopy(TERMS)
    for section, key, value in changes:
        target = p[section] if section == "accepted" else p["payload"]["authorization"]
        target[key] = value
    return pay(p)

def receipt(state="finalized"):
    return {
        "network": "eip155:8453",
        "asset": TOKEN,
        "from": PAYER,
        "to": SELLER,
        "amount": str(AMOUNT),
        "nonce": NONCE,
        "transaction": "0x" + "b" * 64,
        "success": True,
        "canonical": True,
        "state": state,
    }

N = ("NEW", 0, 0)
X = ("REJECTED", 0, 0)
W = ("PENDING", 0, 1)
F = ("FINALIZED", AMOUNT, 1)
V = ("REVIEW", 0, 1)

def outcome(o):
    return {"status": o[0], "credited": o[1], "submissions": o[2]}

restart = {"op": "restart"}
def lookup(r):
    return {"op": "lookup", "receipt": r}
def deliver(r):
    return {"op": "receipt", "receipt": r}

cases = []
def add(name, steps, response="final"):
    out = []
    for step, expected in steps:
        s = copy.deepcopy(step)
        s["expected"] = outcome(expected)
        out.append(s)
    cases.append({
        "id": f"S{len(cases) + 1:02d}",
        "name": name,
        "response": response,
        "steps": out,
        "expected": outcome(steps[-1][1]) if steps else outcome(N),
    })

def reject(name, request):
    add(name, [(request, X), (restart, X), (request, X)])

add("Valid payment with finalized receipt", [(pay(), F)])
reject("Wrong amount: one atomic unit too much",
       mutate([("accepted", "amount", str(AMOUNT + 1)), ("auth", "value", str(AMOUNT + 1))]))
reject("Wrong recipient",
       mutate([("accepted", "payTo", OTHER), ("auth", "to", OTHER)]))
reject("Wrong token", mutate([("accepted", "asset", OTHER)]))
reject("Wrong chain: Base Sepolia instead of Base", mutate([("accepted", "network", "eip155:84532")]))
reject("Wrong nonce", mutate([("auth", "nonce", "0x" + "c" * 64)]))
reject("Expired: exactly at validBefore", pay(at=180))
reject("Too early: exactly at validAfter", pay(at=-10))
reject("Nonempty request body", pay(body_hex="00"))

raw = json.dumps(TERMS, separators=(",", ":")).encode()
oversized = base64.b64encode(raw + b" " * (3075 - len(raw))).decode()
assert len(oversized) == 4100
reject("Oversized payment header: 4100 bytes", pay(header=oversized))

add("Lost reply: no resend after restart", [
    (pay(), W),
    (lookup(None), W),
    (restart, W),
    (pay(), W),
    (pay(at=181), W),
], response="lost")

add("Lost reply recovered by read-only lookup", [
    (pay(), W),
    (lookup(receipt("pending")), W),
    (restart, W),
    (lookup(receipt()), F),
    (pay(), F),
], response="lost")

add("Duplicate requests and receipts credit once", [
    (pay(), F),
    (pay(), F),
    (deliver(receipt()), F),
    (restart, F),
    (pay(), F),
    (deliver(receipt()), F),
])

conflict = receipt()
conflict["transaction"] = "0x" + "d" * 64
conflict["to"] = OTHER
add("Mismatched receipt goes to manual review", [
    (pay(), W),
    (deliver(conflict), V),
    (restart, V),
    (pay(), V),
], response="lost")

Path(__file__).with_name("cases.json").write_text(json.dumps({
    "synthetic": True,
    "issue": ISSUE,
    "expected_payment": TERMS,
    "max_header_bytes": 4096,
    "cases": cases,
}, indent=2) + "\n", encoding="utf-8")

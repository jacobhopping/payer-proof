"""Generate the deterministic Payer Proof sample fixtures."""
import base64
import copy
import json
from pathlib import Path

ISSUE = 1800000000
AMOUNT = 1000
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
        "maxTimeoutSeconds": 60,
        "extra": {"name": "USD Coin", "version": "2"},
    },
    "payload": {
        "signature": "0x" + "00" * 65,
        "authorization": {
            "from": PAYER,
            "to": SELLER,
            "value": str(AMOUNT),
            "validAfter": str(ISSUE - 5),
            "validBefore": str(ISSUE + 55),
            "nonce": NONCE,
        },
    },
}

CHALLENGE = {
    "x402Version": 2,
    "resource": copy.deepcopy(TERMS["resource"]),
    "accepts": [copy.deepcopy(TERMS["accepted"])],
}
PURCHASE = {"order_id": "sample-order-1", "resource_url": TERMS["resource"]["url"]}
DOMAIN = {"name": "USD Coin", "version": "2", "chainId": 8453, "verifyingContract": TOKEN}
OTHER_PURCHASE = {"order_id": "sample-order-2", "resource_url": "https://api.example.com/other-download"}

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

def replay(step, response=None):
    s = copy.deepcopy(step)
    s["submission"] = "replay"
    if response is not None:
        s["response"] = response
    return s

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
reject("Expired: exactly at validBefore", pay(at=55))
reject("Too early: exactly at validAfter", pay(at=-5))
reject("Nonempty request body", pay(body_hex="00"))

raw = json.dumps(TERMS, separators=(",", ":")).encode()
oversized = base64.b64encode(raw + b" " * (3075 - len(raw))).decode()
assert len(oversized) == 4100
reject("Oversized payment header: 4100 bytes", pay(header=oversized))

add("Lost reply: safe recovery after restart", [
    (pay(), W),
    (lookup(None), W),
    (restart, W),
    (replay(pay()), W),
    (replay(pay(at=61)), W),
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

# Codex case 6: a receipt for the wrong amount, then a matching receipt.
# A conflicting receipt puts the checkout into REVIEW, where it stays, with no credit.
wrong_amount = receipt()
wrong_amount["amount"] = "101"
add("Wrong-amount receipt, then matching receipt, stays in review", [
    (pay(), W),
    (deliver(wrong_amount), V),
    (restart, V),
    (deliver(receipt()), V),
    (lookup(receipt()), V),
    (restart, V),
    (pay(), V),
], response="lost")

# Codex case 5: a receipt for a different order (different nonce), then the matching receipt.
wrong_order = receipt()
wrong_order["nonce"] = "0x" + "e" * 64
wrong_order["transaction"] = "0x" + "f" * 64
add("Wrong-order receipt, then matching receipt, stays in review", [
    (pay(), W),
    (deliver(wrong_order), V),
    (restart, V),
    (deliver(receipt()), V),
    (lookup(receipt()), V),
    (restart, V),
    (pay(), V),
], response="lost")

def challenge_with(changes=None, extra=None):
    c = copy.deepcopy(CHALLENGE)
    c["accepts"][0].update(changes or {})
    if extra is not None:
        c["accepts"][0]["extra"].update(extra)
    return c

def buy(challenge=None, at=0, purchase=None):
    s = {
        "op": "buy",
        "now": ISSUE + at,
        "challenge": copy.deepcopy(CHALLENGE if challenge is None else challenge),
    }
    if purchase is not None:
        s["purchase"] = copy.deepcopy(purchase)
    return s

second_nonce = copy.deepcopy(TERMS)
second_nonce["payload"]["authorization"]["nonce"] = "0x" + "c" * 64
second_nonce["payload"]["signature"] = "0x" + "11" * 65
second_auth = copy.deepcopy(TERMS)
second_auth["payload"]["authorization"]["validBefore"] = str(ISSUE + 50)
second_auth["payload"]["signature"] = "0x" + "22" * 65

add("Lost reply: only one signature for the same order", [
    (buy(), W),
    (restart, W),
    (lookup(None), W),
    (replay(buy()), W),
    (pay(second_nonce, at=2), W),
    (restart, W),
    (pay(second_auth, at=61), W),
    (lookup(receipt()), F),
    (buy(at=62), F),
], response="lost")

add("Identical-bytes replay after lost reply", [
    (pay(), W),
    (restart, W),
    (replay(pay(at=5), response="final"), F),
    (pay(at=6), F),
    (lookup(receipt()), F),
], response="lost")
cases[-1]["strict_pending_steps"] = [3, 4]

add("HTTP 202 recovered by replaying the same signed payment", [
    (buy(), W),
    (restart, W),
    (replay(buy(at=5), response="final"), F),
    (restart, F),
    (lookup(receipt()), F),
], response="202")

cases[-1]["strict_pending_steps"] = [3, 4]

add("Shorter seller window limits a new authorization", [
    (buy(challenge_with({"maxTimeoutSeconds": 30})), F),
])

add("Large seller window is limited by the local 60-second cap", [
    (buy(challenge_with({"maxTimeoutSeconds": 3600})), F),
])

def window_case(name, lifetime, seller):
    p = copy.deepcopy(TERMS)
    p["accepted"]["maxTimeoutSeconds"] = seller
    p["payload"]["authorization"]["validBefore"] = str(ISSUE + lifetime)
    return p

for name, lifetime, seller, reject_it in [
    ("Signed payment at the seller's limit", 60, 60, False),
    ("Signed payment exceeds the seller's limit", 31, 30, True),
    ("Signed payment exceeds the local cap despite a larger seller limit", 190, 3600, True),
    ("Signed payment of the former 180-second duration", 180, 60, True),
]:
    p = window_case(name, lifetime, seller)
    add(name, [(pay(p), X if reject_it else F), (restart, X if reject_it else F)])
    cases[-1]["expected_payment"] = copy.deepcopy(p)
    cases[-1]["challenge"] = challenge_with({"maxTimeoutSeconds": seller})

for name, changes, extra in [
    ("Wrong signing domain name", None, {"name": "Other Coin"}),
    ("Wrong signing domain version", None, {"version": "1"}),
    ("Wrong signing domain contract", {"asset": OTHER}, None),
    ("Wrong signing domain chain", {"network": "eip155:84532"}, None),
    ("Invalid seller timeout", {"maxTimeoutSeconds": 0}, None),
]:
    add(name + " is rejected before signing", [
        (buy(challenge_with(changes, extra)), X),
        (restart, X),
    ])

other_challenge = copy.deepcopy(CHALLENGE)
other_challenge["resource"]["url"] = OTHER_PURCHASE["resource_url"]
other_payment = copy.deepcopy(TERMS)
other_payment["resource"] = copy.deepcopy(other_challenge["resource"])

add("Saved payment is not reused for a different purchase at the same price", [
    (buy(), W),
    (restart, W),
    (buy(other_challenge, purchase=OTHER_PURCHASE), W),
    (buy(CHALLENGE, purchase={"order_id": "sample-order-2", "resource_url": PURCHASE["resource_url"]}), W),
    (pay(other_payment), W),
    (restart, W),
    (lookup(receipt()), F),
], response="lost")

add("Restoring a saved payment into a different purchase goes to review", [
    (buy(), W),
    ({"op": "restart", "purchase": copy.deepcopy(OTHER_PURCHASE)}, V),
    (buy(CHALLENGE), V),
    (deliver(receipt()), V),
    ({"op": "restart", "purchase": copy.deepcopy(PURCHASE)}, V),
    (lookup(receipt()), V),
], response="lost")

# Same JSON meaning, different header bytes: not an identical replay.
changed_encoding = pay(header=base64.b64encode(
    (json.dumps(TERMS, separators=(",", ":")) + " ").encode()
).decode())
changed_body = pay(body_hex="00")
add("Changed bytes are not accepted as a replay", [
    (pay(), W),
    (restart, W),
    (changed_encoding, W),
    (changed_body, W),
    (replay(pay(at=5)), W),
], response="lost")

add("Restoring an unbound legacy payment record goes to review", [
    (pay(), W),
    ({"op": "restart", "remove_binding": True}, V),
    (pay(), V),
    (deliver(receipt()), V),
], response="lost")

# Fill in submission counts for the default and strict policies.
for c in cases:
    default_count = 0
    strict_count = 0
    previous = "NEW"
    for s in c["steps"]:
        status = s["expected"]["status"]
        if "submission" not in s:
            initial = (
                previous in ("NEW", "REJECTED")
                and s["op"] in ("pay", "buy")
                and status not in ("NEW", "REJECTED")
            )
            s["submission"] = "initial" if initial else "none"
        if s["submission"] == "initial":
            default_count += 1
            strict_count += 1
        elif s["submission"] == "replay":
            default_count += 1
        s["expected"]["submissions"] = default_count
        s["strict_expected"] = dict(s["expected"], submissions=strict_count)
        if c["steps"].index(s) + 1 in c.get("strict_pending_steps", []):
            s["strict_expected"].update(status="PENDING", credited=0)
        previous = status
    c["expected"] = copy.deepcopy(c["steps"][-1]["expected"])
    c["strict_expected"] = copy.deepcopy(c["steps"][-1]["strict_expected"])

Path(__file__).with_name("cases.json").write_text(json.dumps({
    "version": "pp-sample-v3",
    "synthetic": True,
    "issue": ISSUE,
    "expected_payment": TERMS,
    "challenge": CHALLENGE,
    "challenge_source": "Shape based on Claude's unpaid observation of FABA url-check on 2027-01-01 23:02 UTC; asset and payee remain synthetic.",
    "purchase": PURCHASE,
    "signing_domain": DOMAIN,
    "local_max_timeout_seconds": 60,
    "default_policy": "faba-replay",
    "max_header_bytes": 4096,
    "cases": cases,
}, indent=2) + "\n", encoding="utf-8")

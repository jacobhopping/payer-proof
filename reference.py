"""Reference model for one preapproved, single-use checkout. Not production code."""
import base64
import json


def same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


class Checkout:
    def __init__(self, env, saved=None):
        self.env = env
        self.state = saved or {"status": "NEW", "credited": 0, "transaction": None}

    def save(self):
        return json.loads(json.dumps(self.state))

    def report(self):
        return {"status": self.state["status"], "credited": self.state["credited"]}

    def pay(self, request):
        # Once a submission has been attempted, never send another payment.
        if self.state["status"] not in ("NEW", "REJECTED"):
            return
        env = self.env
        try:
            header = request["headers"]["PAYMENT-SIGNATURE"]
            if request["method"] != "POST" or request["body_hex"] != "":
                raise ValueError("payment requires POST with an empty body")
            if len(header.encode("utf-8")) > env.max_header_bytes:
                raise ValueError("payment header too large")
            payment = json.loads(
                base64.b64decode(header, validate=True).decode("utf-8"),
                object_pairs_hook=unique_object,
            )
            if not same(payment, env.expected):
                raise ValueError("payment differs from approved terms")
            auth = payment["payload"]["authorization"]
            if not int(auth["validAfter"]) < env.now < int(auth["validBefore"]):
                raise ValueError("payment outside validity window")
        except (KeyError, TypeError, ValueError, AttributeError):
            self.state["status"] = "REJECTED"
            return

        # Mark the attempt before submitting, including when the reply is lost.
        self.state["status"] = "PENDING"
        try:
            result = env.submit(request)
        except TimeoutError:
            return
        if result["http"] == 200:
            self.receipt(result["receipt"])

    def receipt(self, receipt):
        s = self.state
        if s["status"] in ("NEW", "REJECTED", "REVIEW"):
            return
        if receipt is None:
            if s["status"] == "FINALIZED":
                s["status"] = "REVIEW"
            return
        e = self.env.expected
        accepted = e["accepted"]
        auth = e["payload"]["authorization"]
        expected = {
            "network": accepted["network"],
            "asset": accepted["asset"],
            "from": auth["from"],
            "to": auth["to"],
            "amount": auth["value"],
            "nonce": auth["nonce"],
        }
        if not isinstance(receipt, dict):
            s["status"] = "REVIEW"
            return
        tx = receipt.get("transaction")
        good = all(same(receipt.get(k), v) for k, v in expected.items())
        good = good and isinstance(tx, str) and bool(tx) and receipt.get("success") is True
        if s["transaction"] is not None and s["transaction"] != tx:
            good = False
        if receipt.get("state") == "pending":
            if s["status"] == "FINALIZED":
                good = False
        elif receipt.get("state") != "finalized" or receipt.get("canonical") is not True:
            good = False
        if not good:
            s["status"] = "REVIEW"
            return
        s["transaction"] = tx
        if receipt["state"] == "finalized" and s["status"] != "FINALIZED":
            s["credited"] += int(auth["value"])
            s["status"] = "FINALIZED"

    def lookup(self):
        self.receipt(self.env.lookup())

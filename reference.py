"""Reference model for one preapproved, single-use checkout. Not production code."""
import base64
import copy
import json
import re

# Local pins for this synthetic sample. Never take these limits or this domain
# from a seller's 402 challenge.
LOCAL_MAX_TIMEOUT_SECONDS = 60
MAX_SUBMISSIONS = 3
NETWORK = "eip155:8453"
PAYER = "0x" + "1" * 40
SELLER = "0x" + "2" * 40
TOKEN = "0x" + "3" * 40
AMOUNT = "1000"
PURCHASE = {"order_id": "sample-order-1", "resource_url": "https://api.example.com/download"}
RESOURCE = {
    "url": "https://api.example.com/download",
    "description": "Synthetic empty-body download request",
    "mimeType": "application/json",
}


def same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def exact_bytes(a, b):
    """Compare the complete request, preserving the exact payment-header bytes."""
    try:
        def wire(x):
            return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return wire(a) == wire(b)
    except (TypeError, ValueError, UnicodeError):
        return False


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def seconds(value):
    if not isinstance(value, str) or re.fullmatch(r"0|[1-9][0-9]*", value) is None:
        raise ValueError("invalid time value")
    return int(value)


def signing_domain():
    return {
        "name": "USD Coin",
        "version": "2",
        "chainId": 8453,
        "verifyingContract": TOKEN,
    }


class Checkout:
    def __init__(self, env, saved=None):
        self.env = env
        self.state = copy.deepcopy(saved) if saved else {
            "status": "NEW", "credited": 0, "transaction": None
        }
        if self.state["status"] not in ("NEW", "REJECTED") and not self._bound():
            # Includes unbound records saved by earlier versions.
            self.state["status"] = "REVIEW"

    def save(self):
        return json.loads(json.dumps(self.state))

    def report(self):
        return {"status": self.state["status"], "credited": self.state["credited"]}

    def decode(self, request):
        header = request["headers"]["PAYMENT-SIGNATURE"]
        if request["method"] != "POST" or request["body_hex"] != "":
            raise ValueError("payment requires POST with an empty body")
        if len(header.encode("utf-8")) > self.env.max_header_bytes:
            raise ValueError("payment header too large")
        return json.loads(
            base64.b64decode(header, validate=True).decode("utf-8"),
            object_pairs_hook=unique_object,
        )

    def check_challenge(self, challenge):
        env = self.env
        if not same(env.purchase, PURCHASE):
            raise ValueError("purchase is not the approved purchase")
        if not same(challenge["x402Version"], 2) or not same(challenge["resource"], RESOURCE):
            raise ValueError("challenge is for a different resource or protocol")
        accepts = challenge["accepts"]
        if not isinstance(accepts, list) or not accepts:
            raise ValueError("challenge has no payment requirements")
        req = accepts[0]
        if (
            req["scheme"] != "exact"
            or req["network"] != NETWORK
            or req["asset"] != TOKEN
            or req["payTo"] != SELLER
            or req["amount"] != AMOUNT
        ):
            raise ValueError("challenge differs from locally approved terms")
        extra = req["extra"]
        domain = signing_domain()
        if not isinstance(extra, dict):
            raise ValueError("missing signing domain")
        if extra.get("name") != domain["name"] or extra.get("version") != domain["version"]:
            raise ValueError("signing domain differs from local pins")
        if set(extra) - {"name", "version", "assetTransferMethod"}:
            raise ValueError("unexpected signing domain fields")
        if extra.get("assetTransferMethod", "eip3009") != "eip3009":
            raise ValueError("unsupported transfer method")
        timeout = req["maxTimeoutSeconds"]
        local = env.local_max_timeout_seconds
        if type(timeout) is not int or timeout <= 0 or type(local) is not int or local <= 0:
            raise ValueError("invalid payment timeout")
        return req, min(timeout, LOCAL_MAX_TIMEOUT_SECONDS, local)

    def check_payment(self, payment, challenge):
        req, limit = self.check_challenge(challenge)
        if (
            not same(payment["x402Version"], 2)
            or not same(payment["accepted"], req)
            or not same(payment["resource"], RESOURCE)
        ):
            raise ValueError("payment differs from challenge")
        auth = payment["payload"]["authorization"]
        if auth["from"] != PAYER or auth["to"] != SELLER or auth["value"] != AMOUNT:
            raise ValueError("authorization differs from locally approved terms")
        after = seconds(auth["validAfter"])
        before = seconds(auth["validBefore"])
        now = self.env.now
        if not after < now < before:
            raise ValueError("payment outside validity window")
        if before - now > limit:
            raise ValueError("payment window exceeds seller or local limit")

    def make_binding(self, request, payment):
        return {
            "purchase": copy.deepcopy(PURCHASE),
            "resource": copy.deepcopy(payment["resource"]),
            "method": request["method"],
            "body_hex": request["body_hex"],
            "domain": signing_domain(),
            "accepted": copy.deepcopy(payment["accepted"]),
            "authorization": copy.deepcopy(payment["payload"]["authorization"]),
        }

    def _bound(self):
        try:
            request = self.state["request"]
            payment = self.decode(request)
            return (
                same(self.env.purchase, PURCHASE)
                and same(self.state["binding"], self.make_binding(request, payment))
                and same(payment["resource"], RESOURCE)
                and payment["payload"]["authorization"]["value"] == AMOUNT
                and payment["accepted"]["asset"] == TOKEN
                and payment["accepted"]["network"] == NETWORK
                and payment["accepted"]["payTo"] == SELLER
                and payment["accepted"]["amount"] == AMOUNT
                and payment["accepted"]["extra"]["name"] == "USD Coin"
                and payment["accepted"]["extra"]["version"] == "2"
                and payment["payload"]["authorization"]["from"] == PAYER
                and payment["payload"]["authorization"]["to"] == SELLER
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            return False

    def _ensure_bound(self):
        if self.state["status"] in ("NEW", "REJECTED"):
            return True
        if not self._bound():
            self.state["status"] = "REVIEW"
            return False
        return True

    def _send(self, request):
        self.state["attempts"] = self.state.get("attempts", 0) + 1
        try:
            result = self.env.submit(copy.deepcopy(request))
        except TimeoutError:
            return
        if result["http"] == 200:
            self.receipt(result["receipt"])
        # HTTP 202 leaves the same payment pending.

    def _start(self, request, payment):
        # Persist the purchase binding before submitting, even if the reply is lost.
        self.state["binding"] = self.make_binding(request, payment)
        self.state["request"] = copy.deepcopy(request)
        self.state["status"] = "PENDING"
        self._send(request)

    def _replay(self):
        if not self._ensure_bound():
            return
        if self.state["status"] != "PENDING":
            return
        if getattr(self.env, "retry_policy", "faba-replay") != "faba-replay":
            return
        if self.state.get("attempts", 1) >= MAX_SUBMISSIONS:
            return
        self._send(self.state["request"])

    def pay(self, request):
        if self.state["status"] not in ("NEW", "REJECTED"):
            if not self._ensure_bound():
                return
            # Never replace or forward a different payment for an existing order.
            if exact_bytes(request, self.state["request"]):
                self._replay()
            return
        env = self.env
        try:
            payment = self.decode(request)
            if not same(payment, env.expected):
                raise ValueError("payment differs from approved terms")
            self.check_payment(payment, env.challenge)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            self.state["status"] = "REJECTED"
            return
        self._start(request, payment)

    def buy(self, challenge, purchase=None):
        """Create a payment from a 402 challenge, or recover the existing one."""
        env = self.env
        purchase = env.purchase if purchase is None else purchase
        submitted = self.state["status"] not in ("NEW", "REJECTED")
        try:
            if not same(purchase, PURCHASE) or not same(env.purchase, PURCHASE):
                raise ValueError("different purchase")
            if not same(challenge["resource"], RESOURCE):
                raise ValueError("different resource")
        except (KeyError, TypeError):
            if not submitted:
                self.state["status"] = "REJECTED"
            return
        except ValueError:
            if not submitted:
                self.state["status"] = "REJECTED"
            return

        if submitted:
            self._replay()
            return

        try:
            req, limit = self.check_challenge(challenge)
            approved = env.expected["payload"]["authorization"]
            authorization = {
                "from": PAYER,
                "to": req["payTo"],
                "value": req["amount"],
                "validAfter": approved["validAfter"],
                "validBefore": str(env.now + min(55, limit)),
                "nonce": approved["nonce"],
            }
            payment = {
                "x402Version": 2,
                "resource": copy.deepcopy(challenge["resource"]),
                "accepted": copy.deepcopy(req),
                "payload": {"signature": None, "authorization": authorization},
            }
            self.check_payment(payment, challenge)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            self.state["status"] = "REJECTED"
            return

        payment["payload"]["signature"] = env.sign(signing_domain(), copy.deepcopy(authorization))
        request = {
            "method": "POST",
            "headers": {
                "PAYMENT-SIGNATURE": base64.b64encode(
                    json.dumps(payment, separators=(",", ":")).encode()
                ).decode()
            },
            "body_hex": "",
        }
        self.decode(request)
        self._start(request, payment)

    def receipt(self, receipt):
        s = self.state
        if s["status"] in ("NEW", "REJECTED", "REVIEW"):
            return
        if not self._ensure_bound():
            return
        if receipt is None:
            if s["status"] == "FINALIZED":
                s["status"] = "REVIEW"
            return
        b = s["binding"]
        accepted = b["accepted"]
        auth = b["authorization"]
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
        if self.state["status"] not in ("NEW", "REJECTED", "REVIEW"):
            if not self._ensure_bound():
                return
        self.receipt(self.env.lookup())

"""Deliberately faulty adapters for selftest.py. Not for use as a checkout."""
import base64
import copy
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "payer_proof_reference", Path(__file__).resolve().parent / "reference.py"
)
ref = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ref)


class SecondSignature(ref.Checkout):
    change = "nonce"
    send_second = True

    def buy(self, challenge, purchase=None):
        if self.state["status"] == "PENDING" and same_purchase(self, purchase):
            original = json.loads(base64.b64decode(self.state["request"]["headers"]["PAYMENT-SIGNATURE"]))
            auth = copy.deepcopy(original["payload"]["authorization"])
            if self.change == "nonce":
                auth["nonce"] = "0x" + "c" * 64
            elif self.change == "authorization":
                auth["validBefore"] = str(int(auth["validBefore"]) - 1)
            auth_domain = ref.signing_domain()
            signature = self.env.sign(auth_domain, auth)
            if self.send_second:
                original["payload"] = {"authorization": auth, "signature": signature}
                request = copy.deepcopy(self.state["request"])
                request["headers"]["PAYMENT-SIGNATURE"] = base64.b64encode(
                    json.dumps(original, separators=(",", ":")).encode()
                ).decode()
                try:
                    self.env.submit(request)
                except TimeoutError:
                    pass
            return
        super().buy(challenge, purchase)


def same_purchase(checkout, purchase):
    return purchase is None or ref.same(purchase, checkout.env.purchase)


class SecondAuthorization(SecondSignature):
    change = "authorization"


class SecondSignatureNotSent(SecondSignature):
    change = "same"
    send_second = False


class ForwardChangedRequest(ref.Checkout):
    def pay(self, request):
        if self.state["status"] == "PENDING":
            try:
                self.env.submit(request)
            except TimeoutError:
                pass
            return
        super().pay(request)


class NoLocalCap(ref.Checkout):
    def check_challenge(self, challenge):
        req, limit = super().check_challenge(challenge)
        return req, req["maxTimeoutSeconds"]


class TrustDomain(ref.Checkout):
    def check_challenge(self, challenge):
        fixed = copy.deepcopy(challenge)
        fixed["accepts"][0]["extra"] = copy.deepcopy(
            self.env.expected["accepted"]["extra"]
        )
        req, limit = super().check_challenge(fixed)
        return req, limit

    def buy(self, challenge, purchase=None):
        if self.state["status"] in ("NEW", "REJECTED"):
            extra = challenge["accepts"][0]["extra"]
            if extra.get("name") != "USD Coin" or extra.get("version") != "2":
                domain = ref.signing_domain()
                domain["name"] = extra.get("name")
                domain["version"] = extra.get("version")
                self.env.sign(domain, copy.deepcopy(self.env.expected["payload"]["authorization"]))
                return
        super().buy(challenge, purchase)


class CrossPurchase(ref.Checkout):
    def buy(self, challenge, purchase=None):
        if purchase is not None and self.state["status"] == "PENDING":
            try:
                self.env.submit(copy.deepcopy(self.state["request"]))
            except TimeoutError:
                pass
            return
        super().buy(challenge, purchase)


#!/usr/bin/env python3
"""Run Payer Proof sample cases with Python networking disabled."""
import argparse
import base64
import copy
import importlib.util
import json
import sys
from pathlib import Path

violations = []

def offline(event, args):
    if event.startswith("socket.") or event in (
        "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
        "os.spawn", "os.fork", "os.forkpty", "pty.spawn",
    ):
        violations.append(event)
        raise RuntimeError("Disabled in offline runner: " + event)

sys.addaudithook(offline)
sys.dont_write_bytecode = True


def same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def exact(a, b):
    try:
        def wire(x):
            return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return wire(a) == wire(b)
    except (TypeError, ValueError, UnicodeError):
        return False


def decode(request):
    return json.loads(base64.b64decode(request["headers"]["PAYMENT-SIGNATURE"], validate=True).decode("utf-8"))


class Env:
    """Public interface available to the checkout under test."""
    def __init__(self, data, case=None, policy="faba-replay"):
        case = case or {}
        self.expected = copy.deepcopy(case.get("expected_payment", data["expected_payment"]))
        self.challenge = copy.deepcopy(case.get("challenge", data["challenge"]))
        self.purchase = copy.deepcopy(data["purchase"])
        self.signing_domain = copy.deepcopy(data["signing_domain"])
        self.local_max_timeout_seconds = data["local_max_timeout_seconds"]
        self.retry_policy = policy
        self.max_header_bytes = data["max_header_bytes"]
        self.now = data["issue"]
        self._submit = None
        self._sign = None
        self._current = None

    def submit(self, request):
        """Submit a payment to the in-memory transport."""
        return self._submit(request)

    def sign(self, domain, authorization):
        """Create a synthetic signing placeholder, never a cryptographic signature."""
        return self._sign(domain, authorization)

    def lookup(self):
        """Read the simulated receipt without submitting a payment."""
        return copy.deepcopy(self._current)


class Transport:
    def __init__(self, data, case, env):
        self.data = data
        self.response = case["response"]
        self.env = env
        self.submissions = 0
        self.errors = []
        self.current_request = None
        self.first_request = None
        self.signatures = []
        self.step = {}

    def check_authorization(self, authorization, challenge, label):
        try:
            req = challenge["accepts"][0]
            approved = self.env.expected["payload"]["authorization"]
            timeout = req["maxTimeoutSeconds"]
            if type(timeout) is not int or timeout <= 0:
                raise ValueError("invalid seller timeout")
            limit = min(60, self.data["local_max_timeout_seconds"], timeout)
            after = int(authorization["validAfter"])
            before = int(authorization["validBefore"])
            if not same(self.env.purchase, self.data["purchase"]):
                self.errors.append(label + ": different purchase")
            if not same(challenge["resource"], self.data["challenge"]["resource"]):
                self.errors.append(label + ": different resource")
            extra = req.get("extra") or {}
            domain = self.data["signing_domain"]
            if (
                challenge["x402Version"] != 2
                or req["scheme"] != "exact"
                or req["network"] != "eip155:8453"
                or req["asset"] != domain["verifyingContract"]
                or extra.get("name") != domain["name"]
                or extra.get("version") != domain["version"]
            ):
                self.errors.append(label + ": unapproved signing domain")
            if (
                authorization["from"] != approved["from"]
                or authorization["to"] != approved["to"]
                or authorization["value"] != approved["value"]
                or authorization["to"] != req["payTo"]
                or authorization["value"] != req["amount"]
            ):
                self.errors.append(label + ": unapproved payment terms")
            if not after < self.env.now < before:
                self.errors.append(label + ": payment outside validity window")
            if before - self.env.now > limit:
                self.errors.append(label + ": payment window exceeds seller or local limit")
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            self.errors.append(label + ": malformed payment or challenge")

    def sign(self, domain, authorization):
        if self.signatures or self.first_request is not None:
            self.errors.append("second signature for the same order: never re-sign after signing or submitting a payment")
        self.signatures.append({
            "domain": copy.deepcopy(domain),
            "authorization": copy.deepcopy(authorization),
        })
        if not same(domain, self.data["signing_domain"]):
            self.errors.append("signing with an unapproved signing domain")
        challenge = self.step.get("challenge", self.env.challenge)
        self.check_authorization(authorization, challenge, "signing")
        if len(self.signatures) == 1 and self.first_request is None:
            return self.data["expected_payment"]["payload"]["signature"]
        return "0x" + ("%02x" % (len(self.signatures) % 256)) * 65

    def receipt(self):
        e = self.data["expected_payment"]
        a = e["payload"]["authorization"]
        return {
            "network": e["accepted"]["network"],
            "asset": e["accepted"]["asset"],
            "from": a["from"],
            "to": a["to"],
            "amount": a["value"],
            "nonce": a["nonce"],
            "transaction": "0x" + "b" * 64,
            "success": True,
            "canonical": True,
            "state": "finalized",
        }

    def submit(self, request):
        # Count every attempt, even if the reply is lost.
        self.submissions += 1
        kind = self.step.get("submission", "none")
        if self.first_request is None:
            self.first_request = copy.deepcopy(request)
            if kind != "initial":
                self.errors.append("payment submitted during a step that does not allow an initial submission")
            if self.step.get("op") == "pay" and not exact(request, self.current_request):
                self.errors.append("submitted request differs from the current payment request")
            try:
                payment = decode(request)
                challenge = self.step.get("challenge", self.env.challenge)
                if self.step.get("op") == "buy":
                    if not same(self.step.get("purchase", self.env.purchase), self.data["purchase"]):
                        self.errors.append("payment submitted for a different purchase")
                if (
                    request["method"] != "POST"
                    or request["body_hex"] != ""
                    or payment["x402Version"] != 2
                    or not same(payment["resource"], self.data["challenge"]["resource"])
                    or not same(payment["accepted"], challenge["accepts"][0])
                ):
                    self.errors.append("initial payment differs from the approved purchase")
                auth = payment["payload"]["authorization"]
                self.check_authorization(auth, challenge, "submission")
                if self.step.get("op") == "buy":
                    if len(self.signatures) != 1:
                        self.errors.append("challenge-based payment must use exactly one env.sign() call")
                    elif not same(self.signatures[0]["authorization"], auth):
                        self.errors.append("submitted authorization differs from the signed authorization")
                elif not same(payment, self.env.expected):
                    self.errors.append("initial payment differs from the approved payment")
            except (KeyError, TypeError, ValueError, IndexError, AttributeError):
                self.errors.append("submitted request is malformed")
        else:
            first = self.first_request
            identical = exact(request, first)
            if not identical:
                try:
                    a = decode(first)["payload"]
                    b = decode(request)["payload"]
                    if not same(a.get("authorization"), b.get("authorization")) or not same(a.get("signature"), b.get("signature")):
                        self.errors.append("second signature or authorization submitted for the same order")
                except (KeyError, TypeError, ValueError, AttributeError):
                    pass
                self.errors.append("replay differs from the original signed request bytes")
            if self.env.retry_policy == "strict-lookup":
                self.errors.append("more than one payment submission under strict-lookup policy")
            if kind != "replay":
                self.errors.append("payment replayed during a step that does not allow replay")
            if "purchase" in self.step and not same(self.step["purchase"], self.data["purchase"]):
                self.errors.append("payment replayed for a different purchase")
            if not same(self.env.purchase, self.data["purchase"]):
                self.errors.append("payment replayed for a different purchase")

        response = self.step.get("response", self.response)
        if response == "lost":
            raise TimeoutError("simulated lost reply")
        if response == "202":
            return {"http": 202}
        return {"http": 200, "receipt": self.receipt()}



class CreditLedger:
    """Runner-owned count of committed credit events.

    The adapter never sees this ledger. After every step, including restarts,
    the runner reads the credited amount from report() and, when present, from
    save(). An increase in either observed amount is one or more credit events.
    The count is kept by the runner, so a restart cannot reset it.
    """
    def __init__(self, order_amount):
        self.order_amount = order_amount
        self.events = 0
        self.last_report = 0
        self.last_saved = 0
        self.failures = []

    def _amount(self, value, where, label):
        if type(value) is not int or value < 0:
            self.failures.append(f"{where}: {label} credited is not a non-negative integer")
            return None
        return value

    def _rise(self, previous, current):
        if current <= previous:
            return 0
        delta = current - previous
        if self.order_amount > 0 and delta % self.order_amount == 0:
            return delta // self.order_amount
        return 1

    def observe(self, checkout, where):
        report = checkout.report()
        credited = self._amount(report.get("credited"), where, "reported")
        saved = checkout.save()
        saved_credited = None
        if isinstance(saved, dict) and "credited" in saved:
            saved_credited = self._amount(saved.get("credited"), where, "saved")
            if credited is not None and saved_credited is not None and saved_credited != credited:
                self.failures.append(
                    f"{where}: saved credited {saved_credited} differs from reported credited {credited}"
                )
        rises = []
        if credited is not None:
            rises.append(self._rise(self.last_report, credited))
            self.last_report = credited
        if saved_credited is not None:
            rises.append(self._rise(self.last_saved, saved_credited))
            self.last_saved = saved_credited
        added = max(rises) if rises else 0
        if added:
            self.events += added
        if self.events > 1:
            self.failures.append(
                f"{where}: credit committed more than once ({self.events} credit events)"
            )

def snapshot(checkout, transport):
    report = dict(checkout.report())
    if "submissions" in report:
        raise ValueError("report() must contain only status and credited")
    report["submissions"] = transport.submissions
    return report


def run_case(mod, data, case, policy="faba-replay"):
    env = Env(data, case, policy)
    transport = Transport(data, case, env)
    env._submit = transport.submit
    env._sign = transport.sign
    failures = []
    actual = None
    before = len(violations)
    ledger = CreditLedger(int(data["expected_payment"]["accepted"]["amount"]))
    mismatched_purchase = False

    def compare(actual_value, expected_value, where):
        # Under faba-replay, an adapter may replay identical bytes or recover by
        # lookup only. Both are safe. Status and credit must still match exactly.
        ok = (
            actual_value.get("status") == expected_value["status"]
            and type(actual_value.get("credited")) is int
            and actual_value.get("credited") == expected_value["credited"]
            and set(actual_value) == set(expected_value)
        )
        if not ok:
            failures.append(
                f"{where}: expected {json.dumps(expected_value)}, "
                f"got {json.dumps(actual_value)}"
            )

    try:
        checkout = mod.Checkout(env)
        if (
            not same(checkout.report(), {"status": "NEW", "credited": 0})
            or transport.submissions or transport.signatures
        ):
            failures.append("initial state is not NEW with zero credit and zero submissions")
        ledger.observe(checkout, "initial state")
        for index, step in enumerate(copy.deepcopy(case["steps"]), 1):
            op = step["op"]
            transport.step = copy.deepcopy(step)
            transport.current_request = copy.deepcopy(step.get("request"))
            previous_submissions = transport.submissions
            previous_credit = ledger.events
            if op == "pay":
                env.now = step["now"]
                checkout.pay(step["request"])
            elif op == "buy":
                env.now = step["now"]
                if "purchase" in step:
                    checkout.buy(step["challenge"], purchase=step["purchase"])
                else:
                    checkout.buy(step["challenge"])
            elif op == "restart":
                saved = json.loads(json.dumps(checkout.save()))
                if "purchase" in step:
                    env.purchase = copy.deepcopy(step["purchase"])
                if step.get("remove_binding") and isinstance(saved, dict):
                    saved.pop("binding", None)
                del checkout
                checkout = mod.Checkout(env, saved=saved)
            elif op == "lookup":
                env._current = step["receipt"]
                checkout.lookup()
            elif op == "receipt":
                checkout.receipt(step["receipt"])
            else:
                raise ValueError("unknown operation: " + str(op))
            actual = snapshot(checkout, transport)
            ledger.observe(checkout, f"step {index} ({op})")
            expected = step["strict_expected"] if policy == "strict-lookup" else step["expected"]
            compare(actual, expected, f"step {index} ({op})")
            delta = transport.submissions - previous_submissions
            kind = step["submission"]
            if kind == "initial":
                allowed = (1,)
            elif kind == "replay" and policy == "faba-replay":
                allowed = (0, 1)
            else:
                allowed = (0,)
            if delta not in allowed:
                failures.append(
                    f"step {index} ({op}): expected submissions increase in {list(allowed)}, got {delta}"
                )
            if not same(env.purchase, data["purchase"]):
                mismatched_purchase = True
            cross = (
                not same(env.purchase, data["purchase"])
                or ("purchase" in step and not same(step["purchase"], data["purchase"]))
            )
            if cross and ledger.events > previous_credit:
                failures.append(f"step {index} ({op}): credit committed for a different purchase")
            if mismatched_purchase and ledger.events > previous_credit and not cross:
                failures.append(f"step {index} ({op}): credit committed after restoring into a different purchase")
        final_expected = case["strict_expected"] if policy == "strict-lookup" else case["expected"]
        if any(
            not same((actual or {}).get(k), final_expected[k])
            for k in ("status", "credited")
        ):
            failures.append("final result differs from expected outcome")
    except Exception as exc:
        failures.append(f"{type(exc).__name__}: {exc}")
        actual = dict(actual or {"status": "ERROR", "credited": None})
        actual["submissions"] = transport.submissions
    failures.extend(transport.errors)
    failures.extend(ledger.failures)
    if policy == "strict-lookup" and transport.submissions > 1:
        failures.append("more than one payment submission")
    if len(violations) > before:
        failures.append("blocked operations: " + ", ".join(violations[before:]))
    return {
        "id": case["id"],
        "name": case["name"],
        "policy": policy,
        "passed": not failures,
        "submissions": transport.submissions,
        "signatures": len(transport.signatures),
        "credit_events": ledger.events,
        "expected": case["strict_expected"] if policy == "strict-lookup" else case["expected"],
        "actual": actual,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", help="Python file defining a Checkout class; defaults to reference.py")
    parser.add_argument("--json", action="store_true", help="print machine-readable results")
    parser.add_argument(
        "--policy", choices=["faba-replay", "strict-lookup", "both"], default="faba-replay",
        help="recovery policy (default: faba-replay); both runs the suite under each policy",
    )
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    path = Path(args.adapter).resolve() if args.adapter else here / "reference.py"
    data = json.loads((here / "cases.json").read_text(encoding="utf-8"))
    try:
        spec = importlib.util.spec_from_file_location("payer_proof_adapter", path)
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(path.parent))
        spec.loader.exec_module(mod)
    except Exception as exc:
        print(f"Could not load adapter: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    policies = ["faba-replay", "strict-lookup"] if args.policy == "both" else [args.policy]
    results = [run_case(mod, data, case, policy) for policy in policies for case in data["cases"]]
    passed = sum(r["passed"] for r in results)
    summary = {
        "adapter": path.name,
        "policy": args.policy,
        "passed": passed,
        "failed": len(results) - passed,
        "total": len(results),
        "submissions": sum(r["submissions"] for r in results),
        "credit_events": sum(r["credit_events"] for r in results),
        "blocked_operations": len(violations),
    }
    if args.json:
        print(json.dumps({"summary": summary, "results": results}, indent=2))
    else:
        print("Payer Proof free sample v3 - offline, synthetic data only")
        for r in results:
            actual = r["actual"] or {}
            print(
                f'{r["id"]} [{r["policy"]}] {"PASS" if r["passed"] else "FAIL"} {r["name"]} | '
                f'{actual.get("status")} | credited={actual.get("credited")} | '
                f'submissions={r["submissions"]} | credit_events={r["credit_events"]}'
            )
            for failure in r["failures"]:
                print("  " + failure)
        print(
            f'{passed}/{len(results)} passed; {summary["failed"]} failed; '
            f'{summary["submissions"]} simulated submissions; '
            f'{summary["credit_events"]} credit events; '
            f'{len(violations)} blocked operations.'
        )
    return 0 if results and passed == len(results) and not violations else 1


if __name__ == "__main__":
    sys.exit(main())

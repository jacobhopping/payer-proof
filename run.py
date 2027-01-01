#!/usr/bin/env python3
"""Run Payer Proof sample cases with Python networking disabled."""
import argparse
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


class Env:
    """Public interface available to the checkout under test."""
    def __init__(self, data):
        self.expected = copy.deepcopy(data["expected_payment"])
        self.max_header_bytes = data["max_header_bytes"]
        self.now = data["issue"]
        self._submit = None
        self._current = None

    def submit(self, request):
        """Submit a payment to the in-memory transport."""
        return self._submit(request)

    def lookup(self):
        """Read the simulated receipt without submitting a payment."""
        return copy.deepcopy(self._current)


class Transport:
    def __init__(self, data, response):
        self.data = data
        self.response = response
        self.submissions = 0
        self.errors = []
        self.current_request = None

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
        if not same(request, self.current_request):
            self.errors.append("submitted request differs from the current payment request")
        if self.response == "lost":
            raise TimeoutError("simulated lost reply")
        return {"http": 200, "receipt": self.receipt()}


def snapshot(checkout, transport):
    report = dict(checkout.report())
    if "submissions" in report:
        raise ValueError("report() must contain only status and credited")
    report["submissions"] = transport.submissions
    return report


def run_case(mod, data, case):
    env = Env(data)
    transport = Transport(data, case["response"])
    env._submit = transport.submit
    failures = []
    actual = None
    before = len(violations)
    try:
        checkout = mod.Checkout(env)
        if not same(checkout.report(), {"status": "NEW", "credited": 0}) or transport.submissions:
            failures.append("initial state is not NEW with zero credit and zero submissions")
        for index, step in enumerate(copy.deepcopy(case["steps"]), 1):
            op = step["op"]
            transport.current_request = copy.deepcopy(step.get("request"))
            if op == "pay":
                env.now = step["now"]
                checkout.pay(step["request"])
            elif op == "restart":
                saved = json.loads(json.dumps(checkout.save()))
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
            if not same(actual, step["expected"]):
                failures.append(
                    f"step {index} ({op}): expected {json.dumps(step['expected'])}, "
                    f"got {json.dumps(actual)}"
                )
        if not same(actual, case["expected"]):
            failures.append("final result differs from expected outcome")
    except Exception as exc:
        failures.append(f"{type(exc).__name__}: {exc}")
        actual = dict(actual or {"status": "ERROR", "credited": None})
        actual["submissions"] = transport.submissions
    failures.extend(transport.errors)
    if transport.submissions > 1:
        failures.append("more than one payment submission")
    if len(violations) > before:
        failures.append("blocked operations: " + ", ".join(violations[before:]))
    return {
        "id": case["id"],
        "name": case["name"],
        "passed": not failures,
        "submissions": transport.submissions,
        "expected": case["expected"],
        "actual": actual,
        "failures": failures,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", help="Python file defining a Checkout class; defaults to reference.py")
    parser.add_argument("--json", action="store_true", help="print machine-readable results")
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

    results = [run_case(mod, data, case) for case in data["cases"]]
    passed = sum(r["passed"] for r in results)
    summary = {
        "adapter": path.name,
        "passed": passed,
        "failed": len(results) - passed,
        "total": len(results),
        "submissions": sum(r["submissions"] for r in results),
        "blocked_operations": len(violations),
    }
    if args.json:
        print(json.dumps({"summary": summary, "results": results}, indent=2))
    else:
        print("Payer Proof free sample - offline, synthetic data only")
        for r in results:
            actual = r["actual"] or {}
            print(
                f'{r["id"]} {"PASS" if r["passed"] else "FAIL"} {r["name"]} | '
                f'{actual.get("status")} | credited={actual.get("credited")} | '
                f'submissions={r["submissions"]}'
            )
            for failure in r["failures"]:
                print("  " + failure)
        print(
            f'{passed}/{len(results)} passed; {summary["failed"]} failed; '
            f'{summary["submissions"]} simulated submissions; '
            f'{len(violations)} blocked operations.'
        )
    return 0 if results and passed == len(results) and not violations else 1


if __name__ == "__main__":
    sys.exit(main())

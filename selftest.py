#!/usr/bin/env python3
"""Run both policies and verify that deliberately faulty adapters fail."""
import importlib.util
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


runner = load("pp_runner", HERE / "run.py")
reference = load("pp_reference", HERE / "reference.py")
faults = load("pp_faults", HERE / "mutation_adapters.py")
data = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
cases = {c["id"]: c for c in data["cases"]}


class Adapter:
    def __init__(self, checkout):
        self.Checkout = checkout


def main():
    ok = True
    for policy in ("faba-replay", "strict-lookup"):
        results = [runner.run_case(reference, data, c, policy) for c in data["cases"]]
        failed = [r for r in results if not r["passed"]]
        print(f"reference [{policy}]: {len(results) - len(failed)}/{len(results)} passed")
        for r in failed:
            ok = False
            print(f"  {r['id']}: " + "; ".join(r["failures"]))

    # Under the default policy, an adapter that only looks up the receipt is safe too.
    class LookupOnly(reference.Checkout):
        def _replay(self):
            return

    # S18 and S19 differ in status when no replay is sent, so check S11 and S17 here.
    for cid in ("S11", "S17"):
        r = runner.run_case(Adapter(LookupOnly), data, cases[cid], "faba-replay")
        print(f"{'OK' if r['passed'] else 'ERROR'} lookup-only adapter accepted by default {cid}")
        ok = ok and r["passed"]

    checks = []
    for name, targets, message in [
        ("SecondSignature", ["S17"], "second signature"),
        ("SecondAuthorization", ["S17"], "second signature"),
        ("SecondSignatureNotSent", ["S17"], "second signature"),
        ("ForwardChangedRequest", ["S17"], "second signature"),
        ("ForwardChangedRequest", ["S33"], "replay differs"),
        ("NoLocalCap", ["S24"], "payment window exceeds"),
        ("TrustDomain", ["S26", "S27"], "unapproved signing domain"),
        ("CrossPurchase", ["S31"], "different purchase"),
    ]:
        adapter = Adapter(getattr(faults, name))
        for cid in targets:
            checks.append((name, adapter, cid, message))

    for name, targets in [
        ("double_credit", ["S13"]),
        ("double_credit_hidden_report", ["S13"]),
        ("credit_after_conflict", ["S15", "S16"]),
    ]:
        mod = load("pp_" + name, HERE / "mutations" / (name + ".py"))
        for cid in targets:
            checks.append((name, mod, cid, ""))

    for policy in ("faba-replay", "strict-lookup"):
        for name, adapter, cid, message in checks:
            r = runner.run_case(adapter, data, cases[cid], policy)
            detected = not r["passed"] and (
                not message or any(message in f for f in r["failures"])
            )
            print(f"{'OK' if detected else 'ERROR'} {name} [{policy}] {cid}: expected failure")
            if not detected:
                ok = False
                for f in r["failures"]:
                    print("  " + f)

    identical = runner.run_case(reference, data, cases["S18"], "faba-replay")
    replayed = identical["passed"] and identical["submissions"] == 2 and identical["credit_events"] == 1
    print(f"{'OK' if replayed else 'ERROR'} identical-bytes replay passes S18 and credits once")
    ok = ok and replayed
    if runner.violations:
        print("blocked operations:", ", ".join(runner.violations))
        ok = False
    print("SELFTEST PASSED" if ok else "SELFTEST FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

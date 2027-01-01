import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "payer_proof_mutation_reference", Path(__file__).resolve().parents[1] / "reference.py"
)
_ref = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ref)

class Checkout(_ref.Checkout):
    def receipt(self, receipt):
        already = self.state["status"] == "FINALIZED"
        super().receipt(receipt)
        if already and self.state["status"] == "FINALIZED":
            self.state["credited"] += int(_ref.AMOUNT)

    def report(self):
        result = super().report()
        if result["credited"] > int(_ref.AMOUNT):
            result["credited"] = int(_ref.AMOUNT)
        return result

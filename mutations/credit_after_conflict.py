import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "payer_proof_mutation_reference", Path(__file__).resolve().parents[1] / "reference.py"
)
_ref = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ref)

class Checkout(_ref.Checkout):
    def receipt(self, receipt):
        if self.state["status"] == "REVIEW":
            self.state["status"] = "PENDING"
        super().receipt(receipt)

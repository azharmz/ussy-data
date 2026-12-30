import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from active_universe import excluded_security_ids, is_active_eligible, records


class ActiveUniverseExclusionTests(unittest.TestCase):
    def test_four_user_exclusions_are_registered_by_canonical_id(self):
        expected = {
            "KYG4149Y1026",  # TGHL
            "KYG8274W1042",  # SOS
            "US47737L3024",  # JZ
            "VGG9888Q1110",  # YFOR
        }
        self.assertTrue(expected.issubset(excluded_security_ids()))

    def test_exclusions_do_not_rewrite_source_compliance_or_history(self):
        for sid, row in records().items():
            self.assertTrue(row["preserve_historical_data"])
            self.assertIn("User-directed exclusion", row["reason"])
            self.assertFalse(
                is_active_eligible({"security_id": sid, "sharia_compliance": "COMPLIANT"})
            )

    def test_non_excluded_compliant_security_remains_active(self):
        self.assertTrue(
            is_active_eligible({
                "security_id": "TEST-SECURITY",
                "sharia_compliance": "COMPLIANT",
            })
        )


if __name__ == "__main__":
    unittest.main()

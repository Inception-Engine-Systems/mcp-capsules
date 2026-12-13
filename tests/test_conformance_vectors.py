import unittest

from conformance.sep2640_skills_capsule_vectors import verify_sep2640_vectors
from conformance.sep3635_claim_check_vectors import verify_sep3635_vectors


class TestConformanceVectors(unittest.TestCase):
    def test_sep3635_claim_check_vectors_pass(self) -> None:
        report = verify_sep3635_vectors()
        self.assertTrue(report["passed"], msg=report)
        self.assertEqual(report["total"], 2)

    def test_sep2640_skills_capsule_vectors_pass(self) -> None:
        report = verify_sep2640_vectors()
        self.assertTrue(report["passed"], msg=report)
        self.assertEqual(report["total"], 1)


if __name__ == "__main__":
    unittest.main()

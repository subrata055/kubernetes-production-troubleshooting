import unittest
from lab import SCENARIOS, deployment, NS


class SafetyChecks(unittest.TestCase):
    def test_scope_and_recovery(self):
        for case in SCENARIOS:
            with self.subTest(case=case):
                fixed = deployment(case)
                self.assertEqual(fixed["metadata"]["namespace"], NS)
                for obj in (fixed, deployment(case, True)):
                    spec = obj["spec"]["template"]["spec"]
                    self.assertFalse(spec["automountServiceAccountToken"])
                    self.assertIn("memory", spec["containers"][0]["resources"]["limits"])
                    self.assertNotIn("hostNetwork", spec)
                if case not in ["database", "gateway"]:
                    self.assertNotEqual(fixed, deployment(case, True))
                    self.assertEqual(fixed["spec"]["template"]["spec"]["containers"][0]["readinessProbe"]["httpGet"]["port"], 80)

    def test_unknown(self):
        with self.assertRaises(ValueError):
            deployment("not-a-scenario")

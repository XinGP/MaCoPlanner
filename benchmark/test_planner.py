"""Offline integration tests using synthetic passage text and scripted proposals."""

import json, unittest
from planner import retrieve, simulate, disclose
from evaluator import raw, T, G, evaluate, feedback


class Encoder:
    def embeddings(self, texts, query=False):
        return [[1.0, 0.0] for _ in texts]


class TestPlanner(unittest.TestCase):
    def test_passages(self):
        key = "engine/L1-01"
        bank = {str(i): dict(id=str(i), text="Direction selection.") for i in range(10)}
        sel = retrieve(key, bank, {"proc": "direction"}, Encoder())
        expected = raw(key, sum(G[key]["branches"][0], []))
        calls = []

        def ask(prompt):
            calls.append(json.loads(prompt))
            return dict(plan=expected if len(calls) > 1 else [])

        hist = simulate(key, ask, selection=sel, bank=bank, count_tokens=len)
        self.assertEqual(len(hist), 2)
        self.assertEqual(len(hist[0]["evidence"]), 8)
        self.assertTrue(hist[-1]["score"]["goal"])
        self.assertFalse(hist[-1]["score"]["execution_authorized"])
        self.assertTrue(calls[1]["verification_feedback"])
        with self.assertRaises(ValueError):
            simulate(
                key, ask, selection=sel, bank=bank, count_tokens=len, max_repairs=10
            )

    def test_masks(self):
        sample = dict(
            candidate_plan=["x"],
            violations=[
                dict(
                    rule="fsm",
                    reason="guard",
                    step=0,
                    position="before",
                    control_family=["x"],
                    action="x",
                ),
                dict(rule="plan:missing", reason="check"),
            ],
        )
        for arm in ("task_binary", "location", "rule", "diag"):
            v = disclose(sample, arm)["violations"]
            self.assertEqual(v[-1], sample["violations"][-1])
            self.assertEqual("step" in v[0], arm in ("location", "diag"))
            self.assertEqual("rule" in v[0], arm in ("rule", "diag"))
        self.assertEqual(len(disclose(sample, "goal")["violations"]), 1)
        self.assertEqual(
            disclose(sample, "device")["violations"], sample["violations"][:1]
        )


if __name__ == "__main__":
    unittest.main()

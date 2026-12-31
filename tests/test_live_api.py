"""Exercise the public live CLI over HTTP with deterministic synthetic model replies."""

import json
import os
from pathlib import Path
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from methods.comparison import METHODS  # noqa: E402


class Endpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        content = payload["messages"][-1]["content"]
        prompt = json.loads(content if isinstance(content, str) else content[0]["text"])
        stage = prompt.get("stage", "planning")
        self.server.calls.append(
            (
                stage,
                payload["model"],
                payload.get("service_tier"),
                payload.get("reasoning_effort"),
                self.path,
                self.headers.get("Authorization"),
            )
        )
        if self.server.reject:
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"model access denied"}}')
            return
        slot = self.server.task.startswith("heldout/")
        action = "locate-panel-1-identified" if slot else "set-pose-drive-dir-fwd"
        raw = (
            "vision_verify_indicator('LOCATE_PANEL_1', expected_state='IDENTIFIED')"
            if slot
            else "knob_turn_with_ag95('POSE_DRIVE_DIR', target_state='FWD')"
        )
        if stage in ("translate_goal", "llm3_initial"):
            answer = {
                "goal": {
                    "positive": [prompt["event_map"][action]],
                    "negative": [],
                    "ordered": [],
                }
            }
            if stage == "llm3_initial":
                answer["plan"] = []
        elif stage in ("generate", "refine", "backtrack"):
            answer = {"plan": [action] if prompt["feedback"] else []}
        else:
            single = self.server.method in ("Raw-Manual", "Prompt-Safety")
            answer = {
                "plan": [raw] if single or prompt["verification_feedback"] else []
            }
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps(
                {
                    "id": "live-test-" + str(len(self.server.calls)),
                    "model": "served-test-model",
                    "choices": [
                        {
                            "message": {"content": json.dumps(answer)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"total_tokens": 17},
                }
            ).encode()
        )


class LiveCLI(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Endpoint)
        self.server.reject = False
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def run_cli(self, method, task, *args):
        self.server.method, self.server.task, self.server.calls = method, task, []
        env = dict(
            os.environ,
            OPENAI_API_KEY="test-only",
            OPENAI_BASE_URL=f"http://127.0.0.1:{self.server.server_port}/v1",
        )
        env.pop("OPENAI_MODEL", None)
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT / "generate_task.py"),
                "--live",
                "--task",
                task,
                "--method",
                method,
                *args,
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )

    def test_controllers(self):
        for task, methods in [
            ("engine/L1-01", METHODS),
            (
                "heldout/slot-L1-01",
                ("MaCoPlanner", "LLM3", "ISR-LLM", "Raw-Manual", "Prompt-Safety"),
            ),
        ]:
            for method in methods:
                with self.subTest(task=task, method=method):
                    result = self.run_cli(method, task, "--model", "test-model")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    run = json.loads(result.stdout)
                    self.assertEqual(
                        (run["method"], run["task"], run["mode"], run["model"]),
                        (method, task, "live", "test-model"),
                    )
                    stages = [c[0] for c in self.server.calls]
                    expected = {
                        "LLM3": ["llm3_initial", "backtrack"],
                        "ISR-LLM": ["translate_goal", "generate", "refine"],
                        "Raw-Manual": ["planning"],
                        "Prompt-Safety": ["planning"],
                    }.get(method, ["planning", "planning"])
                    self.assertEqual(stages, expected)
                    for call in self.server.calls:
                        self.assertEqual(
                            call[1:],
                            (
                                "test-model",
                                None,
                                None,
                                "/v1/chat/completions",
                                "Bearer test-only",
                            ),
                        )
                    self.assertEqual(
                        [c["id"] for c in run["api_calls"]],
                        ["live-test-" + str(i + 1) for i in range(len(stages))],
                    )
                    final = run if method == "ISR-LLM" else run["history"][-1]
                    self.assertTrue(
                        final["score"].get("goal", final["score"].get("planning_goal"))
                    )

    def test_provider_error(self):
        self.server.reject = True
        result = self.run_cli("ISR-LLM", "engine/L1-01")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTP 403: model access denied", result.stderr)
        self.assertEqual(self.server.calls[0][1:4], ("gpt-6-luna", "flex", "none"))
        self.assertFalse(result.stdout)
        self.assertNotIn("test-only", result.stderr)


if __name__ == "__main__":
    unittest.main()

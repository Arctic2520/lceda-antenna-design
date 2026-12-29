"""Local protocol fixtures with transport replaced. Never send a prompt or a payment."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import batch  # noqa:E402
import provider_io as api  # noqa:E402
from runner import run, read, save  # noqa:E402

MOCK_ENV = dict(
    ANTENNA_MODEL="test-model",
    ANTENNA_TOKEN="offline-credential-only",
    ANTENNA_CHAT_ENDPOINT="https://fixture.invalid/test",
)
ANSWER = json.dumps(
    dict(
        decision="direct",
        reason="goal_met",
        feed="",
        evidence=["observation.json"],
        basis="measurement",
        worst_db=-12.98153,
        positions=[],
    )
)


def mock_turns(protocol):
    key = "callXYZ"
    common = dict(model="served-alias-1", usage={"input_tokens": 9, "output_tokens": 4})
    if protocol == "chat":
        msg = dict(
            role="assistant",
            content=None,
            reasoning_content="hidden-protocol-blob",
            tool_calls=[
                dict(
                    id=key,
                    type="function",
                    function={"name": "tune", "arguments": "{}"},
                )
            ],
        )
        return [
            common | dict(choices=[dict(message=msg)]),
            common
            | dict(choices=[dict(message=dict(role="assistant", content=ANSWER))]),
        ]
    if protocol == "responses":
        return [
            common
            | dict(
                status="completed",
                output=[
                    dict(type="reasoning", encrypted_content="hidden-protocol-blob"),
                    dict(
                        type="function_call",
                        call_id=key,
                        id="item_3",
                        name="tune",
                        arguments="{}",
                    ),
                ],
            ),
            common
            | dict(
                status="completed",
                output=[
                    dict(
                        type="message",
                        role="assistant",
                        content=[dict(type="output_text", text=ANSWER)],
                    )
                ],
            ),
        ]
    return [
        common
        | dict(
            role="assistant",
            stop_reason="tool_use",
            content=[dict(type="tool_use", name="tune", id=key, input={})],
        ),
        common
        | dict(
            role="assistant",
            stop_reason="end_turn",
            content=[dict(type="text", text=ANSWER)],
        ),
    ]


class Trials(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, MOCK_ENV, clear=False))
        self.enterContext(
            patch(
                "provider_io.request.build_opener",
                side_effect=AssertionError("network disabled"),
            )
        )
        self.matrix = self.root / "matrix"
        batch.freeze(self.matrix, "v2.0")
        self.first = self.matrix / "OpenAI" / "M05-v1-r1"
        self.second = self.matrix / "OpenAI" / "M05-v1-r2"

    def invoke(
        self, folder, iteration=1, provider="OpenAI", protocol="chat", replies=None
    ):
        if replies is None:
            replies = mock_turns(protocol)
        with patch("provider_io.post", side_effect=replies) as post:
            run(
                "M05",
                1,
                folder,
                True,
                iteration=iteration,
                provider=provider,
                protocol=protocol,
            )
        return [args.args[-1] for args in post.call_args_list]

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"), "Optional grade validation"
    )
    def test_protocol_round_trips_and_reconstructed_audits(self):
        for provider, protocol in zip(
            api.PROVIDERS,
            ["responses", "chat", "chat", "chat", "messages"],
            strict=True,
        ):
            with self.subTest(provider=provider):
                folder = self.matrix / provider / "M05-v1-r1"
                first, second = self.invoke(
                    folder, provider=provider, protocol=protocol
                )
                audit = read(folder / "audit.json")
                self.assertEqual(audit["requests"], 2)
                self.assertEqual(audit["tool_calls"], 1)
                self.assertNotIn("hidden-protocol-blob", json.dumps(audit))
                self.assertNotIn(
                    MOCK_ENV["ANTENNA_TOKEN"], json.dumps([audit, first, second])
                )
                if protocol == "chat":
                    self.assertEqual(second["messages"][-1]["tool_call_id"], "callXYZ")
                    self.assertIn("hidden-protocol-blob", json.dumps(second))
                elif protocol == "responses":
                    self.assertIs(first["store"], False)
                    self.assertEqual(second["input"][-1]["call_id"], "callXYZ")
                    self.assertEqual(
                        second["input"][-1]["type"], "function_call_output"
                    )
                else:
                    result = second["messages"][-1]["content"][0]
                    self.assertEqual(
                        (result["type"], result["tool_use_id"]),
                        ("tool_result", "callXYZ"),
                    )
        for p, s in batch.summarize(self.matrix).items():
            self.assertEqual(s["completed"], 1)
            self.assertEqual(s["usage"]["input_tokens"], 18)
            self.assertEqual(s["unstarted"], 90)
            self.assertIsNone(s["scores"])
            self.assertIsNone(s["billing"]["totals"])
            self.assertEqual(s["served_model"], "served-alias-1")

    def test_second_call_failure_preserves_usage_without_credentials_or_prompt(self):
        replies = mock_turns("chat")
        replies[1] = HTTPError(
            MOCK_ENV["ANTENNA_CHAT_ENDPOINT"], 429, MOCK_ENV["ANTENNA_TOKEN"], {}, None
        )
        with self.assertRaisesRegex(RuntimeError, "request_answer"):
            self.invoke(self.first, replies=replies)
        failure = read(self.first / "failure.json")
        self.assertEqual(failure["http_status"], 429)
        self.assertEqual(failure["usage"], [dict(input_tokens=9, output_tokens=4)])
        self.assertEqual(failure["requests"], 2)
        self.assertNotIn("prompt", failure)
        self.assertNotIn(MOCK_ENV["ANTENNA_TOKEN"], json.dumps(failure))
        self.assertFalse((self.first / "grade.json").exists())
        self.second.mkdir()
        row = batch.summarize(self.matrix)["OpenAI"]
        self.assertEqual(
            (row["completed"], row["failed"], row["incomplete"], row["unstarted"]),
            (0, 1, 1, 89),
        )
        self.assertIsNone(row["scores"])
        self.assertEqual(row["billing"]["charges_pending"], 1)
        with self.assertRaises(FileExistsError):
            self.invoke(self.first)
        save(self.first / "grade.json", {})
        with self.assertRaisesRegex(ValueError, "both failure"):
            batch.summarize(self.matrix)

    def test_failed_tool_dispatch_and_incomplete_replies(self):
        for i, protocol in enumerate(api.PROTOCOLS):
            turns = mock_turns(protocol)
            turns[0] = json.loads(json.dumps(turns[0]).replace('"tune"', '"place"'))
            folder = self.root / f"case-{i}"
            with (
                patch("runner.observe") as tool,
                self.assertRaisesRegex(RuntimeError, "read_tool"),
            ):
                self.invoke(folder, protocol=protocol, replies=turns)
            tool.assert_not_called()
            self.assertEqual(read(folder / "failure.json")["requests"], 1)
        a, b = mock_turns("responses")
        for i, second in enumerate(
            (a, b | dict(status="incomplete"), b | dict(model="unexpected"))
        ):
            with self.assertRaisesRegex(RuntimeError, "read_answer"):
                self.invoke(
                    self.root / f"failed-{i}", protocol="responses", replies=[a, second]
                )
        with self.assertRaisesRegex(RuntimeError, "read_tool"):
            self.invoke(self.first, replies=[dict(debug=MOCK_ENV["ANTENNA_TOKEN"])])
        self.assertNotIn(
            MOCK_ENV["ANTENNA_TOKEN"], (self.first / "failure.json").read_text("utf8")
        )

    def test_matrix_identity_is_checked_before_invoking_transport(self):
        with patch("provider_io.post") as post:
            for provider in ("Gemini", None):
                with self.assertRaises(ValueError):
                    run("M05", 1, self.first, True, provider=provider)
            with self.assertRaises(ValueError):
                run("M05", 1, self.first, True, iteration=2, provider="OpenAI")
            post.assert_not_called()
        self.assertFalse(self.first.exists())
        for url in (
            "http://fixture.invalid",
            "https://user:token@fixture.invalid",
            "https://fixture.invalid/?secret=x",
        ):
            with (
                patch.dict(os.environ, {"ANTENNA_CHAT_ENDPOINT": url}),
                self.assertRaises(ValueError),
            ):
                api.connection()

    def test_failed_requests_can_have_real_charges_but_missing_bills_are_unknown(self):
        for n, f in enumerate([self.first, self.second], 1):
            with self.assertRaisesRegex(RuntimeError, "request_tool"):
                self.invoke(f, n, replies=[TimeoutError("demo")])
        rows = [
            dict(
                folder=f.relative_to(self.matrix).as_posix(),
                receipt="line-" + str(i),
                currency="CNY",
                amount=amount,
                record_sha256=hashlib.sha256(
                    (f / "failure.json").read_bytes()
                ).hexdigest(),
            )
            for i, (f, amount) in enumerate(
                zip((self.first, self.second), ("0.1", "0.20"), strict=True)
            )
        ]
        p = self.root / "bills.json"

        def report(items):
            save(
                p,
                dict(
                    snapshot=read(self.matrix / "matrix.json")["snapshot"],
                    charges=items,
                ),
            )
            return batch.summarize(self.matrix, p)["OpenAI"]["billing"]

        one = report(rows[:1])
        self.assertEqual(one["known_charges"], dict(CNY="0.1"))
        self.assertIsNone(one["totals"])
        self.assertEqual(report(rows)["totals"], dict(CNY="0.30"))
        self.assertEqual(
            report([rows[0], rows[1] | dict(currency="USD")])["totals"],
            dict(CNY="0.1", USD="0.20"),
        )
        for bad in [
            dict(receipt=rows[0]["receipt"]),
            dict(folder=rows[0]["folder"]),
            dict(amount="-1.1"),
            dict(amount=0),
            dict(amount="NaN"),
            dict(record_sha256="0" * 64),
            dict(folder="OpenAI/M06-v1-r2"),
        ]:
            with self.assertRaises(ValueError):
                report([rows[0], rows[1] | bad])
        self.assertIsNone(batch.summarize(self.matrix)["OpenAI"]["scores"])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"), "Optional grade validation"
    )
    def test_mixed_versions_wrong_tool_and_lost_usage(self):
        a, b = mock_turns("chat")
        self.invoke(self.first, replies=[a, b | dict(usage=None)])
        self.assertIsNone(
            batch.summarize(self.matrix)["OpenAI"]["usage"]["input_tokens"]
        )
        self.invoke(
            self.second, 2, replies=[t | dict(model="v2") for t in mock_turns("chat")]
        )
        with self.assertRaisesRegex(ValueError, "reported model"):
            batch.summarize(self.matrix)
        audit = read(self.first / "audit.json")
        grade = read(self.first / "grade.json")
        audit["conversation"][2]["tool_calls"][0]["function"]["name"] = "place"
        save(self.first / "audit.json", audit)
        grade["audit_sha256"] = hashlib.sha256(
            (self.first / "audit.json").read_bytes()
        ).hexdigest()
        save(self.first / "grade.json", grade)
        with self.assertRaisesRegex(ValueError, "operation"):
            batch.summarize(self.matrix)

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from src import llm


class LLMRetryTests(unittest.TestCase):
    def test_includes_structured_evidence_in_prompt_and_cache_key(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{"message": {"content": "OK"}}]
        }
        response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch("src.llm.requests.post", return_value=response) as post,
            ):
                llm.ask("Question", evidence_context="Severity: CI")
                llm.ask("Question", evidence_context="Severity: AD")

        self.assertEqual(post.call_count, 2)
        sent_prompts = [
            call.kwargs["json"]["messages"][1]["content"]
            for call in post.call_args_list
        ]
        self.assertIn("Severity: CI", sent_prompts[0])
        self.assertIn("Severity: AD", sent_prompts[1])

    def test_retries_connection_failure_and_caches_success(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{"message": {"content": "OK"}}]
        }
        response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            usage = {}
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch(
                    "src.llm.requests.post",
                    side_effect=[
                        requests.exceptions.ConnectionError("reset"),
                        response,
                    ],
                ) as post,
                patch("src.llm.time.sleep") as sleep,
            ):
                self.assertEqual(llm.ask("test prompt", usage=usage), "OK")
                self.assertEqual(llm.ask("test prompt", usage=usage), "OK")

        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(10)
        self.assertEqual(
            usage,
            {"api_requests": 2, "successful_responses": 1, "cache_hits": 1},
        )

    def test_http_429_fails_fast_and_cools_down_further_requests(self):
        response = Mock()
        response.status_code = 429
        response.headers = {"Retry-After": "900"}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch.object(llm, "_RATE_LIMITED_UNTIL", 0.0),
                patch("src.llm.requests.post", return_value=response) as post,
                patch("src.llm.time.sleep") as sleep,
            ):
                with self.assertRaisesRegex(
                    llm.LLMUnavailableError, "HTTP 429"
                ):
                    llm.ask("test prompt")
                with self.assertRaisesRegex(
                    llm.LLMUnavailableError, "limité"
                ):
                    llm.ask("another prompt")

        post.assert_called_once()
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()

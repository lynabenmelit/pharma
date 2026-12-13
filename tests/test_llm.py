import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from src import llm


class LLMRetryTests(unittest.TestCase):
    def test_sends_json_mode_and_separates_cache_entries(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{
                "message": {"content": '{"tool":"final_answer"}'},
                "finish_reason": "stop",
            }]
        }
        response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch("src.llm.requests.post", return_value=response) as post,
            ):
                llm.ask(
                    "Respond with JSON",
                    response_format={"type": "json_object"},
                )
                llm.ask("Respond with JSON")

        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            post.call_args_list[0].kwargs["json"]["response_format"],
            {"type": "json_object"},
        )
        self.assertNotIn(
            "response_format",
            post.call_args_list[1].kwargs["json"],
        )

    def test_omits_empty_system_prompt_and_disables_reasoning_output(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{
                "message": {"content": "OK"},
                "finish_reason": "stop",
            }]
        }
        response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch("src.llm.requests.post", return_value=response) as post,
            ):
                self.assertEqual(llm.ask("test prompt", system=""), "OK")

        request = post.call_args.kwargs["json"]
        self.assertEqual(
            request["messages"],
            [{"role": "user", "content": "test prompt"}],
        )
        self.assertFalse(request["include_reasoning"])

    def test_retries_empty_completion_with_larger_token_limit(self):
        empty_response = Mock()
        empty_response.status_code = 200
        empty_response.json.return_value = {
            "choices": [{
                "message": {"content": None},
                "finish_reason": "length",
            }]
        }
        empty_response.headers = {}
        successful_response = Mock()
        successful_response.status_code = 200
        successful_response.json.return_value = {
            "choices": [{
                "message": {"content": "OK"},
                "finish_reason": "stop",
            }]
        }
        successful_response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch(
                    "src.llm.requests.post",
                    side_effect=[empty_response, successful_response],
                ) as post,
            ):
                self.assertEqual(llm.ask("test prompt"), "OK")

        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            [
                call.kwargs["json"]["max_completion_tokens"]
                for call in post.call_args_list
            ],
            list(llm.COMPLETION_TOKEN_LIMITS),
        )

    def test_custom_completion_limits_are_sent_and_isolated_in_cache(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{
                "message": {"content": "OK"},
                "finish_reason": "stop",
            }]
        }
        response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch("src.llm.requests.post", return_value=response) as post,
            ):
                llm.ask("short action", completion_token_limits=(512, 1024))
                llm.ask("short action")

        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            post.call_args_list[0].kwargs["json"]["max_completion_tokens"],
            512,
        )
        self.assertEqual(
            post.call_args_list[1].kwargs["json"]["max_completion_tokens"],
            llm.COMPLETION_TOKEN_LIMITS[0],
        )

    def test_persistent_empty_completion_reports_provider_finish_reason(self):
        response = Mock()
        response.status_code = 200
        response.json.return_value = {
            "choices": [{
                "message": {"content": ""},
                "finish_reason": "length",
            }],
            "usage": {"completion_tokens": 4096},
        }
        response.headers = {}

        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "llm_cache.json"
            with (
                patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}),
                patch.object(llm, "CACHE_FILE", cache_path),
                patch("src.llm.requests.post", return_value=response),
            ):
                with self.assertRaisesRegex(
                    llm.LLMUnavailableError,
                    "finish_reason='length'.*completion_tokens=4096",
                ):
                    llm.ask("test prompt")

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

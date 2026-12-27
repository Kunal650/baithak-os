"""Tests for baithak.providers (Wave 3, Task 21/600).

No real network: urllib.request.urlopen is mocked in every HTTP test.
Paid-refusal tests assert urlopen was never called -- the guard must
refuse before any request leaves the machine.

Run:  python -m unittest discover -s app/tests -v
  or: python app/tests/test_providers.py
"""

import io
import json
import os
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # app/

from baithak import providers  # noqa: E402
from baithak.providers import (  # noqa: E402
    BudgetRefused,
    MockProvider,
    OllamaProvider,
    OpenAICompatProvider,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
    make_provider,
)

URL_OPEN = "baithak.providers.urllib_request.urlopen"
MSGS = [{"role": "user", "content": "Namaste, kaise ho?"}]


class FakeResponse:
    def __init__(self, payload):
        if isinstance(payload, (bytes, bytearray)):
            self._raw = bytes(payload)
        else:
            self._raw = json.dumps(payload).encode("utf-8")

    def read(self, size=-1):
        return self._raw if size < 0 else self._raw[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code, body=b'{"error": "nope"}'):
    return urllib.error.HTTPError(
        "http://example.invalid/", code, "err", hdrs=None,
        fp=io.BytesIO(body))


def request_of(call):
    """(url, payload_dict_or_None, timeout, headers) from a urlopen call."""
    request = call.args[0]
    payload = json.loads(request.data) if request.data else None
    headers = {k.lower(): v for k, v in request.header_items()}
    return request.full_url, payload, call.kwargs.get("timeout"), headers


# --------------------------------------------------------------------------
# MockProvider
# --------------------------------------------------------------------------

class TestMockProvider(unittest.TestCase):
    def test_deterministic_same_input_same_text_and_hash(self):
        provider = MockProvider()
        first = provider.chat(MSGS)
        second = provider.chat(MSGS)
        self.assertEqual(first.text, second.text)
        self.assertEqual(first.raw_hash, second.raw_hash)
        self.assertEqual(first.cost_inr, 0.0)
        self.assertEqual(first.cost_class, "free")

    def test_different_input_different_reply(self):
        provider = MockProvider()
        a = provider.generate("pehla sawaal")
        b = provider.generate("dusra sawaal")
        self.assertNotEqual(a.text, b.text)

    def test_reply_admits_it_is_a_mock(self):
        result = MockProvider().generate("hello")
        self.assertIn("[mock]", result.text)
        self.assertIn("not a real model", result.text)

    def test_scripted_response_by_exact_prompt(self):
        provider = MockProvider(responses={"ping": "pong"})
        self.assertEqual(provider.generate("ping").text, "pong")
        self.assertEqual(provider.chat(
            [{"role": "user", "content": "ping"}]).text, "pong")

    def test_hindi_preserved_in_scripted_reply(self):
        provider = MockProvider(responses={"क़िला": "क़िला मज़बूत है।"})
        self.assertEqual(provider.generate("क़िला").text, "क़िला मज़बूत है।")

    def test_health_ok_and_usage_marked_estimated(self):
        provider = MockProvider()
        health = provider.health()
        self.assertTrue(health.ok)
        self.assertEqual(health.models, ("mock-1",))
        result = provider.generate("hello world")
        self.assertTrue(result.usage.estimated)
        self.assertEqual(result.usage.total_tokens,
                         result.usage.prompt_tokens
                         + result.usage.completion_tokens)

    def test_fail_with_raises_and_health_reports_not_ok(self):
        boom = ProviderUnavailable("band hai", "it is down",
                                   provider="mock")
        provider = MockProvider(fail_with=boom)
        self.assertFalse(provider.health().ok)
        with self.assertRaises(ProviderUnavailable):
            provider.generate("hello")

    def test_bad_messages_rejected(self):
        provider = MockProvider()
        for bad in ([], "hello", [{"role": "boss", "content": "x"}],
                    [{"role": "user", "content": "  "}]):
            with self.assertRaises(ValueError):
                provider.chat(bad)


# --------------------------------------------------------------------------
# OllamaProvider (mocked urllib)
# --------------------------------------------------------------------------

class TestOllamaProvider(unittest.TestCase):
    def test_defaults_to_localhost_and_free(self):
        provider = OllamaProvider()
        self.assertEqual(provider.base_url, "http://localhost:11434")
        self.assertEqual(provider.cost_class, "free")

    def test_health_ok_lists_models_and_digests(self):
        payload = {"models": [
            {"name": "llama3.2:3b", "digest": "abc123"},
            {"name": "qwen2.5:1.5b", "digest": "def456"},
            {"bogus": True},
        ]}
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)) as m:
            health = OllamaProvider().health()
        self.assertTrue(health.ok)
        self.assertEqual(health.models, ("llama3.2:3b", "qwen2.5:1.5b"))
        self.assertEqual(health.model_digests["llama3.2:3b"], "abc123")
        url, body, timeout, _ = request_of(m.call_args)
        self.assertEqual(url, "http://localhost:11434/api/tags")
        self.assertIsNone(body)
        self.assertEqual(timeout, 3.0)

    def test_health_down_returns_not_ok_with_mock_suggestion(self):
        with mock.patch(URL_OPEN,
                        side_effect=urllib.error.URLError("refused")):
            health = OllamaProvider().health()
        self.assertFalse(health.ok)
        self.assertEqual(health.models, ())
        self.assertIn("ollama serve", health.detail)
        self.assertIn("MockProvider", health.detail)

    def test_generate_success_payload_and_result(self):
        payload = {"model": "llama3.2:3b", "response": "Namaste!",
                   "prompt_eval_count": 5, "eval_count": 3,
                   "done_reason": "stop"}
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)) as m:
            result = OllamaProvider().generate(
                "Namaste bolo", temperature=0.2, seed=7, timeout_s=30)
        self.assertEqual(result.text, "Namaste!")
        self.assertEqual(result.provider, "ollama")
        self.assertEqual(result.cost_inr, 0.0)
        self.assertEqual(result.usage.total_tokens, 8)
        self.assertFalse(result.usage.estimated)
        self.assertEqual(len(result.raw_hash), 64)
        url, body, timeout, _ = request_of(m.call_args)
        self.assertEqual(url, "http://localhost:11434/api/generate")
        self.assertEqual(body["prompt"], "Namaste bolo")
        self.assertIs(body["stream"], False)
        self.assertEqual(body["options"], {"temperature": 0.2, "seed": 7})
        self.assertEqual(timeout, 30)

    def test_chat_success(self):
        payload = {"model": "llama3.2:3b",
                   "message": {"role": "assistant", "content": "Theek hai"},
                   "prompt_eval_count": 4, "eval_count": 2}
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)) as m:
            result = OllamaProvider().chat(MSGS)
        self.assertEqual(result.text, "Theek hai")
        url, body, _, _ = request_of(m.call_args)
        self.assertEqual(url, "http://localhost:11434/api/chat")
        self.assertEqual(body["messages"], MSGS)

    def test_generate_timeout_is_bilingual_unavailable(self):
        with mock.patch(URL_OPEN, side_effect=TimeoutError("slow")):
            with self.assertRaises(ProviderTimeout) as ctx:
                OllamaProvider().generate("hello", timeout_s=5)
        message = str(ctx.exception)
        self.assertIn("timeout", message)
        self.assertIn("jawab nahi diya", message)     # Hinglish
        self.assertIn("did not answer", message)      # English
        self.assertIn("MockProvider", message)        # fallback suggestion
        self.assertEqual(ctx.exception.fallback, "mock")

    def test_generate_urlerror_timeout_reason(self):
        err = urllib.error.URLError(socket.timeout("timed out"))
        with mock.patch(URL_OPEN, side_effect=err):
            with self.assertRaises(ProviderTimeout):
                OllamaProvider().generate("hello")

    def test_connection_refused_is_unavailable_not_crash(self):
        with mock.patch(URL_OPEN,
                        side_effect=urllib.error.URLError("refused")):
            with self.assertRaises(ProviderUnavailable) as ctx:
                OllamaProvider().generate("hello")
        self.assertNotIsInstance(ctx.exception, ProviderTimeout)
        self.assertIn("connect nahi ho paya", str(ctx.exception))

    def test_404_model_missing_suggests_ollama_list(self):
        with mock.patch(URL_OPEN, side_effect=http_error(404)):
            with self.assertRaises(ProviderUnavailable) as ctx:
                OllamaProvider(model="nahi-hai:9b").generate("hello")
        self.assertIn("ollama list", str(ctx.exception))
        self.assertIn("MockProvider", str(ctx.exception))

    def test_429_is_hard_stop_single_request_no_retry(self):
        with mock.patch(URL_OPEN, side_effect=http_error(429)) as m:
            with self.assertRaises(ProviderRateLimited) as ctx:
                OllamaProvider().generate("hello")
        self.assertEqual(m.call_count, 1)  # exactly one request, no retry
        self.assertTrue(ctx.exception.hard_stop)
        self.assertIn("ruk jao", str(ctx.exception))
        self.assertIn("No retry", str(ctx.exception))

    def test_malformed_json_and_missing_text_refused(self):
        with mock.patch(URL_OPEN, return_value=FakeResponse(b"not json")):
            with self.assertRaises(ProviderUnavailable):
                OllamaProvider().generate("hello")
        with mock.patch(URL_OPEN,
                        return_value=FakeResponse({"model": "x"})):
            with self.assertRaises(ProviderUnavailable):
                OllamaProvider().generate("hello")

    def test_remote_ollama_unknown_refused_before_request(self):
        with mock.patch(URL_OPEN) as m:
            with self.assertRaises(BudgetRefused):
                OllamaProvider(base_url="http://models.example.com:11434")
        m.assert_not_called()

    def test_bad_timeout_and_temperature_rejected(self):
        provider = OllamaProvider()
        with self.assertRaises(ValueError):
            provider.generate("hello", timeout_s=0)
        with self.assertRaises(ValueError):
            provider.generate("hello", temperature=3)


# --------------------------------------------------------------------------
# OpenAICompatProvider + budget guard (mocked urllib)
# --------------------------------------------------------------------------

class TestBudgetGuard(unittest.TestCase):
    def test_unknown_remote_refused_no_request(self):
        with mock.patch(URL_OPEN) as m:
            with self.assertRaises(BudgetRefused) as ctx:
                OpenAICompatProvider("https://api.example.com/v1", "m1")
        m.assert_not_called()
        self.assertEqual(ctx.exception.cost_class, "unknown")
        self.assertTrue(ctx.exception.hard_stop)
        self.assertIn("request bheji hi nahi gayi", str(ctx.exception))
        self.assertIn("MockProvider", str(ctx.exception))

    def test_declared_paid_refused_no_request(self):
        with mock.patch(URL_OPEN) as m:
            with self.assertRaises(BudgetRefused):
                OpenAICompatProvider("https://api.example.com/v1", "m1",
                                     cost_class="paid")
        m.assert_not_called()

    def test_known_paid_host_cannot_be_relabelled_free(self):
        with mock.patch(URL_OPEN) as m:
            with self.assertRaises(BudgetRefused) as ctx:
                OpenAICompatProvider("https://api.openai.com/v1", "gpt-x",
                                     cost_class="free")
        m.assert_not_called()
        self.assertEqual(ctx.exception.cost_class, "paid")

    def test_allow_paid_true_explicitly_permits_paid(self):
        payload = {"model": "gpt-x",
                   "choices": [{"message": {"content": "hi"},
                                "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 2, "completion_tokens": 1,
                             "total_tokens": 3}}
        provider = OpenAICompatProvider(
            "https://api.openai.com/v1", "gpt-x", allow_paid=True)
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)):
            result = provider.generate("hello")
        self.assertEqual(result.text, "hi")
        self.assertEqual(result.cost_class, "paid")
        self.assertIsNone(result.cost_inr)  # unknown, never invented

    def test_guard_rechecked_before_every_request(self):
        provider = OpenAICompatProvider(
            "https://api.example.com/v1", "m1", cost_class="paid",
            allow_paid=True)
        provider.allow_paid = False  # approval withdrawn after construction
        with mock.patch(URL_OPEN) as m:
            with self.assertRaises(BudgetRefused):
                provider.generate("hello")
            with self.assertRaises(BudgetRefused):
                provider.health()
        m.assert_not_called()

    def test_localhost_inferred_free(self):
        provider = OpenAICompatProvider("http://localhost:1234/v1", "local")
        self.assertEqual(provider.cost_class, "free")

    def test_declared_free_remote_allowed(self):
        provider = OpenAICompatProvider(
            "https://free-tier.example.com/v1", "m1", cost_class="free")
        self.assertEqual(provider.cost_class, "free")

    def test_bad_cost_class_rejected(self):
        with self.assertRaises(ValueError):
            OpenAICompatProvider("http://localhost:1234/v1", "m",
                                 cost_class="sasta")


class TestOpenAICompatProvider(unittest.TestCase):
    def setUp(self):
        self.provider = OpenAICompatProvider(
            "http://localhost:1234/v1", "local-model")

    def test_chat_success_payload_headers_and_usage(self):
        payload = {"model": "local-model",
                   "choices": [{"message": {"content": "Jawab hai"},
                                "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 4,
                             "total_tokens": 14}}
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)) as m:
            result = self.provider.chat(MSGS, temperature=0.5, seed=3,
                                        timeout_s=45)
        self.assertEqual(result.text, "Jawab hai")
        self.assertEqual(result.cost_inr, 0.0)
        self.assertEqual(result.usage.total_tokens, 14)
        url, body, timeout, headers = request_of(m.call_args)
        self.assertEqual(url, "http://localhost:1234/v1/chat/completions")
        self.assertEqual(body["model"], "local-model")
        self.assertEqual(body["messages"], MSGS)
        self.assertEqual(body["seed"], 3)
        self.assertEqual(timeout, 45)
        self.assertNotIn("authorization", headers)  # no key, no header

    def test_base_url_suffix_normalized(self):
        provider = OpenAICompatProvider(
            "http://localhost:1234/v1/chat/completions/", "m")
        self.assertEqual(provider.base_url, "http://localhost:1234/v1")

    def test_health_ok_and_down(self):
        payload = {"data": [{"id": "local-model"}, {"id": "dusra"}]}
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)) as m:
            health = self.provider.health()
        self.assertTrue(health.ok)
        self.assertEqual(health.models, ("local-model", "dusra"))
        url, _, _, _ = request_of(m.call_args)
        self.assertEqual(url, "http://localhost:1234/v1/models")
        with mock.patch(URL_OPEN,
                        side_effect=urllib.error.URLError("refused")):
            health = self.provider.health()
        self.assertFalse(health.ok)
        self.assertIn("MockProvider", health.detail)

    def test_429_hard_stop_no_retry(self):
        with mock.patch(URL_OPEN, side_effect=http_error(429)) as m:
            with self.assertRaises(ProviderRateLimited) as ctx:
                self.provider.generate("hello")
        self.assertEqual(m.call_count, 1)
        self.assertTrue(ctx.exception.hard_stop)
        self.assertEqual(ctx.exception.status, 429)
        self.assertIn("key badalna", str(ctx.exception))
        self.assertIn("no key rotation", str(ctx.exception).lower())

    def test_429_on_health_also_hard_stops(self):
        with mock.patch(URL_OPEN, side_effect=http_error(429)):
            with self.assertRaises(ProviderRateLimited):
                self.provider.health()

    def test_timeout_bilingual_with_mock_fallback(self):
        with mock.patch(URL_OPEN, side_effect=socket.timeout("slow")):
            with self.assertRaises(ProviderTimeout) as ctx:
                self.provider.generate("hello", timeout_s=9)
        self.assertIn("9 second", str(ctx.exception))
        self.assertIn("MockProvider", str(ctx.exception))

    def test_missing_choices_refused(self):
        with mock.patch(URL_OPEN, return_value=FakeResponse({"choices": []})):
            with self.assertRaises(ProviderUnavailable):
                self.provider.generate("hello")

    def test_api_key_from_env_sent_but_never_shown(self):
        secret = "sk-test-secret-value"
        with mock.patch.dict(os.environ, {"BAITHAK_TEST_KEY": secret}):
            provider = OpenAICompatProvider(
                "https://free-tier.example.com/v1", "m1",
                cost_class="free", api_key_env="BAITHAK_TEST_KEY")
        self.assertNotIn(secret, repr(provider))
        payload = {"choices": [{"message": {"content": "ok"}}]}
        with mock.patch(URL_OPEN, return_value=FakeResponse(payload)) as m:
            provider.generate("hello")
        _, _, _, headers = request_of(m.call_args)
        self.assertEqual(headers["authorization"], f"Bearer {secret}")
        # Even if the server echoes the key in an error body, redact it.
        body = json.dumps({"error": f"bad key {secret}"}).encode()
        with mock.patch(URL_OPEN, side_effect=http_error(401, body)):
            with self.assertRaises(ProviderUnavailable) as ctx:
                provider.generate("hello")
        self.assertNotIn(secret, str(ctx.exception))
        self.assertIn("[redacted]", str(ctx.exception))


# --------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------

class TestMakeProvider(unittest.TestCase):
    def test_kinds_and_aliases(self):
        self.assertIsInstance(make_provider("mock"), MockProvider)
        self.assertIsInstance(make_provider("ollama"), OllamaProvider)
        self.assertIsInstance(
            make_provider("openai-compat",
                          base_url="http://localhost:1234/v1", model="m"),
            OpenAICompatProvider)

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            make_provider("jaadu")

    def test_factory_still_enforces_budget_guard(self):
        with self.assertRaises(BudgetRefused):
            make_provider("openai_compat",
                          base_url="https://api.openai.com/v1", model="gpt-x")

    def test_module_exports(self):
        for name in ("MockProvider", "OllamaProvider",
                     "OpenAICompatProvider", "ProviderUnavailable",
                     "ProviderRateLimited", "BudgetRefused"):
            self.assertIn(name, providers.__all__)


if __name__ == "__main__":
    unittest.main()

"""Model providers for BaithakOS: mock, Ollama (local), OpenAI-compatible.

Wave 1 architecture §5.2, Wave 3 Task 21/600.  Stdlib only (``urllib``).

Three providers behind one narrow interface -- ``health()``, ``chat()``,
``generate()`` -- so the boss loop never cares which model is behind it:

- ``MockProvider``    deterministic, offline, ₹0.  Powers tests, the demo,
                      and exact replay.  Says it is a mock in every reply.
- ``OllamaProvider``  local Ollama at ``http://localhost:11434`` by default.
                      ₹0 always; no key, no account.
- ``OpenAICompatProvider``
                      any ``/v1/chat/completions`` endpoint (LM Studio,
                      llama.cpp server, a free tier, ...), behind the
                      budget guard below.

Budget guard (architecture principle 5: zero budget is enforced in code,
not in docs):

- Every endpoint has a ``cost_class``: ``"free"``, ``"paid"`` or
  ``"unknown"``.  ``unknown`` is treated as paid.
- Paid/unknown endpoints are *hard-refused before any request is sent*
  unless the caller passes ``allow_paid=True`` explicitly.  There is no
  environment variable or config file that quietly flips this.
- A localhost endpoint is inferred free; a remote endpoint with no
  declared class is inferred ``unknown`` and therefore refused.  A remote
  endpoint the user knows is free must be declared ``cost_class="free"``
  explicitly -- that declaration is the user's free-list.
- Known paid hosts (e.g. ``api.openai.com``) cannot be relabelled
  ``"free"`` to slip past the guard.
- A 429 / quota response is a hard stop (``ProviderRateLimited``): no
  retry, no key rotation, no second account.  Fall back to local/mock or
  park the wave.
- Cost is reported honestly: ₹0 for mock/local/declared-free, ``None``
  (unknown) for an allowed paid call -- never a made-up number.

Failure is honest and bilingual: ``ProviderUnavailable`` carries a plain
Hinglish + English message and always suggests the mock fallback, so a
dead model parks the wave instead of crashing the loop or faking output.

API keys come from an environment variable named by the caller
(``api_key_env``) or an explicit argument; they are never logged, never
put in ``repr``, never included in error messages (server error bodies
are redacted), and never stored in the ledger by this module.

Nothing here retries.  One call = at most one HTTP request.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import time
from dataclasses import dataclass, field
from typing import Mapping, Optional
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

__all__ = [
    "BudgetRefused",
    "ChatResult",
    "Health",
    "Message",
    "MockProvider",
    "OllamaProvider",
    "OpenAICompatProvider",
    "ProviderError",
    "ProviderRateLimited",
    "ProviderTimeout",
    "ProviderUnavailable",
    "Usage",
    "make_provider",
    "COST_CLASSES",
    "KNOWN_PAID_HOSTS",
    "MOCK_FALLBACK_SUGGESTION",
]

COST_CLASSES = ("free", "paid", "unknown")

# Hosts that are paid APIs.  Declaring one of these cost_class="free" does
# not make it free; the guard treats it as paid regardless of the label.
KNOWN_PAID_HOSTS = frozenset({
    "api.openai.com",
    "api.anthropic.com",
    "api.cohere.com",
    "api.mistral.ai",
    "api.together.xyz",
    "api.fireworks.ai",
    "openrouter.ai",
    "api.groq.com",
    "generativelanguage.googleapis.com",
})

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})

MOCK_FALLBACK_SUGGESTION = (
    "Suggestion: mock provider use karo (MockProvider) -- offline hai, "
    "₹0 hai, demo/test chalta rahega. / Use the mock provider "
    "(MockProvider) -- it is offline and free, so the demo/tests keep "
    "running."
)

_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_DEFAULT_TIMEOUT_S = 120.0
_DEFAULT_HEALTH_TIMEOUT_S = 3.0
_ROLES = ("system", "user", "assistant")


# --------------------------------------------------------------------------
# Errors.  Every message is Hinglish first, English second, plain words.
# --------------------------------------------------------------------------

class ProviderError(Exception):
    """Base class for provider failures.  ``hard_stop`` means: do not
    retry this provider in this run; fall back or park the wave."""

    hard_stop = False

    def __init__(self, message: str, *, provider: str = ""):
        super().__init__(message)
        self.provider = provider


class ProviderUnavailable(ProviderError):
    """The provider cannot be used right now (down, timeout, bad reply).

    Carries a bilingual message and always suggests the mock fallback.
    This is a park-the-wave outcome, not a crash and never fake output.
    """

    def __init__(self, reason_hinglish: str, reason_english: str, *,
                 provider: str = "", suggestion: str = ""):
        self.reason = reason_english
        self.suggestion = suggestion or MOCK_FALLBACK_SUGGESTION
        message = (
            f"{reason_hinglish} / {reason_english}\n{self.suggestion}"
        )
        super().__init__(message, provider=provider)
        self.fallback = "mock"


class ProviderTimeout(ProviderUnavailable):
    """The provider did not answer within the timeout."""


class ProviderRateLimited(ProviderUnavailable):
    """HTTP 429 / quota.  Hard stop: no retry, no key tricks, ever."""

    hard_stop = True

    def __init__(self, *, provider: str = "", detail: str = ""):
        extra = f" Server ne kaha: {detail}" if detail else ""
        super().__init__(
            "429 rate limit aa gaya -- yahin ruk jao. Dobara try karna, "
            "key badalna ya dusra account use karna allowed nahi hai."
            + extra,
            "Rate limited (HTTP 429) -- hard stop. No retry, no key "
            "rotation, no second account. Wait for the quota window or "
            "fall back to a local/mock provider.",
            provider=provider,
        )
        self.status = 429


class BudgetRefused(ProviderError):
    """Paid/unknown endpoint refused before any request was sent."""

    hard_stop = True

    def __init__(self, *, provider: str, host: str, cost_class: str):
        self.host = host
        self.cost_class = cost_class
        super().__init__(
            f"Budget guard: '{host}' paid/unknown endpoint hai "
            f"(cost_class={cost_class}), isliye request bheji hi nahi gayi. "
            "Paise kharch karne ki permission nahi hai. / Budget guard: "
            f"'{host}' is a paid/unknown endpoint "
            f"(cost_class={cost_class}), so no request was sent. Spending "
            "is not approved.\n"
            "Suggestion: localhost wala model (Ollama) ya MockProvider "
            "use karo, dono ₹0 hain. Agar ye endpoint sach me free hai to "
            "cost_class='free' explicitly declare karo; paid hai aur user "
            "ne kharch approve kiya hai tabhi allow_paid=True do. / Use a "
            "localhost model (Ollama) or MockProvider, both free. Declare "
            "cost_class='free' explicitly only if this endpoint really is "
            "free; pass allow_paid=True only with the user's explicit "
            "approval to spend.",
            provider=provider,
        )
        self.fallback = "mock"
        self.suggestion = MOCK_FALLBACK_SUGGESTION


# --------------------------------------------------------------------------
# Result shapes (architecture §5.1).
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class Usage:
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    estimated: bool = False


@dataclass(frozen=True)
class ChatResult:
    text: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_s: float = 0.0
    raw_hash: str = ""          # sha256 of the raw response bytes
    cost_class: str = "free"
    cost_inr: Optional[float] = 0.0   # None = unknown, never invented
    finish_reason: Optional[str] = None


@dataclass(frozen=True)
class Health:
    ok: bool
    provider: str
    models: tuple = ()
    detail: str = ""            # bilingual, plain words
    latency_s: float = 0.0
    cost_class: str = "free"
    model_digests: Mapping = field(default_factory=dict)


# --------------------------------------------------------------------------
# Shared helpers.
# --------------------------------------------------------------------------

def _validate_cost_class(cost_class: str) -> str:
    if cost_class not in COST_CLASSES:
        raise ValueError(
            f"cost_class must be one of {COST_CLASSES}, got {cost_class!r}")
    return cost_class


def _host_of(base_url: str) -> str:
    host = urllib_parse.urlparse(base_url).hostname
    if not host:
        raise ValueError(f"base_url has no host: {base_url!r}")
    return host.lower()


def _infer_cost_class(base_url: str, declared: Optional[str]) -> str:
    """Declared class wins, except known paid hosts stay paid and a
    localhost endpoint with no declaration is free.  Remote + undeclared
    is unknown, and unknown is treated as paid by the guard."""
    host = _host_of(base_url)
    if host in KNOWN_PAID_HOSTS:
        return "paid"
    if declared is not None:
        return _validate_cost_class(declared)
    if host in _LOCAL_HOSTS:
        return "free"
    return "unknown"


def _normalize_messages(messages) -> list:
    """Accept dicts, Message objects, or (role, content) pairs; return a
    list of plain dicts.  Worker/model input is untrusted, so validate."""
    if isinstance(messages, (str, bytes)) or not messages:
        raise ValueError("messages must be a non-empty list")
    normalized = []
    for item in messages:
        if isinstance(item, Message):
            role, content = item.role, item.content
        elif isinstance(item, Mapping):
            role, content = item.get("role"), item.get("content")
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            role, content = item
        else:
            raise ValueError(f"bad message shape: {type(item).__name__}")
        if role not in _ROLES:
            raise ValueError(f"role must be one of {_ROLES}, got {role!r}")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("message content must be a non-empty string")
        normalized.append({"role": role, "content": content})
    return normalized


def _validate_call(timeout_s: float, temperature: float) -> None:
    if not isinstance(timeout_s, (int, float)) or timeout_s <= 0:
        raise ValueError("timeout_s must be a positive number")
    if not isinstance(temperature, (int, float)) \
            or not 0.0 <= temperature <= 2.0:
        raise ValueError("temperature must be between 0 and 2")


def _redact(text: str, secret: Optional[str]) -> str:
    if secret and secret in text:
        text = text.replace(secret, "[redacted]")
    return text[:300]


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib_error.URLError):
        return _is_timeout(exc.reason) if isinstance(
            exc.reason, BaseException) else "timed out" in str(exc.reason)
    return False


def _request_json(*, provider: str, method: str, url: str,
                  payload: Optional[dict], headers: dict,
                  timeout_s: float, secret: Optional[str] = None,
                  not_found_hint: str = ""):
    """One HTTP request, JSON in/out.  No retry, ever.

    Returns ``(parsed_json, raw_bytes, latency_s)``.  Raises
    ProviderRateLimited on 429, ProviderTimeout on timeout, and
    ProviderUnavailable (bilingual, mock fallback) on anything else.
    """
    data = None
    req_headers = {"Accept": "application/json", **headers}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    request = urllib_request.Request(
        url, data=data, headers=req_headers, method=method)
    started = time.monotonic()
    try:
        with urllib_request.urlopen(request, timeout=timeout_s) as resp:
            raw = resp.read(_MAX_RESPONSE_BYTES + 1)
    except urllib_error.HTTPError as exc:
        detail = ""
        try:
            detail = _redact(
                exc.read(4096).decode("utf-8", "replace").strip(), secret)
        except Exception:
            detail = ""
        if exc.code == 429:
            raise ProviderRateLimited(
                provider=provider, detail=detail) from None
        hint = not_found_hint if exc.code == 404 else ""
        raise ProviderUnavailable(
            f"Provider ne HTTP {exc.code} diya, jawab nahi mila."
            + (f" Server ne kaha: {detail}" if detail else ""),
            f"Provider returned HTTP {exc.code}; no usable reply."
            + (f" Server said: {detail}" if detail else ""),
            provider=provider,
            suggestion=(hint + "\n" + MOCK_FALLBACK_SUGGESTION)
            if hint else "",
        ) from None
    except (urllib_error.URLError, TimeoutError, socket.timeout,
            ConnectionError, OSError) as exc:
        if _is_timeout(exc):
            raise ProviderTimeout(
                f"Provider ne {timeout_s:g} second me jawab nahi diya "
                "(timeout). Kaam yahin park karo, guess mat karo.",
                f"Provider did not answer within {timeout_s:g}s "
                "(timeout). Park the task; do not guess the output.",
                provider=provider,
            ) from None
        raise ProviderUnavailable(
            "Provider se connect nahi ho paya -- shayad band hai ya "
            "address galat hai.",
            "Could not connect to the provider -- it may be stopped or "
            "the address may be wrong.",
            provider=provider,
        ) from None
    latency = time.monotonic() - started
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise ProviderUnavailable(
            "Provider ka jawab bahut bada hai, suraksha ke liye rok diya.",
            "Provider reply is too large; refused for safety.",
            provider=provider,
        )
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProviderUnavailable(
            "Provider ka jawab samajh nahi aaya (JSON kharab hai). "
            "Us par bharosa mat karo.",
            "Provider reply was not valid JSON. Do not trust it.",
            provider=provider,
        ) from None
    if not isinstance(parsed, dict):
        raise ProviderUnavailable(
            "Provider ka jawab galat shape me hai. Us par bharosa mat karo.",
            "Provider reply had an unexpected shape. Do not trust it.",
            provider=provider,
        )
    return parsed, raw, latency


def _usage_from(prompt_tokens, completion_tokens, total_tokens=None) -> Usage:
    def _int_or_none(value):
        return value if isinstance(value, int) and value >= 0 else None
    prompt = _int_or_none(prompt_tokens)
    completion = _int_or_none(completion_tokens)
    total = _int_or_none(total_tokens)
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    return Usage(prompt_tokens=prompt, completion_tokens=completion,
                 total_tokens=total, estimated=False)


# --------------------------------------------------------------------------
# Mock provider: deterministic, offline, ₹0.
# --------------------------------------------------------------------------

class MockProvider:
    """Scripted stand-in for a real model.  Same input => same text.

    ``responses`` maps an exact prompt (or exact last user message) to the
    reply text.  Unscripted prompts get a deterministic reply carrying the
    prompt hash, clearly labelled ``[mock]`` -- it never pretends to be a
    real model.  ``fail_with`` makes every call raise that exception, so
    the boss loop's fallback path can be tested honestly.
    """

    name = "mock"
    cost_class = "free"

    def __init__(self, responses: Optional[Mapping] = None,
                 model: str = "mock-1",
                 fail_with: Optional[BaseException] = None):
        self.responses = dict(responses or {})
        self.model = model
        self.fail_with = fail_with

    def health(self, timeout_s: float = _DEFAULT_HEALTH_TIMEOUT_S) -> Health:
        return Health(
            ok=self.fail_with is None,
            provider=self.name,
            models=(self.model,),
            detail=("Mock provider ready hai (offline, ₹0). / "
                    "Mock provider is ready (offline, free)."
                    if self.fail_with is None else
                    "Mock provider jaan-boojh kar fail mode me hai. / "
                    "Mock provider is deliberately in fail mode."),
            cost_class=self.cost_class,
        )

    def chat(self, messages, *, model: Optional[str] = None,
             temperature: float = 0.0, seed: Optional[int] = None,
             timeout_s: float = _DEFAULT_TIMEOUT_S) -> ChatResult:
        _validate_call(timeout_s, temperature)
        normalized = _normalize_messages(messages)
        if self.fail_with is not None:
            raise self.fail_with
        canonical = json.dumps(normalized, sort_keys=True,
                               ensure_ascii=False)
        prompt_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        last_user = next(
            (m["content"] for m in reversed(normalized)
             if m["role"] == "user"), "")
        text = self.responses.get(last_user)
        if text is None:
            text = self.responses.get(canonical)
        if text is None:
            text = (
                "[mock] Ye asal model ka jawab nahi hai -- mock provider "
                f"hai (prompt sha256:{prompt_hash[:12]}). "
                "/ This is not a real model reply -- it is the mock "
                "provider."
            )
        prompt_chars = sum(len(m["content"]) for m in normalized)
        usage = Usage(
            prompt_tokens=max(1, prompt_chars // 4),
            completion_tokens=max(1, len(text) // 4),
            estimated=True,
        )
        usage = Usage(usage.prompt_tokens, usage.completion_tokens,
                      usage.prompt_tokens + usage.completion_tokens, True)
        return ChatResult(
            text=text,
            provider=self.name,
            model=model or self.model,
            usage=usage,
            latency_s=0.0,
            raw_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            cost_class=self.cost_class,
            cost_inr=0.0,
            finish_reason="stop",
        )

    def generate(self, prompt: str, **kwargs) -> ChatResult:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be a non-empty string")
        return self.chat([{"role": "user", "content": prompt}], **kwargs)


# --------------------------------------------------------------------------
# Ollama provider: local, ₹0.
# --------------------------------------------------------------------------

class OllamaProvider:
    """Ollama on this machine (default ``http://localhost:11434``).

    A non-localhost ``base_url`` is allowed only when declared
    ``cost_class="free"`` or with ``allow_paid=True`` -- the same budget
    guard as every other endpoint, because a remote box can cost money.
    """

    name = "ollama"

    def __init__(self, base_url: str = "http://localhost:11434",
                 model: str = "llama3.2:3b",
                 cost_class: Optional[str] = None,
                 allow_paid: bool = False):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.allow_paid = allow_paid is True
        self.cost_class = _infer_cost_class(self.base_url, cost_class)
        self._guard()

    def _guard(self) -> None:
        if self.cost_class != "free" and not self.allow_paid:
            raise BudgetRefused(provider=self.name,
                                host=_host_of(self.base_url),
                                cost_class=self.cost_class)

    @property
    def _cost_inr(self) -> Optional[float]:
        return 0.0 if self.cost_class == "free" else None

    def health(self, timeout_s: float = _DEFAULT_HEALTH_TIMEOUT_S) -> Health:
        """Reachable? Which models?  Never raises for a dead server --
        ``ok=False`` with a bilingual detail and the mock suggestion."""
        self._guard()
        started = time.monotonic()
        try:
            parsed, _raw, latency = _request_json(
                provider=self.name, method="GET",
                url=f"{self.base_url}/api/tags", payload=None, headers={},
                timeout_s=timeout_s)
        except ProviderUnavailable as exc:
            return Health(
                ok=False, provider=self.name, models=(),
                detail=(
                    "Ollama nahi mil raha -- shayad band hai. "
                    "`ollama serve` chalao ya mock use karo. / Ollama is "
                    "not reachable -- it may be stopped. Run "
                    "`ollama serve` or use the mock provider.\n"
                    + str(exc)),
                latency_s=time.monotonic() - started,
                cost_class=self.cost_class,
            )
        models, digests = [], {}
        for entry in parsed.get("models") or []:
            if isinstance(entry, dict) and isinstance(entry.get("name"), str):
                models.append(entry["name"])
                if isinstance(entry.get("digest"), str):
                    digests[entry["name"]] = entry["digest"]
        return Health(
            ok=True, provider=self.name, models=tuple(models),
            detail=(f"Ollama chal raha hai, {len(models)} model mile. / "
                    f"Ollama is running, {len(models)} model(s) found."),
            latency_s=latency, cost_class=self.cost_class,
            model_digests=digests,
        )

    def _options(self, temperature, seed):
        options = {"temperature": temperature}
        if seed is not None:
            options["seed"] = seed
        return options

    def _result(self, parsed, raw, latency, model, text) -> ChatResult:
        return ChatResult(
            text=text, provider=self.name,
            model=parsed.get("model") or model,
            usage=_usage_from(parsed.get("prompt_eval_count"),
                              parsed.get("eval_count")),
            latency_s=latency,
            raw_hash=hashlib.sha256(raw).hexdigest(),
            cost_class=self.cost_class, cost_inr=self._cost_inr,
            finish_reason=parsed.get("done_reason"),
        )

    _NOT_FOUND_HINT = (
        "Hint: model shayad download nahi hai -- `ollama list` se check "
        "karo ki model ka naam sahi hai. / The model may not be "
        "downloaded -- check the exact name with `ollama list`.")

    def generate(self, prompt: str, *, model: Optional[str] = None,
                 temperature: float = 0.0, seed: Optional[int] = None,
                 timeout_s: float = _DEFAULT_TIMEOUT_S) -> ChatResult:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be a non-empty string")
        _validate_call(timeout_s, temperature)
        self._guard()
        use_model = model or self.model
        parsed, raw, latency = _request_json(
            provider=self.name, method="POST",
            url=f"{self.base_url}/api/generate",
            payload={"model": use_model, "prompt": prompt, "stream": False,
                     "options": self._options(temperature, seed)},
            headers={}, timeout_s=timeout_s,
            not_found_hint=self._NOT_FOUND_HINT)
        text = parsed.get("response")
        if not isinstance(text, str):
            raise ProviderUnavailable(
                "Ollama ke jawab me text nahi hai. Us par bharosa mat karo.",
                "Ollama reply contained no text. Do not trust it.",
                provider=self.name)
        return self._result(parsed, raw, latency, use_model, text)

    def chat(self, messages, *, model: Optional[str] = None,
             temperature: float = 0.0, seed: Optional[int] = None,
             timeout_s: float = _DEFAULT_TIMEOUT_S) -> ChatResult:
        _validate_call(timeout_s, temperature)
        normalized = _normalize_messages(messages)
        self._guard()
        use_model = model or self.model
        parsed, raw, latency = _request_json(
            provider=self.name, method="POST",
            url=f"{self.base_url}/api/chat",
            payload={"model": use_model, "messages": normalized,
                     "stream": False,
                     "options": self._options(temperature, seed)},
            headers={}, timeout_s=timeout_s,
            not_found_hint=self._NOT_FOUND_HINT)
        message = parsed.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str):
            raise ProviderUnavailable(
                "Ollama ke jawab me text nahi hai. Us par bharosa mat karo.",
                "Ollama reply contained no text. Do not trust it.",
                provider=self.name)
        return self._result(parsed, raw, latency, use_model, text)


# --------------------------------------------------------------------------
# OpenAI-compatible provider: budget-guarded.
# --------------------------------------------------------------------------

class OpenAICompatProvider:
    """Any ``/v1/chat/completions`` endpoint, behind the budget guard.

    ``base_url`` is the API root, e.g. ``http://localhost:1234/v1``
    (LM Studio, inferred free) or a remote free tier declared
    ``cost_class="free"``.  Paid/unknown endpoints are refused in the
    constructor and again before every request, unless
    ``allow_paid=True`` was passed explicitly.

    The API key comes from ``api_key_env`` (an environment variable name,
    preferred) or ``api_key``.  It is sent only as the Authorization
    header to this endpoint and never appears in reprs or errors.
    """

    name = "openai_compat"

    def __init__(self, base_url: str, model: str,
                 cost_class: Optional[str] = None,
                 allow_paid: bool = False,
                 api_key: Optional[str] = None,
                 api_key_env: Optional[str] = None):
        base = base_url.rstrip("/")
        for suffix in ("/chat/completions", "/models"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
        self.base_url = base
        self.model = model
        self.allow_paid = allow_paid is True
        self.cost_class = _infer_cost_class(self.base_url, cost_class)
        if api_key is None and api_key_env:
            api_key = os.environ.get(api_key_env)
        self._api_key = api_key
        self._guard()

    def __repr__(self) -> str:
        return (f"OpenAICompatProvider(base_url={self.base_url!r}, "
                f"model={self.model!r}, cost_class={self.cost_class!r}, "
                f"allow_paid={self.allow_paid!r})")

    def _guard(self) -> None:
        if self.cost_class != "free" and not self.allow_paid:
            raise BudgetRefused(provider=self.name,
                                host=_host_of(self.base_url),
                                cost_class=self.cost_class)

    @property
    def _cost_inr(self) -> Optional[float]:
        return 0.0 if self.cost_class == "free" else None

    def _headers(self) -> dict:
        if self._api_key:
            return {"Authorization": f"Bearer {self._api_key}"}
        return {}

    def health(self, timeout_s: float = _DEFAULT_HEALTH_TIMEOUT_S) -> Health:
        self._guard()
        started = time.monotonic()
        try:
            parsed, _raw, latency = _request_json(
                provider=self.name, method="GET",
                url=f"{self.base_url}/models", payload=None,
                headers=self._headers(), timeout_s=timeout_s,
                secret=self._api_key)
        except ProviderRateLimited:
            raise  # 429 is a hard stop even for a health check.
        except ProviderUnavailable as exc:
            return Health(
                ok=False, provider=self.name, models=(),
                detail=("Endpoint nahi mil raha. / Endpoint is not "
                        "reachable.\n" + str(exc)),
                latency_s=time.monotonic() - started,
                cost_class=self.cost_class,
            )
        models = tuple(
            entry["id"] for entry in parsed.get("data") or []
            if isinstance(entry, dict) and isinstance(entry.get("id"), str))
        return Health(
            ok=True, provider=self.name, models=models,
            detail=(f"Endpoint chal raha hai, {len(models)} model mile. / "
                    f"Endpoint is reachable, {len(models)} model(s) found."),
            latency_s=latency, cost_class=self.cost_class,
        )

    def chat(self, messages, *, model: Optional[str] = None,
             temperature: float = 0.0, seed: Optional[int] = None,
             timeout_s: float = _DEFAULT_TIMEOUT_S) -> ChatResult:
        _validate_call(timeout_s, temperature)
        normalized = _normalize_messages(messages)
        self._guard()
        use_model = model or self.model
        payload = {"model": use_model, "messages": normalized,
                   "temperature": temperature, "stream": False}
        if seed is not None:
            payload["seed"] = seed
        parsed, raw, latency = _request_json(
            provider=self.name, method="POST",
            url=f"{self.base_url}/chat/completions", payload=payload,
            headers=self._headers(), timeout_s=timeout_s,
            secret=self._api_key)
        choices = parsed.get("choices")
        text = finish = None
        if isinstance(choices, list) and choices \
                and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict):
                text = message.get("content")
            finish = choices[0].get("finish_reason")
        if not isinstance(text, str):
            raise ProviderUnavailable(
                "Endpoint ke jawab me text nahi hai. Us par bharosa "
                "mat karo.",
                "Endpoint reply contained no text. Do not trust it.",
                provider=self.name)
        usage_raw = parsed.get("usage") \
            if isinstance(parsed.get("usage"), dict) else {}
        return ChatResult(
            text=text, provider=self.name,
            model=parsed.get("model") or use_model,
            usage=_usage_from(usage_raw.get("prompt_tokens"),
                              usage_raw.get("completion_tokens"),
                              usage_raw.get("total_tokens")),
            latency_s=latency,
            raw_hash=hashlib.sha256(raw).hexdigest(),
            cost_class=self.cost_class, cost_inr=self._cost_inr,
            finish_reason=finish,
        )

    def generate(self, prompt: str, **kwargs) -> ChatResult:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("prompt must be a non-empty string")
        return self.chat([{"role": "user", "content": prompt}], **kwargs)


# --------------------------------------------------------------------------
# Factory for CLI / boss-loop wiring.
# --------------------------------------------------------------------------

def make_provider(kind: str, **kwargs):
    """Build a provider by name: ``mock``, ``ollama``, ``openai_compat``
    (aliases ``openai-compat`` / ``openai``).  Unknown kinds raise
    ValueError; the budget guard still applies inside each provider."""
    normalized = kind.strip().lower().replace("-", "_")
    if normalized == "mock":
        return MockProvider(**kwargs)
    if normalized == "ollama":
        return OllamaProvider(**kwargs)
    if normalized in ("openai_compat", "openai"):
        return OpenAICompatProvider(**kwargs)
    raise ValueError(
        f"unknown provider {kind!r}; use mock, ollama, or openai_compat")

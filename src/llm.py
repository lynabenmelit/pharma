import os, json, time, hashlib, requests
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)

URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-120b"
CACHE_FILE = BASE_DIR / "cache" / "llm_cache.json"
RETRY_WAIT_BUDGET_SECONDS = 60
RATE_LIMIT_COOLDOWN_DEFAULT_SECONDS = 60
_RATE_LIMITED_UNTIL = 0.0


class LLMUnavailableError(RuntimeError):
    """A provider or configuration failure that allows a local-only fallback."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _error_detail(r) -> str:
    """Return Groq's own error message (the body was previously discarded)."""
    try:
        err = r.json().get("error", {})
        return f"{err.get('code', '')} {err.get('message', '')}".strip()
    except Exception:
        return (getattr(r, "text", "") or "")[:300]


def _load():
    try:
        if CACHE_FILE.exists():
            with open(CACHE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return {}


def ask(
    prompt,
    system="Tu es un assistant précis.",
    run=0,
    temperature=0.3,
    usage=None,
    evidence_context="",
):
    global _RATE_LIMITED_UNTIL
    if evidence_context:
        prompt = (
            f"{prompt}\n\n"
            "Éléments structurés vérifiés :\n"
            f"{evidence_context}"
        )
    cache = _load()
    key = hashlib.sha256(
        f"{MODEL}|{system}|{prompt}|{run}|{temperature}".encode()
    ).hexdigest()
    if cache.get(key):
        if usage is not None:
            usage["cache_hits"] = usage.get("cache_hits", 0) + 1
        return cache[key]
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise LLMUnavailableError("GROQ_API_KEY manquante dans .env")
    cooldown_remaining = _RATE_LIMITED_UNTIL - time.monotonic()
    if cooldown_remaining > 0:
        raise LLMUnavailableError(
            "Groq reste limité après HTTP 429; "
            f"nouvel essai possible dans {cooldown_remaining:.0f} secondes.",
            status_code=429,
            retry_after=cooldown_remaining,
        )
    attempts = 5
    retry_waited = 0.0
    for attempt in range(attempts):
        if usage is not None:
            usage["api_requests"] = usage.get("api_requests", 0) + 1
        try:
            r = requests.post(
                URL,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": MODEL, "temperature": temperature,
                      "reasoning_effort": "low",
                      "max_completion_tokens": 1500,
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": prompt}]},
                timeout=60)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as error:
            if attempt == attempts - 1:
                raise LLMUnavailableError(
                    f"Groq request failed after {attempts} network attempts"
                ) from error
            time.sleep(min(10 * (2 ** attempt), 60))
            continue

        if r.status_code == 429:
            retry_after = r.headers.get("Retry-After")
            try:
                delay = max(1.0, float(retry_after))
            except (TypeError, ValueError):
                delay = float(RATE_LIMIT_COOLDOWN_DEFAULT_SECONDS)
            _RATE_LIMITED_UNTIL = time.monotonic() + delay
            raise LLMUnavailableError(
                f"Groq returned HTTP 429 ({_error_detail(r)}). "
                f"Retry after {delay:g} seconds; using local sources meanwhile.",
                status_code=429,
                retry_after=delay,
            )

        if r.status_code >= 500:
            if attempt == attempts - 1:
                raise LLMUnavailableError(
                    f"Groq returned HTTP {r.status_code} after {attempts} attempts.",
                    status_code=r.status_code,
                )
            retry_after = r.headers.get("Retry-After")
            try:
                delay = max(0.0, float(retry_after))
            except (TypeError, ValueError):
                delay = min(10 * (2 ** attempt), 60)
            if retry_waited + delay > RETRY_WAIT_BUDGET_SECONDS:
                raise LLMUnavailableError(
                    f"Groq returned HTTP {r.status_code} and requested a "
                    f"{delay:g}s retry delay (Retry-After: "
                    f"{retry_after or 'not provided'}), exceeding the "
                    f"{RETRY_WAIT_BUDGET_SECONDS}s automatic retry-wait budget. "
                    "Wait for the quota to reset, then rerun the evaluation; "
                    "completed answers are checkpointed."
                )
            print(
                f"Groq returned HTTP {r.status_code}; retrying in {delay:g}s "
                f"(attempt {attempt + 2}/{attempts}).",
                flush=True,
            )
            time.sleep(delay)
            retry_waited += delay
            continue

        if r.status_code >= 400:
            raise LLMUnavailableError(
                f"Groq returned HTTP {r.status_code}: {_error_detail(r)}",
                status_code=r.status_code,
            )
        answer = (r.json()["choices"][0]["message"].get("content") or "").strip()
        if not answer:  # reasoning ate the budget -> never cache an empty answer
            raise LLMUnavailableError(
                "Groq returned an empty answer (reasoning used all tokens).",
                status_code=200,
            )
        cache[key] = answer
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
        if usage is not None:
            usage["successful_responses"] = (
                usage.get("successful_responses", 0) + 1
            )
        return answer
    raise LLMUnavailableError("Groq request failed after all retry attempts")


if __name__ == "__main__":
    print(ask("Réponds juste : OK"))
"""Run from the pharma/ folder:  python diagnose_llm.py
Prints exactly why Groq is not answering."""
import os, sys, socket
from pathlib import Path
import requests
from dotenv import load_dotenv

root = Path(__file__).resolve().parent
env = root / ".env"
print("1) .env file:", env, "->", "FOUND" if env.exists() else "MISSING (check it is not '.env.txt')")
load_dotenv(env, override=True)
key = os.environ.get("GROQ_API_KEY", "")
print("2) GROQ_API_KEY:", "MISSING" if not key else f"set, {len(key)} chars, starts '{key[:4]}'",
      "(should start with 'gsk_', no quotes/spaces)" if key and not key.startswith("gsk_") else "")

try:
    socket.create_connection(("api.groq.com", 443), timeout=10).close()
    print("3) Network to api.groq.com:443 -> OK")
except Exception as e:
    print("3) Network to api.groq.com:443 -> FAILED:", e, "\n   -> blocked/unstable connection: try VPN or other network")
    sys.exit(1)

H = {"Authorization": f"Bearer {key}"}
r = requests.get("https://api.groq.com/openai/v1/models", headers=H, timeout=20)
print("4) Key check (/models) -> HTTP", r.status_code)
if r.ok:
    ids = [m["id"] for m in r.json()["data"]]
    print("   gpt-oss-120b available:", "openai/gpt-oss-120b" in ids)
else:
    print("  ", r.text[:300])

r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers=H, timeout=60, json={
    "model": "openai/gpt-oss-120b", "reasoning_effort": "low", "max_completion_tokens": 300,
    "messages": [{"role": "user", "content": "Réponds juste : OK"}]})
print("5) Chat call -> HTTP", r.status_code)
print("   ", r.text[:500])
for h in ("retry-after", "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens"):
    if h in r.headers: print(f"   {h}: {r.headers[h]}")
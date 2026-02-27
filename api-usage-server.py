#!/usr/bin/env python3
"""
API Usage Dashboard Server — port 7801
Fetches usage data from Anthropic and OpenAI APIs.
Caches responses for 60 seconds.
"""

import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

# ─── Config ───────────────────────────────────────────────────────────────────

PORT = 7801
CACHE_TTL = 60  # seconds

ENV_FILE = os.path.expanduser("~/.openclaw/.env")

# ─── Load env ─────────────────────────────────────────────────────────────────

def load_env(path):
    env = {}
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, _, v = line.partition("=")
                    env[k.strip()] = v.strip()
    except FileNotFoundError:
        pass
    return env

_env = load_env(ENV_FILE)

def get_key(name):
    return os.environ.get(name) or _env.get(name) or ""

# ─── HTTP helpers ──────────────────────────────────────────────────────────────

def fetch_json(url, headers, timeout=10):
    """Returns (status_code, body_dict_or_str)."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"raw": raw}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw}
    except Exception as ex:
        return 0, {"error": str(ex)}

# ─── Anthropic ────────────────────────────────────────────────────────────────

def fetch_anthropic():
    key = get_key("ANTHROPIC_API_KEY")
    if not key:
        return {
            "available": False,
            "error": "ANTHROPIC_API_KEY not set",
            "dashboard_url": "https://console.anthropic.com/settings/usage"
        }

    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }

    today = date.today()
    month_start = today.replace(day=1).isoformat()
    today_str = today.isoformat()

    # Try the organization usage endpoint (admin API key required)
    # Newer endpoint format
    endpoints_to_try = [
        f"https://api.anthropic.com/v1/usage?start_date={month_start}&end_date={today_str}",
        f"https://api.anthropic.com/v1/organizations/usage?start_date={month_start}&end_date={today_str}",
    ]

    last_status = None
    last_body = None

    for url in endpoints_to_try:
        status, body = fetch_json(url, headers)
        last_status = status
        last_body = body
        if status == 200:
            return parse_anthropic_response(body)

    # Handle errors
    if last_status in (401, 403):
        return {
            "available": False,
            "error": "Admin API key required (current key lacks usage permissions)",
            "hint": "Create an Admin API key at console.anthropic.com/settings/api-keys",
            "dashboard_url": "https://console.anthropic.com/settings/usage",
            "http_status": last_status,
        }
    elif last_status == 404:
        return {
            "available": False,
            "error": "Usage API not available for this key type",
            "hint": "Anthropic usage data requires an Admin API key with billing permissions",
            "dashboard_url": "https://console.anthropic.com/settings/usage",
            "http_status": last_status,
        }
    else:
        return {
            "available": False,
            "error": f"API error (HTTP {last_status})",
            "details": str(last_body)[:200],
            "dashboard_url": "https://console.anthropic.com/settings/usage",
            "http_status": last_status,
        }


def parse_anthropic_response(body):
    """Parse a successful Anthropic usage response."""
    # Anthropic usage API structure varies — handle a few formats
    result = {
        "available": True,
        "dashboard_url": "https://console.anthropic.com/settings/usage",
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }

    # Try to extract token counts
    if "data" in body:
        items = body["data"]
        total_input = sum(i.get("input_tokens", 0) for i in items)
        total_output = sum(i.get("output_tokens", 0) for i in items)
        total_tokens = total_input + total_output
        result["input_tokens"] = total_input
        result["output_tokens"] = total_output
        result["total_tokens"] = total_tokens
    elif "total_tokens" in body:
        result["total_tokens"] = body["total_tokens"]
        result["input_tokens"] = body.get("input_tokens", 0)
        result["output_tokens"] = body.get("output_tokens", 0)
    else:
        result["raw"] = body

    # Cost: rough estimate if not provided (Sonnet-level pricing)
    if "total_tokens" in result and "estimated_cost_usd" not in result:
        # ~$0.003 per 1k input, $0.015 per 1k output (Claude Sonnet blended)
        inp = result.get("input_tokens", 0)
        out = result.get("output_tokens", 0)
        result["estimated_cost_usd"] = round((inp / 1000 * 0.003) + (out / 1000 * 0.015), 4)
    elif "estimated_cost_usd" in body:
        result["estimated_cost_usd"] = body["estimated_cost_usd"]

    # Limit
    result["limit_usd"] = body.get("limit_usd") or body.get("quota_usd")

    return result


# ─── OpenAI ───────────────────────────────────────────────────────────────────

def fetch_openai():
    key = get_key("OPENAI_API_KEY")
    if not key:
        return {
            "available": False,
            "error": "OPENAI_API_KEY not set",
            "dashboard_url": "https://platform.openai.com/usage"
        }

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    today = date.today()
    month_start = today.replace(day=1)
    start_ts = int(time.mktime(month_start.timetuple()))
    end_ts = int(time.time())

    result = {
        "dashboard_url": "https://platform.openai.com/usage",
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }

    # Try newer organization usage API
    usage_url = f"https://api.openai.com/v1/organization/usage/completions?start_time={start_ts}&end_time={end_ts}&limit=100"
    status, body = fetch_json(usage_url, headers)

    if status == 200:
        return parse_openai_usage(body, result)

    # Try the legacy billing API
    legacy_url = f"https://api.openai.com/v1/dashboard/billing/usage?start_date={month_start.isoformat()}&end_date={today.isoformat()}"
    status2, body2 = fetch_json(legacy_url, headers)

    if status2 == 200:
        return parse_openai_billing(body2, result)

    # Both failed — figure out why
    if status in (401, 403) or status2 in (401, 403):
        # Check if it's a scope issue
        err_msg = str(body)
        if "api.usage.read" in err_msg or "scope" in err_msg.lower():
            return {
                "available": False,
                "error": "API key missing 'api.usage.read' scope",
                "hint": "Create a new API key at platform.openai.com/api-keys with 'Usage' read permission",
                "dashboard_url": "https://platform.openai.com/usage",
                "http_status": max(status, status2),
            }
        elif "session key" in err_msg.lower():
            return {
                "available": False,
                "error": "Billing API requires browser session (not available via API key)",
                "hint": "Use an Admin API key with usage read scope instead",
                "dashboard_url": "https://platform.openai.com/usage",
                "http_status": max(status, status2),
            }
        else:
            return {
                "available": False,
                "error": "Authentication failed",
                "details": err_msg[:200],
                "dashboard_url": "https://platform.openai.com/usage",
                "http_status": max(status, status2),
            }

    # Try subscription endpoint for quota info
    sub_status, sub_body = fetch_json(
        "https://api.openai.com/v1/dashboard/billing/subscription", headers
    )

    return {
        "available": False,
        "error": f"Usage API unavailable (HTTP {status})",
        "details": str(body)[:300],
        "subscription": sub_body if sub_status == 200 else None,
        "dashboard_url": "https://platform.openai.com/usage",
    }


def parse_openai_usage(body, base):
    """Parse OpenAI organization usage API response."""
    base["available"] = True
    data = body.get("data", [])

    total_input = 0
    total_output = 0
    total_tokens = 0
    models_used = set()

    for bucket in data:
        results = bucket.get("results", [])
        for r in results:
            inp = r.get("input_tokens", 0) or 0
            out = r.get("output_tokens", 0) or 0
            total_input += inp
            total_output += out
            total_tokens += inp + out
            if r.get("model_id"):
                models_used.add(r["model_id"])

    base["input_tokens"] = total_input
    base["output_tokens"] = total_output
    base["total_tokens"] = total_tokens
    base["models"] = list(models_used)[:10]

    # Cost estimate (GPT-4o pricing: ~$2.50/1M input, $10/1M output)
    base["estimated_cost_usd"] = round(
        (total_input / 1_000_000 * 2.50) + (total_output / 1_000_000 * 10.0), 4
    )

    return base


def parse_openai_billing(body, base):
    """Parse OpenAI legacy billing usage response."""
    base["available"] = True
    total_usage_cents = body.get("total_usage", 0)  # in cents
    base["estimated_cost_usd"] = round(total_usage_cents / 100, 4)

    # daily_costs breakdown
    daily = body.get("daily_costs", [])
    total_tokens = 0
    for day in daily:
        for item in day.get("line_items", []):
            # tokens not directly available in billing API
            pass

    base["total_tokens"] = None  # not available in billing API
    base["billing_period"] = {
        "start": body.get("object", ""),
    }

    return base


# ─── Cache ────────────────────────────────────────────────────────────────────

_cache = {}

def get_usage_cached():
    now = time.time()
    cached = _cache.get("usage")
    if cached and (now - cached["ts"]) < CACHE_TTL:
        return cached["data"]

    data = {
        "anthropic": fetch_anthropic(),
        "openai": fetch_openai(),
        "fetched_at": datetime.utcnow().isoformat() + "Z",
        "cache_ttl_seconds": CACHE_TTL,
    }
    _cache["usage"] = {"ts": now, "data": data}
    return data


# ─── HTTP Server ──────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Quieter logs
        print(f"[{self.log_date_time_string()}] {fmt % args}", file=sys.stderr)

    def send_json(self, obj, status=200):
        body = json.dumps(obj, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]

        if path == "/health":
            self.send_json({"status": "ok", "ts": datetime.utcnow().isoformat() + "Z"})

        elif path == "/usage":
            try:
                data = get_usage_cached()
                self.send_json(data)
            except Exception as ex:
                self.send_json({"error": str(ex)}, status=500)

        else:
            self.send_json({"error": "Not found"}, status=404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"🚀 API Usage Server running on http://localhost:{PORT}")
    print(f"   GET /usage  — usage data (cached {CACHE_TTL}s)")
    print(f"   GET /health — health check")
    print(f"   Env file: {ENV_FILE}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 Server stopped.")

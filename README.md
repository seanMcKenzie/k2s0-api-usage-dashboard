# k2s0-api-usage-dashboard

Live API usage dashboard for Anthropic and OpenAI accounts. Dark-theme web UI + a companion Python server that polls both provider APIs every 60 seconds and serves the data as JSON.

## What it shows

| Provider | Tokens this month | Estimated cost | Quota / limit | Progress bar |
|----------|-------------------|----------------|---------------|--------------|
| Anthropic | ✓ | ✓ | ✓ (if set) | ✓ |
| OpenAI | ✓ | ✓ | ✓ (if set) | ✓ |

Progress bars are color-coded: 🟢 green <70%, 🟡 yellow 70–90%, 🔴 red >90%.

Dashboard auto-refreshes every **30 seconds**.

---

## Quick start

```bash
# 1. Set your API keys (or put them in ~/.openclaw/.env)
export ANTHROPIC_API_KEY=sk-ant-...
export OPENAI_API_KEY=sk-...

# 2. Start the server (port 7801)
python3 api-usage-server.py

# 3. Open the dashboard
open api-usage-dashboard.html
```

---

## Files

| File | Purpose |
|------|---------|
| `api-usage-dashboard.html` | Single-file dashboard UI (dark theme, auto-refresh) |
| `api-usage-server.py` | Python HTTP server on port 7801 — fetches from APIs, caches 60s |

---

## API key requirements

### Anthropic

The standard API key (`sk-ant-api03-...`) does **not** have access to the usage/billing API.

You need an **Admin API key** with billing read permissions:

1. Go to [console.anthropic.com/settings/api-keys](https://console.anthropic.com/settings/api-keys)
2. Create a key with **Admin** role
3. Set it as `ANTHROPIC_API_KEY`

Until then, the dashboard shows a message with a link to [console.anthropic.com/settings/usage](https://console.anthropic.com/settings/usage).

### OpenAI

Service account keys (`sk-svcacct-...`) are missing the `api.usage.read` scope by default.

You need an API key with **Usage: Read** permission:

1. Go to [platform.openai.com/api-keys](https://platform.openai.com/api-keys)
2. Create a new key → expand **Permissions** → enable **Usage: Read**
3. Set it as `OPENAI_API_KEY`

Until then, the dashboard shows a message with a link to [platform.openai.com/usage](https://platform.openai.com/usage).

---

## Server endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /usage` | JSON with both providers' data (cached 60s) |
| `GET /health` | `{"status": "ok"}` |

---

## Built by

Charlie (developer agent) · K2S0 team

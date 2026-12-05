# maas-101

**English** | [中文](README-zh.md) | [日本語](README-ja.md)

A **unified integration test bench for every MaaS (Model-as-a-Service) provider**. One directory per provider; credentials live there as `.apikey` and are never committed. A shared OpenAI / Anthropic probe answers, in seconds, *does this key work and what does this model support?* — and emits results you can line up into a capability matrix.

## Layout

```
maas-101/
├── probe.py              # shared probe (stdlib only), used by every provider
└── deepseek/             # one directory per provider
    ├── .apikey           # real credential, mode 600, ignored by .gitignore
    ├── provider.json     # base_url / protocols / default models
    ├── test_api.py       # probe entry point, calls the root probe.py
    └── README.md         # notes and verification record for this provider
```

| File | Committed | Mode | Purpose |
| --- | --- | --- | --- |
| `.apikey` | ❌ **never** | `600` | A single token — no `Bearer` prefix, no quotes; `strip()`ed on read |
| `provider.json` | ✅ | `644` | Declarative config, see below |
| `test_api.py` | ✅ | `644` | Minimal entry point — **no** provider-specific logic here |
| `README.md` | ✅ | `644` | Endpoint, default models, verification record, known pitfalls |

The rule: **a provider directory holds configuration and documentation only; all probe logic lives in the root `probe.py`.** Capability scripts that belong to one provider — such as [Agnes text-to-image](agnes/text2image.py) — may live in that provider's directory, but they still reuse the shared config, credential, and HTTP logic from `probe.py`.

## Adding a provider

Adding a provider takes four steps: create the directory and credential → write `provider.json` → copy the probe entry point → verify it works. Worked example: `deepseek`.

### 1. Create the directory and credential

```bash
PROVIDER=deepseek
mkdir -p "$PROVIDER"
printf '%s' '<key>' > "$PROVIDER/.apikey"
chmod 600 "$PROVIDER/.apikey"
```

Credential lookup order: environment variable `<NAME>_API_KEY` → the shell config named by `key_rc` in `provider.json` (`export KIMI_API_KEY=...` in `~/.zshrc` for [kimi](kimi/README.md)) → `.apikey` in the same directory. The variable name is derived from the directory name (uppercased, `-` → `_`), so `deepseek` → `DEEPSEEK_API_KEY`; override it with the `env` field in `provider.json`.

With `key_rc` the credential stays in the shell config you already maintain, so the provider directory holds no `.apikey` at all.

`.apikey` is a real credential in plaintext; the `**/.apikey` rule in `.gitignore` keeps it out of the repository. Run `git status` before committing to confirm it was not staged. All screen output from `probe.py` masks the key (`sk-xxx...abcd`). Rotating a credential means overwriting the file — no code change needed.

### 2. Write `provider.json`

Probe the real endpoint first:

```bash
curl -H "Authorization: Bearer <key>" https://api.deepseek.com/v1/models
```

A 404 or a console HTML page means the path is wrong: **`base_url` must point at `/v1`**. Then use `supported_endpoint_types` from the model list to decide which protocols to declare.

| Field | Required | Default | Notes |
| --- | --- | --- | --- |
| `name` | ✅ | — | Provider id, matching the directory name |
| `base_url` | ✅ | — | Protocol root **including `/v1`**; the probe appends `/models`, `/chat/completions`, and `/messages` directly, so no trailing slash |
| `protocols` | ⬜ | `["openai"]` | Supports `openai` and `anthropic`; without `--protocol`, all declared protocols run in this order |
| `default_models` | ⬜ | `{}` | Smoke-test model per protocol — pick one cheap, stable model for each |
| `env` | ⬜ | `<NAME>_API_KEY` | Overrides the credential environment variable name |
| `key_rc` | ⬜ | — | Read the key from an `export <ENV>=...` line in a shell config (e.g. `~/.zshrc`), so no credential file lands in the provider directory |

The `deepseek` example ([provider.json](deepseek/provider.json)):

```json
{
  "name": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "protocols": ["openai"],
  "default_models": {
    "openai": "deepseek-flash"
  }
}
```

### 3. Write `test_api.py`

Identical to [deepseek/test_api.py](deepseek/test_api.py); a new provider only changes the directory name in the docstring:

```python
#!/usr/bin/env python3
"""deepseek provider 探针入口；实现见仓库根目录 probe.py。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probe import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(Path(__file__).resolve().parent))
```

### 4. Verify and use

```bash
python3 deepseek/test_api.py                  # list models + smoke-test declared protocols
python3 deepseek/test_api.py --protocol both  # run every declared protocol
python3 deepseek/test_api.py --models         # list models only
python3 deepseek/test_api.py --model deepseek-v4-pro --prompt "hello"
python3 deepseek/test_api.py --json           # JSON only (for the capability matrix)
python3 probe.py deepseek [same flags]        # equivalent form, run from the repo root
```

All three must pass: `--models` returns a list of model IDs (not HTML, not a 404); every declared protocol reports ok; `--json` parses with `json.load` and reports `"ok": true`.

Probe conventions:

- Model listing always goes through the OpenAI-style `GET {base_url}/models` — Anthropic providers try it first too. A failure only warns; it does not abort the run.
- Auth: `Authorization: Bearer` for OpenAI; `x-api-key` plus `anthropic-version: 2023-06-01` for Anthropic.
- Network-layer failures (interrupted TLS, timeout) are retried once; HTTP errors are not retried and echo the first 1200 characters of the response body.
- Exit codes: `0` all checks passed, `1` a check failed, `2` a configuration or credential problem.
- `--models --json` returns the model list only; `ok` then means the list was fetched, and `checks` is an empty array.

`--json` output (keys masked, safe to commit or aggregate):

```json
{
  "provider": "deepseek",
  "base_url": "https://api.deepseek.com/v1",
  "api_key": "sk-xxx...abcd",
  "key_source": "/path/to/deepseek/.apikey",
  "models": ["deepseek-flash", "deepseek-v4-pro"],
  "checks": [
    {
      "protocol": "openai",
      "requested_model": "deepseek-flash",
      "served_model": "deepseek-flash",
      "content": "Available",
      "usage": {"prompt_tokens": 35, "completion_tokens": 23, "total_tokens": 58},
      "ok": true
    }
  ],
  "ok": true
}
```

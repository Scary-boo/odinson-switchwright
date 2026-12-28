"""Pre-flight: are the configured models reachable and listed? Lists models only, so no tokens are used."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

from .config import load_config
from .providers import _OPENER, ProviderError, _check_url, _key


def _get(url, headers):
    _check_url(url)
    with _OPENER.open(urllib.request.Request(url, headers=headers), timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _listed(cfg):
    """Model names a provider offers, or None when this provider type cannot be asked."""
    kind = cfg.get("type")
    if kind == "openai_compat":
        headers = dict(cfg.get("headers") or {})
        key = _key(cfg.get("api_key_env"))
        if key:
            headers["Authorization"] = "Bearer " + key
        data = _get(cfg.get("base_url", "https://api.openai.com/v1").rstrip("/") + "/models", headers)
        return {m["id"] for m in data["data"]}
    if kind == "ollama":
        data = _get(cfg.get("base_url", "http://127.0.0.1:11434").rstrip("/") + "/api/tags", {})
        return {m["name"] for m in data["models"]}
    return None


def cmd_check(args):
    try:
        cfg = load_config(args.config)
    except (ValueError, OSError) as exc:
        print(f"check: {exc}", file=sys.stderr)
        return 1
    seen, bad = {}, 0
    for model in cfg.get("models", []):
        name = model["provider"]
        if name not in seen:
            try:
                seen[name] = (_listed(cfg["providers"][name]), "")
            except urllib.error.HTTPError as exc:
                seen[name] = (None, f"HTTP {exc.code} from the model list")
            except ProviderError as exc:
                seen[name] = (None, exc.message)
            except (OSError, ValueError, KeyError, TypeError):
                seen[name] = (None, "unreachable or unexpected reply")
        names, error = seen[name]
        wanted = model.get("model", model["id"])
        if error:
            status = error
        elif names is None:
            status = "not checked (this provider type has no model list)"
        else:
            status = "listed" if wanted in names else "NOT LISTED"
        bad += bool(error) or status == "NOT LISTED"
        print(f"{model['id']}: {wanted} - {status}")
    return 2 if bad else 0

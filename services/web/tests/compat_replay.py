"""Replay of the saved requests of an older client (contracts/client-v1.json, O6.2; the format is described below).

Used by test_lr6.py and by `experiments/web_lr6.py replay`. Every step is sent with the token of an ordinary
user; the answer must have the expected status, every field of `fields` (a dotted path, `items.0.id`) and,
for `same_id_as`, the id saved earlier. New fields of the answer are allowed: the old client ignores them.
"""

import json
import uuid
from pathlib import Path
from typing import Any

import httpx

FILE = Path(__file__).resolve().parents[3] / "contracts" / "client-v1.json"

_MISSING = object()


def get_path(body: Any, dotted: str) -> Any:
    node = body
    for part in dotted.split("."):
        if isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        elif isinstance(node, dict) and part in node:
            node = node[part]
        else:
            return _MISSING
    return node


def load(path: Path = FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def replay(base: str, token: str, spec: dict | None = None, log=print) -> list[dict]:
    """Send every step; returns [{name, status, ok, problems, body}] and never stops at a failed step."""
    spec = spec or load()
    keys: dict[str, str] = {}
    etags: dict[str, str] = {}
    saved: dict[str, str] = {}
    results = []
    with httpx.Client(base_url=base, timeout=15) as http:
        for step in spec["steps"]:
            path = step["path"]
            for name, value in saved.items():
                path = path.replace("{" + name + "}", value)
            headers = {"Authorization": f"Bearer {token}"}
            if step.get("idempotent"):
                keys[step["name"]] = f"client-v1-{uuid.uuid4()}"
                headers["Idempotency-Key"] = keys[step["name"]]
            if "same_key_as" in step:
                keys[step["name"]] = keys[step["same_key_as"]]
                headers["Idempotency-Key"] = keys[step["name"]]
            if "if_match_from" in step:
                headers["If-Match"] = etags.get(step["if_match_from"], "")
            r = http.request(step["method"], path, json=step.get("body"), headers=headers)
            body = r.json() if r.content else None
            if "etag" in r.headers:
                etags[step["name"]] = r.headers["etag"]
            problems = []
            if r.status_code != step["status"]:
                problems.append(f"status {r.status_code}, expected {step['status']}")
            for field in step.get("fields", []):
                if get_path(body, field) is _MISSING:
                    problems.append(f"no field {field}")
            if "save" in step and isinstance(body, dict) and "id" in body:
                saved[step["save"]] = str(body["id"])
            if "same_id_as" in step and (not isinstance(body, dict) or body.get("id") != saved.get(step["same_id_as"])):
                problems.append(f"id {body.get('id') if isinstance(body, dict) else None} is not {step['same_id_as']}")
            ok = not problems
            log(f"{step['name']:<13} {step['method']:<5} {path:<52} -> {r.status_code} "
                f"{'ok' if ok else 'FAIL: ' + '; '.join(problems)}")
            results.append({"name": step["name"], "status": r.status_code, "ok": ok, "problems": problems,
                            "body": body, "headers": dict(r.headers)})
    return results

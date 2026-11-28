"""Who holds the role of the tariff manager in etcd (O6.1): the owner, the generation (create_revision) and the lease."""

import base64
import json
import urllib.request
from typing import Any

from .. import config


def _etcd(path: str, body: dict[str, Any]) -> dict[str, Any]:
    request = urllib.request.Request(config.ETCD_URL.rstrip("/") + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=2) as reply:
        return json.loads(reply.read() or b"{}")


def read_role() -> dict[str, Any]:
    key = base64.b64encode(config.ROLE_KEY.encode()).decode()
    reply = _etcd("/v3/kv/range", {"key": key})
    kvs = reply.get("kvs", [])
    revision = reply.get("header", {}).get("revision")
    if not kvs:
        return {"owner": None, "generation": None, "lease_ttl_s": config.LEASE_TTL_S, "ttl_left_s": None,
                "etcd_revision": revision}
    kv = kvs[0]
    lease = kv.get("lease", "0")
    ttl = _etcd("/v3/lease/timetolive", {"ID": lease}) if lease != "0" else {}
    return {
        "owner": base64.b64decode(kv.get("value", "")).decode(),
        "generation": str(kv["create_revision"]),
        "lease": lease,
        "lease_ttl_s": int(ttl.get("grantedTTL", config.LEASE_TTL_S)),
        "ttl_left_s": int(ttl["TTL"]) if "TTL" in ttl else None,
        "etcd_revision": revision,
    }

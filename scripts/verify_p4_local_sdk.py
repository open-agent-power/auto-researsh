"""Run the installed SDK HTTP router in a private local runtime."""
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


PORT = int(os.environ.get("AGENT_RUN_PORT", "8080"))
if not 1 <= PORT <= 65535:
    raise ValueError("Set the local runtime port between 1 and 65535.")
BASE = f"http://127.0.0.1:{PORT}"
STAGE = sys.argv[1]
HEADERS = {"Content-Type": "application/json", "x-hw-agentarts-session-id": "p4-local-runtime-session"}


def request(route, payload=None, label=None):
    headers = {**HEADERS, "X-Request-Id": "p4-local-" + STAGE + "-" + label} if label else {}
    body = json.dumps(payload).encode("utf-8") if payload else None
    with urlopen(Request(BASE + route, data=body, headers=headers), timeout=30) as response:
        assert response.status == 200
        return json.load(response)


def invoke(action, request_id, **fields):
    response = request("/invocations", {"schema_version": "0.1", "action": action,
                                       "request_id": request_id, **fields}, action)
    assert response["ok"], response
    assert response["transport"]["platform_trace_verified"] is False
    return response


def main():
    if not __debug__:
        raise RuntimeError("Use the verification script without optimized mode.")
    for attempt in range(40):
        try:
            ping = request("/ping")
        except (URLError, ConnectionError):
            if attempt == 39:
                raise
            time.sleep(.25)
        else:
            break
    create = invoke("create_campaign", "p4-local-create", goal="Inspect the packaged Matbench campaign.",
                    max_trials=1, dataset_id="matbench-steels-v1", policy_kind="external_agent_proposal_v1")
    campaign = create["result"]["campaign_id"]
    state = invoke("campaign_status", "p4-local-read", campaign_id=campaign)
    assert state["result"]["budget"]["consumed_trials"] == 0
    assert state["result"]["trials"] == []
    assert state["result"]["platform_connected"] is False
    root = Path(os.environ["AUTORESEARCH_WORKSPACE"])
    files = {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}
    assert files and not any(path.endswith((".pkl", ".joblib", ".npy")) for path in files)
    print(json.dumps({"ping": ping, "create": create, "status": state, "state_sha256s": files, "uid": os.geteuid(),
                      "sdk": version("agentarts-sdk"), "python": platform.python_version(), "machine": platform.machine(),
                      "numerical": {name: version(name) for name in ("numpy", "scipy", "scikit-learn")}}, indent=2))


if __name__ == "__main__":
    main()

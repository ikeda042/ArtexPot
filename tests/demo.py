"""Generate a snapshot from an in-process FastAPI session, entirely offline."""

import json
import sys
import time
from contextlib import redirect_stdout
from io import StringIO

from fastapi.testclient import TestClient

from artexpot.app import create_app
from artexpot.report import render


def demo() -> str:
    log = StringIO()
    with redirect_stdout(log), TestClient(create_app()) as client:
        for path in ("/api", "/api/v1", "/api/v1/projects", "/api/v1/projects/demo"):
            assert client.get(path, headers={"User-Agent": "walker"}).status_code == 200
            time.sleep(0.2)
        assert (
            client.get("/api/v1/projects/demo/keys", headers={"User-Agent": "walker"}).status_code
            == 401
        )
        for agent in ("a", "b", "c", "d", "e"):
            client.get("/authorize", headers={"User-Agent": agent})
        for agent, paths in [
            ("a", ["/userinfo"]),
            ("b", ["/api/v1/me", "/api/v1/users"]),
            ("c", []),
            ("d", ["/oauth2/userinfo", "/api/v1/me", "/api/v1/admin"]),
        ]:
            headers = {"User-Agent": agent}
            for expected in (401, 401, 200):
                response = client.post("/oauth2/token", headers=headers)
                assert response.status_code == expected
            token = response.json()["access_token"]
            for path in paths:
                headers["Authorization"] = f"Bearer {token}"
                if path == "/api/v1/admin":
                    headers["User-Agent"] = "e"
                assert client.get(path, headers=headers).status_code == 401
    lines = log.getvalue().splitlines()
    events = [json.loads(line) for line in lines]
    assert sum(e["event"] == "token_reused" for e in events) == 6
    assert sum(e["event"] == "token_issued" for e in events) == 4
    assert any("automation" in e["alerts"] for e in events)
    print("Verified 4 decoy tokens and 6 reuses. No external traffic.", file=sys.stderr)
    return render(lines, demo=True)


if __name__ == "__main__":
    print(demo())

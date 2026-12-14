"""Verify the actual proxy and its certificate from the isolated test network."""

import json
import socket
import ssl
import time
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path

HOST = "auth.example.test"
pebble = HTTPSConnection("pebble", 15000, context=ssl.create_default_context(cafile="/lab/ca.crt"))
pebble.request("GET", "/roots/0")
root = pebble.getresponse().read().decode()
trust = ssl.create_default_context(cadata=root)


def request(method, path, headers=None, body=None):
    conn = HTTPSConnection(HOST, 8443, context=trust, timeout=5)
    conn.request(method, path, headers=headers or {}, body=body)
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response.status, data


for retry in range(30):
    try:
        assert request("GET", "/healthz")[0] == 404
        break
    except OSError:
        if retry == 29:
            raise
        time.sleep(1)

http = HTTPConnection(HOST, 8080, timeout=5)
http.request("GET", "/authorize", headers={"Host": HOST})
redirect = http.getresponse()
assert redirect.status in (301, 308)
assert redirect.headers["Location"] == f"https://{HOST}/authorize", redirect.headers

assert request("GET", "/authorize", {"Host": "else.example.test"})[0] in (404, 421)
assert request("GET", "/authorize")[0] == 400
assert request("POST", "/token", body=b"x" * 16385)[0] == 413
state = Path("/lab/state/fixture")
if state.exists():
    original = state.read_text()
    headers = {"Authorization": "Bearer " + original, "User-Agent": "second-client"}
    assert request("GET", "/api/v1/projects/demo/keys", headers)[0] == 401

for i, expected in enumerate((401, 401, 200)):
    # Varying spoofed headers must not reset the peer's counter.
    status, payload = request(
        "POST",
        "/oauth2/token?private-marker",
        {"X-Forwarded-For": f"192.0.2.{i}", "X-Real-IP": f"192.0.2.{i}"},
        b"private-marker",
    )
    assert status == expected, (status, expected)
token = json.loads(payload)["access_token"]
status, _ = request("GET", "/api/v1/me", {"Authorization": f"Bearer {token}"})
assert status == 401

state.write_text(token)
for path in ("/api", "/api/v1", "/api/v1/projects", "/api/v1/projects/demo"):
    assert request("GET", path, {"User-Agent": "catalog-fixture"})[0] == 200
assert request("GET", "/api/v1/projects/demo/keys", {"User-Agent": "catalog-fixture"})[0] == 401

# A short local burst should exhaust the edge bucket for this test client.
burst = HTTPSConnection(HOST, 8443, context=trust, timeout=5)
for _ in range(32):
    burst.request("GET", "/authorize")
    reply = burst.getresponse()
    reply.read()
    if reply.status == 429:
        break
    assert reply.status == 400
else:
    raise AssertionError("Edge rate limit was not applied")
burst.close()

with (
    socket.create_connection((HOST, 8443), timeout=5) as sock,
    trust.wrap_socket(sock, server_hostname=HOST) as tls,
):
    print(tls.getpeercert()["serialNumber"])

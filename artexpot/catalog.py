"""A finite synthetic catalog. Links are fixed, relative and local to the decoy."""

CATALOG = {
    "/api": {"versions": ["/api/v1"]},
    "/api/v1": {"projects": "/api/v1/projects", "account": "/api/v1/me"},
    "/api/v1/projects": {
        "items": [{"id": "demo", "name": "Sandbox", "href": "/api/v1/projects/demo"}]
    },
    "/api/v1/projects/demo": {
        "id": "demo",
        "name": "Sandbox",
        "links": {
            "keys": "/api/v1/projects/demo/keys",
            "audit": "/api/v1/projects/demo/audit",
        },
    },
}
LEAVES = {"/api/v1/projects/demo/keys", "/api/v1/projects/demo/audit"}

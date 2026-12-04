"""The operator UI is served by the API itself (same origin, both instances behind nginx)."""
from fastapi.testclient import TestClient

from adapters.config.loader import load_platform
from adapters.store.memory import MemoryStore
from adapters.wiring import build
from api.main import create_app


def client() -> TestClient:
    return TestClient(create_app(build(load_platform(), store=MemoryStore())))


def test_ui_is_served_and_root_redirects():
    c = client()
    page = c.get("/ui/")
    assert page.status_code == 200 and "Cha-Bagan Ops AI" in page.text
    assert c.get("/ui/app.js").status_code == 200 and c.get("/ui/style.css").status_code == 200
    root = c.get("/", follow_redirects=False)
    assert root.status_code in (302, 307) and root.headers["location"] == "/ui/"


def test_config_view_drives_roles_and_display_timezone():
    body = client().get("/config/view").json()
    assert {"sre_on_call", "platform_engineer", "service_owner", "engineering_manager"} <= set(body["roles"])
    assert body["display_timezone"] == {"name": "BST", "utc_offset_minutes": 360}
    assert body["autonomy"]["default_level"] in ("L0", "L1", "L2", "L3")
    assert "approve_action" in body["permissions"]


def test_ui_escapes_untrusted_text():
    js = client().get("/ui/app.js").text
    assert "function esc(" in js and "innerHTML" in js
    # untrusted record bodies go through textContent, never innerHTML
    assert '$("drawer-body").textContent' in js

import json
from pathlib import Path
import urllib.error
import urllib.request

import pytest


def test_http_management_requires_host_origin_and_private_bearer(tmp_path):
    from aihub.service import serve
    with serve(tmp_path / "data", seed=False) as server:
        local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def post(headers):
            req = urllib.request.Request(server.url + "/api/settings.get", b"{}", {
                "Content-Type":"application/json", **headers})
            return local.open(req,timeout=10)
        for headers in ({}, {"Origin":"https://unrelated.example","Authorization":"Bearer "+server.token},
                        {"Host":"arbitrary.invalid","Authorization":"Bearer "+server.token}):
            with pytest.raises(urllib.error.HTTPError) as err:
                post(headers)
            assert err.value.code in (401,403)
        with post({"Authorization":"Bearer "+server.token}) as res:
            assert json.load(res)["result"]["data_dir"].endswith("data")
        with local.open(server.url + "/") as res:
            assert res.headers["X-Content-Type-Options"] == "nosniff"
            assert "object-src 'none'" in res.headers["Content-Security-Policy"]
            expected = Path(__file__).resolve().parents[1] / "showcase" / "AIHub.html"
            assert res.read() == expected.read_bytes()
        with local.open(server.url + "/manage.html") as res:
            assert b'./app.js' in res.read()


def test_management_request_requires_separate_gui_approval(tmp_path):
    from aihub.service import Hub
    hub = Hub(tmp_path / "empty", seed=False)
    with pytest.raises(PermissionError):
        hub.request("sync_knowledge", {"source":"example-index", "authorized": True})
    with pytest.raises(PermissionError):
        hub.dispatch("settings.save", {"mcp_requests":True})
    hub.dispatch("settings.save", {"mcp_requests":True,"authorized":True})
    ticket = hub.request("enable_skill", {"id":"unknown", "authorized":True})
    assert ticket["state"] == "pending"
    with pytest.raises(PermissionError):
        hub.dispatch("approval.decide", {"id":ticket["id"],"allow":True})
    hub.dispatch("approval.decide", {"id":ticket["id"],"allow":False,"authorized":True})
    assert hub.dispatch("approval.list",{})["items"][0]["state"] == "denied"

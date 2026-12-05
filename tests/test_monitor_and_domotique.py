"""Tests du monitoring système, scan réseau nmap et intégration Home Assistant."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import nmap
import psutil
import requests

from services.monitor_v2 import clear_services_cache, get_web_title, scan_active_services


def test_scan_active_services_deduplicates_before_probing_and_applies_mapping():
    clear_services_cache()
    fake_conns = [
        SimpleNamespace(status="LISTEN", laddr=("0.0.0.0", 8080), pid=101),
        SimpleNamespace(status="LISTEN", laddr=("::", 8080), pid=101),
        SimpleNamespace(status="LISTEN", laddr=("0.0.0.0", 5000), pid=102),  # ignoré
        SimpleNamespace(status="LISTEN", laddr=("0.0.0.0", 22), pid=103),  # ignoré
        SimpleNamespace(status="ESTABLISHED", laddr=("0.0.0.0", 9999), pid=104),
    ]
    fake_proc = MagicMock()
    fake_proc.name.return_value = "nginx"

    with (
        patch("services.monitor_v2.psutil.net_connections", return_value=fake_conns),
        patch("services.monitor_v2.psutil.Process", return_value=fake_proc),
        patch("services.monitor_v2.get_web_title", return_value="Mon App") as title_mock,
    ):
        result = scan_active_services(
            external=True,
            port_mapping={8080: {"host": "home.example.com", "port": 18080, "scheme": "https"}},
            cache_ttl=0.0,
        )

    assert title_mock.call_count == 1  # port 8080 sondé une seule fois malgré IPv4+IPv6
    assert result == [
        {"title": "Mon App", "port": 8080, "url": "https://home.example.com:18080"}
    ]


def test_scan_active_services_handles_access_denied():
    clear_services_cache()
    with patch(
        "services.monitor_v2.psutil.net_connections",
        side_effect=psutil.AccessDenied(pid=1),
    ):
        assert scan_active_services(cache_ttl=0.0) == []


def test_get_web_title_skips_binary_and_bounds_reads():
    binary_resp = MagicMock()
    binary_resp.__enter__.return_value = binary_resp
    binary_resp.headers = {"Content-Type": "application/octet-stream"}
    with patch("services.monitor_v2.requests.get", return_value=binary_resp):
        assert get_web_title(8080) is None

    html_resp = MagicMock()
    html_resp.__enter__.return_value = html_resp
    html_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
    html_resp.encoding = "utf-8"
    html_resp.iter_content.return_value = [b"<html><head><title>  Super\nApp  </title></head></html>"]
    with patch("services.monitor_v2.requests.get", return_value=html_resp):
        assert get_web_title(8080) == "Super App"


def test_domotique_scan_returns_json_when_nmap_missing(auth_client):
    with patch(
        "services.domotique_v2.nmap.PortScanner",
        side_effect=nmap.PortScannerError("nmap program was not found in path"),
    ):
        resp = auth_client.get("/api/domotique/scan")

    assert resp.status_code == 503
    data = resp.get_json()
    assert "nmap" in data["error"].lower()


def test_domotique_scan_handles_empty_hostnames_list(auth_client):
    scanner = MagicMock()
    scanner.scan.return_value = {
        "scan": {
            "192.168.1.10": {"hostnames": [], "status": {"state": "up"}},
            "192.168.1.20": {
                "hostnames": [{"name": "lampe.local"}],
                "status": {"state": "up"},
            },
        }
    }
    with patch("services.domotique_v2.nmap.PortScanner", return_value=scanner):
        resp = auth_client.get("/api/domotique/scan")

    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["count"] == 2
    assert payload["devices"][0] == {"ip": "192.168.1.10", "hostname": "", "state": "up"}
    assert payload["devices"][1]["hostname"] == "lampe.local"


def test_ha_devices_validation_and_error_handling(make_app):
    # Token manquant -> 400 mentionnant .env
    app_no_token = make_app(HA_URL="http://ha.local:8123/", HA_TOKEN="")
    c1 = app_no_token.test_client()
    c1.post("/login", data={"password": "VeryStrongTestPassword!2026"})
    r_missing = c1.get("/api/domotique/ha_devices")
    assert r_missing.status_code == 400
    assert ".env" in r_missing.get_json()["error"]
    assert "config_v2.py" not in r_missing.get_json()["error"]

    # Token configuré + slash final normalisé
    app_ha = make_app(HA_URL="http://ha.local:8123/", HA_TOKEN="secret-ha-token")
    c2 = app_ha.test_client()
    c2.post("/login", data={"password": "VeryStrongTestPassword!2026"})

    ok_resp = MagicMock(status_code=200)
    ok_resp.json.return_value = [
        {"entity_id": "light.salon", "state": "on", "attributes": {"friendly_name": "Salon"}},
        {"entity_id": "automation.nuit", "state": "on", "attributes": {}},
    ]
    with patch("services.domotique_v2.requests.get", return_value=ok_resp) as get_mock:
        r_ok = c2.get("/api/domotique/ha_devices")
    assert r_ok.status_code == 200
    assert get_mock.call_args.args[0] == "http://ha.local:8123/api/states"
    assert r_ok.get_json()["count"] == 1

    # 401 doit mentionner .env, pas config_v2.py
    unauth_resp = MagicMock(status_code=401)
    with patch("services.domotique_v2.requests.get", return_value=unauth_resp):
        r_401 = c2.get("/api/domotique/ha_devices")
    assert r_401.status_code == 401
    assert ".env" in r_401.get_json()["error"]
    assert "config_v2.py" not in r_401.get_json()["error"]

    # Réponse JSON invalide -> 502 propre
    bad_json = MagicMock(status_code=200)
    bad_json.json.side_effect = ValueError("bad json")
    with patch("services.domotique_v2.requests.get", return_value=bad_json):
        assert c2.get("/api/domotique/ha_devices").status_code == 502

    # Timeout -> 504 propre
    with patch(
        "services.domotique_v2.requests.get",
        side_effect=requests.exceptions.Timeout("slow"),
    ):
        assert c2.get("/api/domotique/ha_devices").status_code == 504

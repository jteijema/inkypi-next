import sys
from datetime import datetime

import pytest

from config import Config
from model import PluginInstance, RefreshInfo
from version import VERSION


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["inkypi", "--dev"])
    from inkypi import app
    device = Config()
    device.current_image_file = str(tmp_path / "frame.png")
    device.config_file = str(tmp_path / "device.json")
    monkeypatch.setitem(app.config, "DEVICE_CONFIG", device)
    monkeypatch.setitem(app.config, "TESTING", True)
    return app.test_client()


@pytest.mark.parametrize("path", ["/", "/settings", "/playlist", "/api-keys", "/plugin/calendar"])
def test_version_and_navigation(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert f"Frame v{VERSION}" in response.text
    assert '<nav aria-label="Main">' in response.text


def test_dashboard_first_run_and_saved_calendar(client):
    assert "Set up calendar" in client.get("/").text
    device = client.application.config["DEVICE_CONFIG"]
    now = datetime.now().astimezone().isoformat()
    item = PluginInstance("calendar", "Agenda", {"calendarURLs[]": ["private-feed"]},
                          {"interval": 900}, now)
    device.playlist_manager.get_playlist("Default").plugins.append(item)
    device.refresh_info = RefreshInfo("Playlist", "calendar", now, "hash", "Default", "Agenda")
    panel = client.get("/display-panel").text
    assert "Edit Agenda" in panel and "Refresh now" in panel
    assert "private-feed" not in panel
    playlist = client.get("/playlist").text
    assert "00:00–24:00" in playlist and "limits the 15 min setting" in playlist
    device.playlist_manager.delete_playlist("Default")
    assert "Refresh now" not in client.get("/display-panel").text


@pytest.mark.parametrize("start,end,status", [
    ("24:00", "12:00", 400), ("12:00", "12:00", 400), ("09:75", "10:00", 400),
    ("20:30", "08:00", 200), ("00:00", "24:00", 200),
])
def test_playlist_windows(client, start, end, status):
    result = client.post("/create_playlist", json={
        "playlist_name": "Evening", "start_time": start, "end_time": end,
    })
    assert result.status_code == status

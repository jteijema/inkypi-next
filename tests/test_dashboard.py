import sys
from datetime import datetime
from threading import Event
from unittest.mock import Mock

import pytest
from PIL import Image

from config import Config
from model import PluginInstance, RefreshInfo
from version import VERSION
from refresh_task import RefreshTask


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
    assert f"InkyPi Next <small>v{VERSION}</small>" in response.text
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


@pytest.mark.parametrize("fail", [False, True])
def test_refresh_returns_before_panel_finishes(client, monkeypatch, tmp_path, fail):
    entered, release = Event(), Event()

    def blocked_display(*args, **kwargs):
        entered.set()
        assert release.wait(5), "HTTP request blocked on the display"
        if fail:
            raise RuntimeError("Panel offline")

    device = client.application.config["DEVICE_CONFIG"]
    device.plugin_image_dir = tmp_path
    now = datetime.now().astimezone().isoformat()
    device.refresh_info = RefreshInfo("Playlist", "calendar", now, "old", "Default", "Agenda")
    device.playlist_manager.get_playlist("Default").plugins.append(
        PluginInstance("calendar", "Agenda", {}, {"interval": 900}, now)
    )
    plugin = Mock(config={})
    plugin.generate_image.return_value = Image.new("RGB", (8, 8), "blue")
    monkeypatch.setattr("refresh_task.get_plugin_instance", lambda _: plugin)
    task = RefreshTask(device, Mock(display_image=blocked_display))
    monkeypatch.setitem(client.application.config, "REFRESH_TASK", task)
    task.start()
    try:
        if fail:
            result = client.post("/update_now", data={"plugin_id": "calendar"})
        else:
            result = client.post("/display_plugin_instance", json={
                "playlist_name": "Default", "plugin_id": "calendar", "plugin_instance": "Agenda",
            })
        assert result.status_code == 202
        location = result.headers["Location"]
        assert result.json["status_url"] == location
        assert entered.wait(2)
        assert client.get(location).json["status"] == "running"
        assert "Refreshing the frame" in client.get("/").text
        assert client.get("/settings").status_code == 200
        task.signal_config_change()
        assert client.post("/update_now", data={"plugin_id": "calendar"}).status_code == 409
        assert not release.is_set() and task.busy
        release.set()
        with task.condition:
            assert task.condition.wait_for(lambda: not task.busy, timeout=2)
        assert client.get(location).json["status"] == ("failed" if fail else "complete")
        assert client.get("/api/refresh/expired").status_code == 404
        plugin.generate_image.assert_called_once()
    finally:
        release.set()
        task.stop()

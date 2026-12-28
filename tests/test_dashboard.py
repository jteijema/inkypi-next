from datetime import datetime
from io import BytesIO
from pathlib import Path
import os
from threading import Event
from unittest.mock import Mock

import pytest
from PIL import Image

from inkypi import create_app
from model import PluginInstance, RefreshInfo
from version import VERSION
from refresh_task import RefreshTask


@pytest.fixture
def client(tmp_path):
    app = create_app(dev_dir=tmp_path)
    app.testing = True
    return app.test_client()


def test_dev_server_isolates_settings_and_keys(client, tmp_path, monkeypatch):
    device = client.application.config["DEVICE_CONFIG"]
    monkeypatch.setenv("DEMO_KEY", "host")
    assert device.load_env_key("DEMO_KEY") is None
    response = client.post("/api-keys/save", json={"entries": [{"key": "DEMO_KEY", "value": "mock"}]})
    assert response.status_code == 200
    assert device.env_file == tmp_path / ".env"
    assert device.load_env_key("DEMO_KEY") == "mock"
    assert os.environ["DEMO_KEY"] == "host"
    device.update_config({"name": "Test", "display_type": "inky"})
    other = create_app(dev_dir=tmp_path).config["DEVICE_CONFIG"]
    assert other.get_config("name") == "Test"
    assert other.get_config("display_type") == "mock"
    assert other.current_image_file.parent == tmp_path


def test_offline_clock_reaches_mock_panel(client, tmp_path):
    task = client.application.config["REFRESH_TASK"]
    # Keep the scheduler asleep so the manual request owns the first refresh.
    task.device_config.refresh_info.refresh_time = datetime.now().astimezone().isoformat()
    task.start()
    try:
        response = client.post("/update_now", data={
            "plugin_id": "clock", "selectedClockFace": "Digital Clock",
        })
        assert response.status_code == 202
        with task.condition:
            assert task.condition.wait_for(lambda: not task.busy, timeout=5)
        assert client.get(response.headers["Location"]).json["status"] == "complete"
        assert client.get("/api/current_image").mimetype == "image/png"
        with Image.open(tmp_path / "output" / "latest.png") as preview:
            assert preview.size == (800, 480)
            low, high = preview.convert("L").getextrema()
            assert low < high
    finally:
        task.stop()


def test_dev_server_blocks_power_controls(client, monkeypatch):
    system = Mock()
    monkeypatch.setattr("blueprints.settings.os.system", system)
    assert "handleShutdown(true)" not in client.get("/settings").text
    for reboot in (True, False):
        assert client.post("/shutdown", json={"reboot": reboot}).status_code == 403
    system.assert_not_called()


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
    editor = client.get("/plugin/calendar?instance=Agenda").text
    assert "Preview in browser" in editor and "Show once on display" in editor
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
        assert client.get("/api/refresh").json["phase"] == "display"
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


@pytest.mark.parametrize("fail", [False, True])
def test_preview_is_temporary_and_leaves_display_untouched(client, monkeypatch, fail):
    task = client.application.config["REFRESH_TASK"]
    device = task.device_config
    device.refresh_info.refresh_time = datetime.now().astimezone().isoformat()
    device.write_config()
    before = device.config_file.read_bytes()
    device.current_image_file.write_bytes(b"existing")
    display = Mock()
    monkeypatch.setattr(task.display_manager, "display_image", display)
    entered, release = Event(), Event()
    files = []

    def render(settings, config):
        files.append(Path(settings["imageFiles[]"][0]))
        assert files[0].read_bytes() == b"test upload"
        entered.set()
        assert release.wait(5)
        if fail:
            raise RuntimeError("private feed")
        return Image.new("RGB", (800, 480), "blue")

    monkeypatch.setattr("refresh_task.get_plugin_instance", lambda _: Mock(generate_image=render))
    task.start()
    try:
        response = client.post("/preview", data={
            "plugin_id": "image_upload", "imageFiles[]": (BytesIO(b"test upload"), "test.png")
        })
        assert response.status_code == 202
        url = response.json["status_url"]
        activity = "/api/refresh?preview=" + url.split("/")[-1]
        assert entered.wait(2)
        assert client.get(activity).json["phase"] == "preview"
        assert client.post("/update_now", data={"plugin_id": "clock"}).status_code == 409
        assert client.get(url + "/preview").status_code == 404
        release.set()
        with task.condition:
            assert task.condition.wait_for(lambda: not task.busy, timeout=3)
        assert client.get(activity).json == {
            "phase": None, "preview": "failed" if fail else "complete", "failed": False
        }
        result = client.get(url + "/preview")
        if fail:
            assert result.status_code == 404
        else:
            assert result.cache_control.no_store
            assert Image.open(BytesIO(result.data)).size == (800, 480)
            monkeypatch.setattr("refresh_task.monotonic", lambda: float("inf"))
            assert client.get(url + "/preview").status_code == 404
        assert not files[0].exists()
        display.assert_not_called()
        assert device.config_file.read_bytes() == before
        assert device.current_image_file.read_bytes() == b"existing"
    finally:
        release.set()
        task.stop()

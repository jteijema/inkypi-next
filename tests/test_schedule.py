import json
from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import Mock

import pytest
import pytz
from PIL import Image

from config import Config
from inkypi import create_app
from model import PluginInstance
from refresh_task import RefreshTask


@pytest.fixture
def client(tmp_path):
    app = create_app(dev_dir=tmp_path)
    app.testing = True
    return app.test_client()


def save_clock(client):
    response = client.post("/add_plugin", data={
        "plugin_id": "clock", "selectedClockFace": "Digital Clock",
        "refresh_settings": json.dumps({"refreshType": "save", "instance_name": "Desk"}),
    })
    assert response.status_code == 200


def test_new_frame_edits_and_removes_times_without_deleting_items(client, tmp_path):
    assert "Save and schedule" in client.get("/plugin/clock").text
    assert "Advance playlist every" not in client.get("/settings").text
    assert client.post("/save_settings", data={"timezoneName": "UTC", "timeFormat": "24h"}).status_code == 200
    save_clock(client)
    hourly = dict(action="save", item="clock:Desk", repeat="hourly", minute="05")
    daily = dict(action="save", item="clock:Desk", repeat="daily", time="07:05")
    for data in [hourly, daily]:
        assert client.post("/schedule", data=data).status_code == 303
        assert client.post("/schedule", data=data).status_code == 400
    for data in [dict(hourly, minute="60"), dict(daily, time="24:00"),
                 dict(hourly, item="clock:Missing", minute="03"), dict(daily, repeat="weekly")]:
        assert client.post("/schedule", data=data).status_code == 400
    assert client.post("/schedule", data=dict(hourly, edit="07:05")).status_code == 400
    assert client.post("/schedule", data=dict(hourly, edit=":05", minute="45")).status_code == 303
    page = client.get("/schedule").text
    assert "Every hour at :45" in page and "Daily at 07:05" in page
    assert "Next: Desk" in client.get("/display-panel").text
    item = dict(playlist_name="Default", plugin_id="clock", plugin_instance="Desk")
    assert client.post("/delete_plugin_instance", json=item).status_code == 400
    for key in [":45", "07:05"]:
        assert client.post("/schedule", data=dict(action="remove", edit=key)).status_code == 303
    manager = Config(dev_dir=tmp_path).playlist_manager
    assert manager.uses_schedule and not manager.schedule
    assert manager.find_plugin("clock", "Desk").settings["selectedClockFace"] == "Digital Clock"
    assert client.post("/delete_plugin_instance", json=item).status_code == 200


def test_existing_frame_keeps_playlists_until_activation(client, tmp_path):
    device = client.application.config["DEVICE_CONFIG"]
    group = device.playlist_manager.playlists[0]
    group.plugins.append(PluginInstance("calendar", "Agenda", {"url": "private-feed"}, {"interval": 900}))
    old = group.to_dict()
    assert "Manage playlists" in client.get("/schedule").text
    assert "Advance playlist every" in client.get("/settings").text
    assert client.post("/schedule", data={"action": "activate"}).status_code == 400
    draft = dict(action="save", item="calendar:Agenda", repeat="daily", time="07:00")
    assert client.post("/schedule", data=draft).status_code == 303
    assert not Config(dev_dir=tmp_path).playlist_manager.uses_schedule
    assert "private-feed" not in client.get("/schedule").text
    assert client.post("/schedule", data={"action": "activate"}).status_code == 303
    manager = Config(dev_dir=tmp_path).playlist_manager
    assert manager.uses_schedule and manager.schedule == {"07:00": ["calendar", "Agenda"]}
    assert manager.playlists[0].to_dict() == old
    assert "Refresh schedule" not in client.get("/plugin/calendar?instance=Agenda").text
    assert "Advance playlist every" not in client.get("/settings").text


def test_next_entry_obeys_daily_override_and_daylight_saving(tmp_path):
    manager = Config(dev_dir=tmp_path).playlist_manager
    group = manager.playlists[0]
    group.plugins = [PluginInstance("clock", name, {}, {}) for name in ["Regular", "Special"]]
    manager.schedule = {":00": ["clock", "Regular"], "03:00": ["clock", "Special"]}
    zone = pytz.timezone("Europe/Amsterdam")
    before = zone.localize(datetime(2026, 3, 29, 1, 59))
    when, item = manager.next_entry(before)
    assert when.hour == 3 and item.name == "Special"
    assert manager.next_entry(when)[1].name == "Regular"
    manager.schedule.pop(":00")
    following, item = manager.next_entry(when)
    assert following.day == 30 and following.hour == 3


def test_worker_uses_wall_time_forces_fresh_content_and_resumes_once(tmp_path, monkeypatch):
    device = Config(dev_dir=tmp_path)
    manager = device.playlist_manager
    manager.schedule_enabled = True
    manager.schedule = {":00": ["clock", "Regular"], "07:00": ["clock", "Special"]}
    group = manager.playlists[0]
    now = datetime(2026, 12, 30, 7, 0, 15, tzinfo=timezone.utc)
    plugin = Mock(config={})
    rendered = Event()

    def generate(settings, config):
        rendered.set()
        return Image.new("RGB", (8, 8), "blue")

    plugin.generate_image.side_effect = generate
    monkeypatch.setattr("refresh_task.get_plugin_instance", lambda _: plugin)
    for name in ["Regular", "Special"]:
        item = PluginInstance("clock", name, {"name": name}, {"interval": 86400}, now.isoformat())
        group.plugins.append(item)
        Image.new("RGB", (8, 8), "red").save(device.plugin_image_dir / item.get_image_path())
    task = RefreshTask(device, Mock())
    task._get_current_datetime = lambda: now
    task.start()
    try:
        assert rendered.wait(2)
    finally:
        task.stop()
    plugin.generate_image.assert_called_once_with({"name": "Special"}, device)
    assert group.current_plugin_index is None
    reloaded = Config(dev_dir=tmp_path)
    task = RefreshTask(reloaded, Mock())
    task._get_current_datetime = lambda: now
    checked = Event()
    lookup = reloaded.playlist_manager.scheduled_item

    def observed(when):
        checked.set()
        return lookup(when)

    reloaded.playlist_manager.scheduled_item = observed
    rendered.clear()
    task.start()
    try:
        assert checked.wait(2)
        with task.condition:
            assert not task.busy
            now += timedelta(hours=1)
        task.signal_config_change()
        assert rendered.wait(2)
    finally:
        task.stop()
    assert plugin.generate_image.call_count == 2
    plugin.generate_image.assert_called_with({"name": "Regular"}, reloaded)

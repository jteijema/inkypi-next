from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import Mock

import pytest
import pytz
from PIL import Image

from config import Config
from inkypi import create_app
from model import PluginInstance
from refresh_task import ManualRefresh, RefreshTask
from weekly_schedule import active_rule, check_exception, next_update


MONDAY = datetime(2026, 12, 28, tzinfo=timezone.utc)
DEFAULT = {"item": ["calendar", "Agenda"], "interval": 15}
NIGHT = {"id": "night", "item": ["clock", "Night"], "interval": 5,
         "days": [4, 6], "start": "23:00", "end": "06:00"}
MORNING = {"id": "morning", "item": ["clock", "Morning"], "interval": 90,
           "days": [0], "start": "06:00", "end": "07:00"}
SCHEDULE = {"default": DEFAULT, "exceptions": [NIGHT, MORNING]}


def checkpoint(when, rule):
    return {"minute": int(when.timestamp()) // 60, "rule": rule}


@pytest.mark.parametrize("day,hour,minute,rule", [
    (4, 22, 59, DEFAULT), (4, 23, 0, NIGHT), (5, 5, 59, NIGHT),
    (5, 6, 0, DEFAULT), (5, 23, 30, DEFAULT), (6, 23, 0, NIGHT),
    (0, 0, 0, NIGHT), (0, 5, 59, NIGHT), (0, 6, 0, MORNING),
    (0, 7, 0, DEFAULT), (1, 6, 0, DEFAULT),
])
def test_start_days_including_sunday_night(day, hour, minute, rule):
    when = MONDAY + timedelta(days=day, hours=hour, minutes=minute)
    assert active_rule(SCHEDULE, when) == rule


def test_back_to_back_is_valid_but_overnight_conflicts_name_the_item():
    check_exception(MORNING, [NIGHT])
    check_exception(dict(MORNING, start="06:01"), [NIGHT, MORNING])
    for candidate in (dict(MORNING, start="05:59"), dict(MORNING, days=[6], start="22:00", end="00:00"),
                      dict(MORNING, days=[5], start="01:00", end="03:00")):
        with pytest.raises(ValueError, match="Night"):
            check_exception(candidate, [NIGHT])


def test_upcoming_refresh_obeys_interval_transition_and_missed_boundary():
    before = MONDAY - timedelta(hours=1, minutes=2)
    assert next_update(SCHEDULE, before, None) == (before, DEFAULT)
    night = MONDAY - timedelta(hours=1)
    assert next_update(SCHEDULE, before, checkpoint(before, DEFAULT)) == (night, NIGHT)
    assert next_update(SCHEDULE, night, checkpoint(night, NIGHT)) == (night + timedelta(minutes=5), NIGHT)
    morning = MONDAY + timedelta(hours=6)
    assert next_update(SCHEDULE, morning, checkpoint(morning, MORNING)) == (morning + timedelta(hours=1), DEFAULT)
    after = morning + timedelta(hours=1, minutes=2)
    assert next_update(SCHEDULE, after, checkpoint(morning, MORNING)) == (after, DEFAULT)
    long = dict(DEFAULT, interval=1440)
    schedule = dict(SCHEDULE, default=long)
    assert next_update(schedule, after, checkpoint(before, long)) == (after, long)


@pytest.mark.parametrize("date,expected_hour", [("2026-03-29T01:58", 3), ("2026-10-25T02:58", 2)])
def test_refresh_counts_real_minutes_across_clock_changes(date, expected_hour):
    zone = pytz.timezone("Europe/Amsterdam")
    now = zone.localize(datetime.fromisoformat(date), is_dst=True)
    when, rule = next_update(SCHEDULE, now, checkpoint(now, DEFAULT))
    assert rule == DEFAULT
    assert when.hour == expected_hour and when.minute == 13
    assert when.timestamp() == now.timestamp() + 900


@pytest.fixture
def client(tmp_path):
    app = create_app(dev_dir=tmp_path)
    app.testing = True
    device = app.config["DEVICE_CONFIG"]
    group = device.playlist_manager.playlists[0]
    group.plugins = [PluginInstance("calendar", "Agenda", {"url": "private-feed"}, {"interval": 900}),
                     PluginInstance("clock", "Night", {}, {}), PluginInstance("clock", "Morning", {}, {})]
    return app.test_client()


def set_default(client, **changes):
    return client.post("/schedule", data={"action": "default", "item": "calendar:Agenda",
                                          "interval": "15", **changes})


def exception(client, **changes):
    return client.post("/schedule", data={"action": "exception", "exception": "new", "item": "clock:Night",
                                          "interval": "5", "start": "23:00", "end": "06:00",
                                          "days": ["4", "6"], **changes})


def test_full_thursday_and_friday_include_the_last_minute_and_return_saturday(client, tmp_path):
    assert set_default(client).status_code == 303
    assert exception(client, all_day="on", days=["3", "4"], start=None, end=None).status_code == 303
    schedule = Config(dev_dir=tmp_path).playlist_manager.weekly_schedule
    rule, = schedule["exceptions"]
    assert rule["all_day"] and "start" not in rule and "end" not in rule
    thursday = MONDAY + timedelta(days=3)
    friday = thursday + timedelta(days=1)
    saturday = friday + timedelta(days=1)
    minute = timedelta(minutes=1)
    assert active_rule(schedule, thursday - minute) == DEFAULT
    assert active_rule(schedule, thursday) == rule
    assert next_update(schedule, friday - minute, checkpoint(friday - minute, rule)) == (
        friday + timedelta(minutes=4), rule)
    assert active_rule(schedule, saturday - minute) == rule
    assert next_update(schedule, saturday - minute, checkpoint(saturday - minute, rule)) == (saturday, DEFAULT)
    page = client.get("/schedule").text
    assert "All day" in page and "Thu, Fri" in page
    assert 'name="all_day" checked' in client.get(f"/schedule?exception={rule['id']}").text
    assert exception(client, exception=rule["id"], days=["3"], start="08:00", end="09:00").status_code == 303
    edited = Config(dev_dir=tmp_path).playlist_manager.weekly_schedule
    assert active_rule(edited, thursday) == DEFAULT
    assert active_rule(edited, thursday + timedelta(hours=8))["id"] == rule["id"]


def test_all_day_blocks_overlaps_in_both_directions_but_allows_midnight_edges(client):
    assert set_default(client).status_code == 303
    assert exception(client, all_day="on", days=["0"]).status_code == 303
    conflict = exception(client, days=["6"], item="clock:Morning")
    assert conflict.status_code == 400 and "Overlaps Night (Mon, all day)" in conflict.text
    assert exception(client, days=["6"], end="00:00").status_code == 303
    assert exception(client, days=["1"], start="00:00", end="01:00").status_code == 303
    conflict = exception(client, days=["1"], all_day="on")
    assert conflict.status_code == 400 and 'name="all_day" checked' in conflict.text
    assert exception(client, days=[], all_day="on").status_code == 400


@pytest.mark.parametrize("timed", [True, False])
def test_switch_only_on_save_preserves_calendar_and_other_items(client, tmp_path, timed):
    device = client.application.config["DEVICE_CONFIG"]
    manager = device.playlist_manager
    if timed:
        manager.schedule_enabled = True
        manager.schedule = {f":{n:02}": DEFAULT["item"] for n in range(0, 60, 15)}
    original = manager.to_dict()
    device.write_config()
    assert "Set default" in client.get("/schedule").text
    assert exception(client).status_code == 400
    for invalid in ("0", "1441", "-1", "1.5", "", "abc"):
        assert set_default(client, interval=invalid).status_code == 400
    assert set_default(client, item="calendar:Unknown").status_code == 400
    assert Config(dev_dir=tmp_path).playlist_manager.to_dict() == original
    assert set_default(client).status_code == 303
    reloaded = Config(dev_dir=tmp_path).playlist_manager
    assert reloaded.weekly_schedule == {"default": DEFAULT, "exceptions": []}
    assert reloaded.uses_schedule and not reloaded.schedule
    assert reloaded.to_dict()["playlists"] == original["playlists"]
    page = client.get("/schedule").text
    assert "Every 15 minutes" in page and "Weekly exceptions" in page
    assert "Every hour at" not in page and "private-feed" not in page
    assert "Next: Agenda" in client.get("/display-panel").text
    assert "Advance playlist every" not in client.get("/settings").text
    assert client.post("/schedule", data={"action": "remove", "edit": ":00"}).status_code == 400
    assert client.delete("/delete_playlist/Default").status_code == 400
    assert client.post("/delete_plugin_instance", json={
        "plugin_id": "calendar", "plugin_instance": "Agenda", "playlist_name": "Default",
    }).status_code == 400


def test_add_edit_and_remove_exceptions_and_protect_saved_items(client, tmp_path):
    assert set_default(client).status_code == 303
    assert exception(client).status_code == 303
    saved = Config(dev_dir=tmp_path).playlist_manager.weekly_schedule
    entry_id = saved["exceptions"][0]["id"]
    assert saved["exceptions"] == [dict(NIGHT, id=entry_id)]
    assert "checked" in client.get(f"/schedule?exception={entry_id}").text
    for invalid in ({"days": []}, {"days": ["7"]}, {"days": ["Monday"]}, {"start": "24:00"},
                    {"end": "23:00"}, {"interval": "0"}, {"exception": "gone"}):
        assert exception(client, **invalid).status_code == 400
    conflict = exception(client, item="clock:Morning", start="05:59", end="06:30", days=["0"])
    assert conflict.status_code == 400 and "Overlaps Night" in conflict.text
    assert Config(dev_dir=tmp_path).playlist_manager.weekly_schedule == saved
    assert exception(client, item="clock:Morning", start="06:00", end="07:00", days=["0"]).status_code == 303
    assert exception(client, exception=entry_id, end="06:01").status_code == 400
    assert exception(client, exception=entry_id, end="05:45").status_code == 303
    assert set_default(client, interval="30").status_code == 303
    assert "05:45" in client.get("/schedule").text
    item = dict(playlist_name="Default", plugin_id="clock", plugin_instance="Night")
    assert client.post("/delete_plugin_instance", json=item).status_code == 400
    remove = dict(action="remove_exception", exception=entry_id)
    assert client.post("/schedule", data=remove).status_code == 303
    assert client.post("/schedule", data=remove).status_code == 400
    manager = Config(dev_dir=tmp_path).playlist_manager
    assert manager.weekly_schedule["default"]["interval"] == 30
    assert len(manager.weekly_schedule["exceptions"]) == 1
    assert manager.find_plugin("clock", "Night")
    assert client.post("/delete_plugin_instance", json=item).status_code == 200


def test_failed_configuration_write_does_not_activate_schedule(client, tmp_path, monkeypatch):
    device = client.application.config["DEVICE_CONFIG"]
    device.write_config()
    original = device.config_file.read_bytes()
    monkeypatch.setattr("config.os.replace", Mock(side_effect=OSError("disk full")))
    result = set_default(client)
    assert result.status_code == 500
    assert "Couldn’t save the schedule" in result.text
    assert not device.get_config("playlist_config")["weekly_schedule"]
    assert device.playlist_manager.weekly_schedule is None
    assert device.config_file.read_bytes() == original


def test_worker_switches_immediately_and_manual_refresh_keeps_cadence(client, tmp_path, monkeypatch):
    task = client.application.config["REFRESH_TASK"]
    device = task.device_config
    manager = device.playlist_manager
    manager.schedule_enabled = True
    manager.schedule = {":30": DEFAULT["item"]}
    now = MONDAY + timedelta(hours=5, minutes=55)
    task._get_current_datetime = lambda: now
    plugin = Mock(config={})
    rendered = Event()

    def generate(*_):
        rendered.set()
        return Image.new("RGB", (8, 8), "blue")

    plugin.generate_image.side_effect = generate
    monkeypatch.setattr("refresh_task.get_plugin_instance", lambda _: plugin)
    task.display_manager = Mock()

    def wait_for_render(expected):
        assert rendered.wait(2)
        with task.condition:
            assert task.condition.wait_for(lambda: not task.busy, 2)
        assert device.refresh_info.plugin_instance == expected
        rendered.clear()

    task.start()
    try:
        assert set_default(client).status_code == 303
        wait_for_render("Agenda")
        # A newly saved active exception takes over within this same minute.
        assert exception(client).status_code == 303
        wait_for_render("Night")
        assert exception(client, item="clock:Morning", start="06:00", end="07:00", days=["0"],
                         interval="90").status_code == 303
        now = MONDAY + timedelta(hours=6)
        task.signal_config_change()
        wait_for_render("Morning")
        now += timedelta(hours=1)
        task.signal_config_change()
        wait_for_render("Agenda")
        automatic = device.get_config("last_weekly_check")
        now += timedelta(minutes=14)
        assert task.manual_update(ManualRefresh("clock", {}))
        wait_for_render(None)
        assert device.get_config("last_weekly_check") == automatic
        now += timedelta(minutes=1)
        task.signal_config_change()
        wait_for_render("Agenda")
    finally:
        task.stop()
    assert plugin.generate_image.call_count == 6
    assert manager.playlists[0].current_plugin_index is None
    reloaded = Config(dev_dir=tmp_path)
    assert reloaded.get_config("last_weekly_check") == checkpoint(now, DEFAULT)
    # Restarting in the same minute must not render a second time.
    restarted = RefreshTask(reloaded, Mock())
    restarted._get_current_datetime = lambda: now
    checked = Event()

    def observe(*args):
        checked.set()
        return next_update(*args)

    monkeypatch.setattr("refresh_task.next_update", observe)
    restarted.start()
    try:
        assert checked.wait(2)
    finally:
        restarted.stop()
    assert plugin.generate_image.call_count == 6

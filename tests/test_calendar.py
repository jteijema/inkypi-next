from datetime import datetime

import icalendar
import pytest
import pytz
import requests

from plugins.calendar.calendar import Calendar


def test_floating_event_uses_frame_timezone_and_default_color(monkeypatch):
    plugin = Calendar({"id": "calendar"})
    feed = icalendar.Calendar.from_ical(
        "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:1\n"
        "DTSTART:20261228T093000\nDTEND:20261228T100000\nEND:VEVENT\nEND:VCALENDAR"
    )
    monkeypatch.setattr(plugin, "fetch_calendar", lambda _: feed)
    events = plugin.fetch_ics_events(["feed"], [], pytz.timezone("Europe/Amsterdam"),
                                     datetime(2026, 12, 28), datetime(2026, 12, 29))
    assert events[0]["start"] == "2026-12-28T09:30:00+01:00"
    assert events[0]["end"] == "2026-12-28T10:00:00+01:00"
    assert events[0]["title"] == "Busy"
    assert events[0]["backgroundColor"] == "#007BFF"


def test_feed_failure_hides_private_url(monkeypatch):
    def offline(url, timeout):
        raise requests.ConnectionError(url)

    monkeypatch.setattr(requests, "get", offline)
    with pytest.raises(RuntimeError) as error:
        Calendar({"id": "calendar"}).fetch_calendar("https://example.org/private-token")
    assert "private-token" not in str(error.value)
    assert error.value.__suppress_context__


@pytest.mark.parametrize(
    ("view", "settings", "equal_heights"),
    [
        ("dayGrid", {}, False),
        ("dayGridMonth", {"equalWeekHeights": "false"}, False),
        ("dayGrid", {"equalWeekHeights": "true"}, True),
        ("dayGridMonth", {"equalWeekHeights": "true"}, True),
        ("timeGridWeek", {"equalWeekHeights": "true"}, False),
    ],
)
def test_equal_week_heights_is_opt_in_for_week_grids(view, settings, equal_heights):
    template = Calendar({"id": "calendar"}).env.get_template("calendar.html")
    html = template.render(
        view=view, plugin_settings=settings, events=[], font_scale=1,
    )
    assert ("--week-row-height" in html) == equal_heights

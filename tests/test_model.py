import pytest

from datetime import datetime
from src.model import Playlist, PlaylistManager, PluginInstance


def test_playlist_selection_skips_empty_windows_and_keeps_order_on_ties():
    first = Playlist("Agenda", "00:00", "24:00")
    second = Playlist("News", "00:00", "24:00")
    lunch = Playlist("Lunch", "12:00", "13:00")
    manager = PlaylistManager([first, second, lunch])
    noon = datetime(2026, 12, 28, 12)
    assert manager.determine_active_playlist(noon) is None
    first.plugins = second.plugins = [object()]
    assert manager.determine_active_playlist(noon) is first
    lunch.plugins = [object()]
    assert manager.determine_active_playlist(noon) is lunch
    assert manager.determine_active_playlist(noon.replace(hour=13)) is first


@pytest.mark.parametrize("last,now,due", [
    (None, "04:00", True),
    ("2026-12-28T03:00+01:00", "04:59", False),
    ("2026-12-27T03:00+01:00", "04:59", False),
    ("2026-12-27T18:00+01:00", "05:00", True),
    ("2026-12-28T04:30+01:00", "06:00", True),
    ("2026-12-28T04:00+00:00", "06:00", False),
])
def test_daily_refresh(last, now, due):
    item = PluginInstance("calendar", "Agenda", {}, {"scheduled": "05:00"}, last)
    assert item.should_refresh(datetime.fromisoformat(f"2026-12-28T{now}+01:00")) is due

class TestPlaylist:

    @pytest.mark.parametrize(
        "start,end,current,expected,priority",
        [
            # --- Non-wrapping cases 09:00 <-> 15:00 ---
            ("09:00", "15:00", "08:59", False, 360),  # just before start
            ("09:00", "15:00", "09:00", True, 360),   # exactly at start
            ("09:00", "15:00", "12:00", True, 360),   # during
            ("09:00", "15:00", "14:59", True, 360),   # just before end
            ("09:00", "15:00", "15:00", False, 360),  # exactly at end
            ("09:00", "15:00", "23:00", False, 360),  # way after
    
            # --- Wrapping cases (crossing midnight) 21:00 <-> 03:00 ---
            ("21:00", "03:00", "20:59", False, 360),  # just before start
            ("21:00", "03:00", "21:00", True, 360),   # exactly at start
            ("21:00", "03:00", "23:59", True, 360),   # before midnight
            ("21:00", "03:00", "00:00", True, 360),   # after midnight, inside
            ("21:00", "03:00", "02:59", True, 360),   # just before end
            ("21:00", "03:00", "03:00", False, 360),  # exactly at end
            ("21:00", "03:00", "11:00", False, 360),  # way after
    
            # --- Equal start and end 12:00 <-> 12:00 ---
            ("12:00", "12:00", "11:59", False, 0),
            ("12:00", "12:00", "12:00", False, 0),
            ("12:00", "12:00", "12:01", False, 0),
    
            # --- Midnight boundaries 18:00 <-> 00:00 ---
            ("18:00", "00:00", "17:59", False, 360),  # before start
            ("18:00", "00:00", "23:59", True, 360),   # before end
            ("18:00", "00:00", "00:00", False, 360),  # exactly at end
    
            # --- Midnight boundaries 00:00 <-> 06:00 ---
            ("00:00", "06:00", "00:00", True, 360),   # start at midnight
            ("00:00", "06:00", "05:59", True, 360),   # before end
            ("00:00", "06:00", "06:00", False, 360),  # exactly at end

            # --- All day 00:00 <-> 24:00 ---
            ("00:00", "24:00", "00:00", True, 1440),   # exactly at start
            ("00:00", "24:00", "10:00", True, 1440),   # during
            ("00:00", "24:00", "24:00", False, 1440),  # exactly at end
        ]
    )
    def test_is_active_and_priority(self, start, end, current, expected, priority):
        playlist = Playlist("Test Playlist", start, end)
        assert playlist.is_active(current) == expected
        assert playlist.get_priority() == priority
        

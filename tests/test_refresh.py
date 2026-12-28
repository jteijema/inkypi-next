from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from PIL import Image

from display.display_manager import DisplayManager
from model import PluginInstance, RefreshInfo
from refresh_task import PlaylistRefresh, RefreshTask


@pytest.mark.parametrize("age,delay", [(7200, 0), (600, 3000), (0, 3600)])
def test_restart_resumes_cycle(age, delay):
    now = datetime.now(timezone.utc)
    last = (now - timedelta(seconds=age)).isoformat()
    device = Mock()
    device.get_refresh_info.return_value = RefreshInfo("Playlist", "calendar", last, "hash")
    task = RefreshTask(device, Mock())
    task._get_current_datetime = lambda: now
    assert task._startup_delay(3600) == delay


def test_rebuild_missing_calendar_cache_then_reuse(tmp_path):
    now = datetime.now(timezone.utc)
    device = Mock(plugin_image_dir=tmp_path)
    item = PluginInstance("calendar", "Agenda", {}, {"interval": 3600}, now.isoformat())
    plugin = Mock()
    plugin.generate_image.return_value = Image.new("RGB", (8, 8), "blue")
    action = PlaylistRefresh(Mock(), item)
    for _ in range(2):
        assert action.execute(plugin, device, now).getpixel((0, 0)) == (0, 0, 255)
    plugin.generate_image.assert_called_once()


def test_display_failure_keeps_previous_preview(tmp_path):
    path = tmp_path / "frame.png"
    device = Mock(current_image_file=path)
    settings = {"orientation": "horizontal", "image_settings": {}, "display_type": "mock",
                "output_dir": tmp_path}
    device.get_config.side_effect = lambda key, default=None: settings.get(key, default)
    device.get_resolution.return_value = (8, 8)
    manager = DisplayManager(device)
    manager.display_image(Image.new("RGB", (8, 8), "white"))
    before = path.read_bytes()
    manager.display.display_image = Mock(side_effect=RuntimeError("Panel offline"))
    with pytest.raises(RuntimeError, match="Panel offline"):
        manager.display_image(Image.new("RGB", (8, 8), "blue"))
    assert path.read_bytes() == before

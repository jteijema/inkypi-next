import json
import pytest
from config import Config


def test_failed_save_preserves_previous_configuration(tmp_path, monkeypatch):
    path = tmp_path / "device.json"
    path.write_text("{}")
    monkeypatch.setattr(Config, "config_file", str(path))
    config = Config()
    config.update_value("name", "Frame", write=True)
    with pytest.raises(TypeError):
        config.update_value("name", object(), write=True)
    assert json.loads(path.read_text())["name"] == "Frame"
    assert list(tmp_path.iterdir()) == [path]

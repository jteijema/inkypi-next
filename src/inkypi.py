#!/usr/bin/env python3
"""Flask application and command-line entry point for InkyPi Next."""

import argparse
import logging.config
from pathlib import Path
import secrets
import warnings

from flask import Flask
from jinja2 import FileSystemLoader
from pi_heif import register_heif_opener
from waitress import serve

from blueprints.apikeys import apikeys_bp
from blueprints.main import main_bp
from blueprints.playlist import playlist_bp
from blueprints.plugin import plugin_bp
from blueprints.settings import settings_bp
from config import Config
from display.display_manager import DisplayManager
from plugins.plugin_registry import load_plugins
from refresh_task import RefreshTask
from utils.app_utils import generate_startup_image
from version import VERSION


def create_app(*, dev_dir=None):
    """Build the app without starting threads. Pass a directory for mock hardware."""
    app = Flask(__name__)
    app.jinja_env.globals["frame_version"] = VERSION
    app.jinja_loader = FileSystemLoader([Path(app.root_path) / name for name in ("templates", "plugins")])
    app.secret_key = secrets.token_bytes(32)
    device = Config(dev_dir=dev_dir)
    display = DisplayManager(device)
    app.config.update(
        DEVICE_CONFIG=device,
        DISPLAY_MANAGER=display,
        REFRESH_TASK=RefreshTask(device, display),
        MAX_FORM_PARTS=10_000,
    )
    load_plugins(device.get_plugins())
    for blueprint in (main_bp, settings_bp, plugin_bp, playlist_bp, apikeys_bp):
        app.register_blueprint(blueprint)
    register_heif_opener()
    return app


def main():
    parser = argparse.ArgumentParser(description="InkyPi Next display server")
    parser.add_argument("--dev", action="store_true", help="Run a local mock display on port 8080")
    args = parser.parse_args()
    logging.config.fileConfig(Path(Config.BASE_DIR) / "config/logging.conf", disable_existing_loggers=False)
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", message=".*Busy Wait: Held high.*")

    dev_dir = Path(Config.BASE_DIR).parent / ".inkypi-dev" if args.dev else None
    app = create_app(dev_dir=dev_dir)
    device = app.config["DEVICE_CONFIG"]
    task = app.config["REFRESH_TASK"]
    if device.get_config("startup") is True:
        image = generate_startup_image(device.get_resolution())
        app.config["DISPLAY_MANAGER"].display_image(image)
        device.update_value("startup", False, write=True)

    task.start()
    try:
        host, port = ("127.0.0.1", 8080) if args.dev else ("0.0.0.0", 80)
        serve(app, host=host, port=port, threads=1)
    finally:
        task.stop()


if __name__ == "__main__":
    main()

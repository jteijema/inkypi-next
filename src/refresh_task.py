import threading
from io import BytesIO
from time import monotonic
from collections import deque
from uuid import uuid4
import os
import logging
import psutil
import pytz
from datetime import datetime
from plugins.plugin_registry import get_plugin_instance
from utils.image_utils import compute_image_hash, save_png
from model import RefreshInfo, PlaylistManager
from weekly_schedule import next_update
from PIL import Image

logger = logging.getLogger(__name__)

class RefreshTask:
    """Handles the logic for refreshing the display using a background thread."""

    def __init__(self, device_config, display_manager):
        self.device_config = device_config
        self.display_manager = display_manager

        self.thread = None
        self.lock = threading.Lock()
        self.condition = threading.Condition(self.lock)
        self.running = False
        self.manual_update_request = None
        self.busy = False
        self._config_changed = False
        # A browser may collect its result after another update has begun.
        self._finished = deque(maxlen=16)
        self.last_attempt_failed = False
        self.phase = None
        self._preview = None

    def start(self):
        """Starts the background thread for refreshing the display."""
        if not self.thread or not self.thread.is_alive():
            logger.info("Starting refresh task")
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.running = True
            self.thread.start()

    def stop(self):
        """Stops the refresh task by notifying the background thread to exit."""
        with self.condition:
            self.running = False
            self.condition.notify_all()  # Wake the thread to let it exit
        if self.thread:
            logger.info("Stopping refresh task")
            self.thread.join()

    def _run(self):
        """Only this thread drives the panel. Never hold the condition during I/O."""
        deadline = None
        checked_minute = None
        while True:
            with self.condition:
                if not self.running:
                    return
                interval = self.device_config.get_config("plugin_cycle_interval_seconds", default=3600)
                manager = self.device_config.get_playlist_manager()
                if self.manual_update_request:
                    timeout = 0
                elif manager.uses_schedule:
                    # Recheck the wall clock after manual updates and previews, too.
                    try:
                        now = self._get_current_datetime().timestamp()
                    except pytz.UnknownTimeZoneError:
                        logger.exception("Invalid frame timezone; waiting for settings change")
                        self._config_changed = False
                        self.condition.wait_for(lambda: not self.running or self._config_changed or self.manual_update_request)
                        continue
                    timeout = 60 - now % 60 if checked_minute == int(now // 60) else 0
                else:
                    try:
                        if deadline is None:
                            deadline = monotonic() + self._startup_delay(interval)
                    except (ValueError, TypeError, pytz.UnknownTimeZoneError):
                        logger.exception("Invalid saved refresh time or timezone")
                        deadline = monotonic()
                    timeout = max(0, deadline - monotonic())
                self.condition.wait_for(
                    lambda: not self.running or self.manual_update_request or self._config_changed,
                    timeout=timeout,
                )
                if not self.running:
                    return
                request = self.manual_update_request
                action = request[1] if request else None
                scheduled_minute = None
                weekly_check = None
                if not request and manager.uses_schedule:
                    changed = self._config_changed
                    self._config_changed = False
                    now = self._get_current_datetime()
                    minute = int(now.timestamp()) // 60
                    if checked_minute == minute and not changed:
                        continue
                    checked_minute = minute
                    if manager.weekly_schedule:
                        last = self.device_config.get_config("last_weekly_check", None)
                        when, rule = next_update(manager.weekly_schedule, now, last)
                        if when > now:
                            continue
                        match = manager.resolve_item(rule["item"])
                        weekly_check = {"minute": minute, "rule": rule}
                    else:
                        match = manager.scheduled_item(now)
                        if self.device_config.get_config("last_schedule_minute", None) == minute:
                            continue
                        scheduled_minute = minute
                    if not match:
                        continue
                    action = PlaylistRefresh(*match, force=True)
                self.busy = True
                preview = request and isinstance(request[1], Preview)
                if not preview:
                    self._config_changed = False
                    self.phase = "render"

            failed = False
            try:
                if preview:
                    self._render_preview(*request)
                else:
                    self._refresh(action, scheduled_minute, weekly_check)
            except Exception:
                failed = True
                if not preview:
                    self.last_attempt_failed = True
                logger.exception('Exception during refresh')
            finally:
                with self.condition:
                    if request:
                        self._finished.append((request[0], "failed" if failed else "complete"))
                        self.manual_update_request = None
                    self.busy = False
                    self.phase = None
                    if not preview:
                        deadline = monotonic() + interval
                    self.condition.notify_all()

    def _refresh(self, action, scheduled_minute=None, weekly_check=None):
        latest = self.device_config.get_refresh_info()
        now = self._get_current_datetime()
        automatic = action is None or scheduled_minute is not None or weekly_check is not None
        if automatic and self.device_config.get_config("log_system_stats"):
            self.log_system_stats()
        if action is None:
            playlist, item = self._determine_next_plugin(self.device_config.get_playlist_manager(), latest, now)
            if not item:
                return
            action = PlaylistRefresh(playlist, item)

        config = self.device_config.get_plugin(action.get_plugin_id())
        if config is None:
            raise RuntimeError(f"Plugin not installed: {action.get_plugin_id()}")
        plugin = get_plugin_instance(config)
        image = action.execute(plugin, self.device_config, now)
        image_hash = compute_image_hash(image)
        if image_hash != latest.image_hash or not os.path.exists(self.device_config.current_image_file):
            with self.condition:
                self.phase = "display"
            self.display_manager.display_image(image, image_settings=plugin.config.get("image_settings", []))
        else:
            logger.info("Image unchanged, skipping physical refresh.")
        self.device_config.refresh_info = RefreshInfo(
            **action.get_refresh_info(), refresh_time=now.isoformat(), image_hash=image_hash
        )
        if scheduled_minute is not None:
            self.device_config.update_value("last_schedule_minute", scheduled_minute)
        if weekly_check is not None:
            self.device_config.update_value("last_weekly_check", weekly_check)
        self.device_config.write_config()
        self.last_attempt_failed = False

    def _startup_delay(self, interval):
        """Resume the saved cycle after a restart, immediately if overdue."""
        last = self.device_config.get_refresh_info().get_refresh_datetime()
        if not last or not last.tzinfo:
            return 0
        elapsed = (self._get_current_datetime() - last).total_seconds()
        return max(0, min(interval, interval - elapsed))

    def manual_update(self, refresh_action):
        """Reserve the panel without waiting for rendering or hardware."""
        with self.condition:
            if not self.running:
                raise RuntimeError("The refresh service is stopped.")
            if self.busy:
                return None
            job_id = uuid4().hex
            self.manual_update_request = (job_id, refresh_action)
            self.phase = "preview" if isinstance(refresh_action, Preview) else "render"
            self.busy = True
            self.condition.notify_all()
            return job_id

    def status(self, job_id):
        with self.condition:
            if self.manual_update_request and self.manual_update_request[0] == job_id:
                return "running" if self.running else "failed"
            return dict(self._finished).get(job_id)

    def _render_preview(self, job_id, action):
        with action.uploads:
            plugin = get_plugin_instance(self.device_config.get_plugin(action.plugin_id))
            image = action.execute(plugin, self.device_config, self._get_current_datetime())
            output = BytesIO()
            image.save(output, "PNG")
            with self.condition:
                self._preview = (job_id, output.getvalue(), monotonic() + 600)

    def preview_image(self, job_id):
        with self.condition:
            if self._preview and monotonic() >= self._preview[2]:
                self._preview = None
            if self._preview and self._preview[0] == job_id:
                return self._preview[1]

    def signal_config_change(self):
        """Notify the background thread that config has changed (e.g., interval updated)."""
        if self.running:
            with self.condition:
                self._config_changed = True
                self.condition.notify_all()

    def _get_current_datetime(self):
        """Retrieves the current datetime based on the device's configured timezone."""
        tz_str = self.device_config.get_config("timezone", default="UTC")
        return datetime.now(pytz.timezone(tz_str))

    def _determine_next_plugin(self, playlist_manager, latest_refresh_info, current_dt):
        """Determines the next plugin to refresh based on the active playlist, plugin cycle interval, and current time."""
        playlist = playlist_manager.determine_active_playlist(current_dt)
        if not playlist:
            playlist_manager.active_playlist = None
            logger.info(f"No active playlist determined.")
            return None, None

        playlist_manager.active_playlist = playlist.name
        if not playlist.plugins:
            logger.info(f"Active playlist '{playlist.name}' has no plugins.")
            return None, None

        latest_refresh_dt = latest_refresh_info.get_refresh_datetime()
        plugin_cycle_interval = self.device_config.get_config("plugin_cycle_interval_seconds", default=3600)
        should_refresh = PlaylistManager.should_refresh(latest_refresh_dt, plugin_cycle_interval, current_dt)

        if not should_refresh:
            latest_refresh_str = latest_refresh_dt.strftime('%Y-%m-%d %H:%M:%S') if latest_refresh_dt else "None"
            logger.info(f"Not time to update display. | latest_update: {latest_refresh_str} | plugin_cycle_interval: {plugin_cycle_interval}")
            return None, None

        plugin = playlist.get_next_plugin()
        logger.info(f"Determined next plugin. | active_playlist: {playlist.name} | plugin_instance: {plugin.name}")

        return playlist, plugin
    
    def log_system_stats(self):
        metrics = {
            'cpu_percent': psutil.cpu_percent(interval=1),
            'memory_percent': psutil.virtual_memory().percent,
            'disk_percent': psutil.disk_usage('/').percent,
            'load_avg_1_5_15': os.getloadavg(),
            'swap_percent': psutil.swap_memory().percent,
            'net_io': {
                'bytes_sent': psutil.net_io_counters().bytes_sent,
                'bytes_recv': psutil.net_io_counters().bytes_recv
            }
        }

        logger.info(f"System Stats: {metrics}")

class RefreshAction:
    """Base class for a refresh action. Subclasses should override the methods below."""
    
    def refresh(self, plugin, device_config, current_dt):
        """Perform a refresh operation and return the updated image."""
        raise NotImplementedError("Subclasses must implement the refresh method.")
    
    def get_refresh_info(self):
        """Return refresh metadata as a dictionary."""
        raise NotImplementedError("Subclasses must implement the get_refresh_info method.")
    
    def get_plugin_id(self):
        """Return the plugin ID associated with this refresh."""
        raise NotImplementedError("Subclasses must implement the get_plugin_id method.")

class ManualRefresh(RefreshAction):
    """Performs a manual refresh based on a plugin's ID and its associated settings.
    
    Attributes:
        plugin_id (str): The ID of the plugin to refresh.
        plugin_settings (dict): The settings for the manual refresh.
    """

    def __init__(self, plugin_id: str, plugin_settings: dict):
        self.plugin_id = plugin_id
        self.plugin_settings = plugin_settings

    def execute(self, plugin, device_config, current_dt: datetime):
        """Performs a manual refresh using the stored plugin ID and settings."""
        return plugin.generate_image(self.plugin_settings, device_config)

    def get_refresh_info(self):
        """Return refresh metadata as a dictionary."""
        return {"refresh_type": "Manual Update", "plugin_id": self.plugin_id}

    def get_plugin_id(self):
        """Return the plugin ID associated with this refresh."""
        return self.plugin_id

class Preview(ManualRefresh):
    def __init__(self, plugin_id, plugin_settings, uploads):
        super().__init__(plugin_id, plugin_settings)
        self.uploads = uploads


class PlaylistRefresh(RefreshAction):
    """Performs a refresh using a plugin instance within a playlist context.

    Attributes:
        playlist: The playlist object associated with the refresh.
        plugin_instance: The plugin instance to refresh.
    """

    def __init__(self, playlist, plugin_instance, force=False):
        self.playlist = playlist
        self.plugin_instance = plugin_instance
        self.force = force

    def get_refresh_info(self):
        """Return refresh metadata as a dictionary."""
        return {
            "refresh_type": "Playlist",
            "playlist": self.playlist.name,
            "plugin_id": self.plugin_instance.plugin_id,
            "plugin_instance": self.plugin_instance.name
        }

    def get_plugin_id(self):
        """Return the plugin ID associated with this refresh."""
        return self.plugin_instance.plugin_id

    def execute(self, plugin, device_config, current_dt: datetime):
        """Performs a refresh for the specified plugin instance within its playlist context."""
        # Determine the file path for the plugin's image
        plugin_image_path = os.path.join(device_config.plugin_image_dir, self.plugin_instance.get_image_path())

        # Check if a refresh is needed based on the plugin instance's criteria
        if self.force or not os.path.isfile(plugin_image_path) or self.plugin_instance.should_refresh(current_dt):
            logger.info(f"Refreshing plugin instance. | plugin_instance: '{self.plugin_instance.name}'") 
            # Generate a new image
            image = plugin.generate_image(self.plugin_instance.settings, device_config)
            save_png(image, plugin_image_path)
            self.plugin_instance.latest_refresh_time = current_dt.isoformat()
        else:
            logger.info(f"Not time to refresh plugin instance, using latest image. | plugin_instance: {self.plugin_instance.name}.")
            # Load the existing image from disk
            with Image.open(plugin_image_path) as img:
                image = img.copy()

        return image

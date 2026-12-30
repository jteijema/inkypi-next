from flask import Blueprint, request, jsonify, current_app, render_template, redirect, url_for
import re
from uuid import uuid4
from utils.time_utils import calculate_seconds
from weekly_schedule import DAYS, check_exception, next_update
import json
from datetime import datetime, timedelta
import pytz
import os
import logging
from utils.app_utils import resolve_path, handle_request_files, parse_form


logger = logging.getLogger(__name__)
playlist_bp = Blueprint("playlist", __name__)


def schedule_context(device):
    manager = device.get_playlist_manager()
    zone = device.get_config("timezone", default="UTC")
    if zone not in pytz.all_timezones_set:
        return dict(zone=None, scheduled=manager.uses_schedule, upcoming=None)
    now = datetime.now(pytz.timezone(zone))
    if manager.weekly_schedule:
        when, rule = next_update(manager.weekly_schedule, now, device.get_config("last_weekly_check", None))
        match = manager.resolve_item(rule["item"])
        upcoming = (when, match[1]) if match else None
    else:
        upcoming = manager.next_entry(now)
    return dict(zone=zone, scheduled=manager.uses_schedule, upcoming=upcoming, frame_now=now)


def weekly_change(manager, form):
    """Validate a whole replacement before changing the live schedule."""
    action = form.get("action")
    current = manager.weekly_schedule
    exceptions = list(current["exceptions"]) if current else []
    entry_id = form.get("exception")
    if action != "default":
        if not current:
            raise ValueError("Set a default display before adding exceptions.")
        if entry_id != "new" or action == "remove_exception":
            index = next((i for i, rule in enumerate(exceptions) if rule["id"] == entry_id), None)
            if index is None:
                raise ValueError("This exception no longer exists.")
        if action == "remove_exception":
            exceptions.pop(index)
            return dict(current, exceptions=exceptions)

    plugin, _, name = form.get("item", "").partition(":")
    if not manager.find_plugin(plugin, name):
        raise ValueError("Choose a saved item.")
    interval = form.get("interval", "")
    if not re.fullmatch(r"[0-9]{1,4}", interval) or not 1 <= int(interval) <= 1440:
        raise ValueError("Choose a refresh interval from 1 to 1440 minutes.")
    rule = {"item": [plugin, name], "interval": int(interval)}
    if action == "default":
        return {"default": rule, "exceptions": exceptions}

    days = form.getlist("days")
    if any(not re.fullmatch("[0-6]", day) for day in days):
        raise ValueError("Choose valid days of the week.")
    rule.update(id=uuid4().hex if entry_id == "new" else entry_id,
                days=sorted({int(day) for day in days}))
    if form.get("all_day") == "on":
        rule["all_day"] = True
    else:
        rule.update(start=form.get("start", ""), end=form.get("end", ""))
    check_exception(rule, exceptions)
    if entry_id == "new":
        exceptions.append(rule)
    else:
        exceptions[index] = rule
    exceptions.sort(key=lambda r: (r["days"][0], r.get("start", "00:00")))
    return dict(current, exceptions=exceptions)


@playlist_bp.route("/schedule", methods=["GET", "POST"])
def schedule():
    device = current_app.config["DEVICE_CONFIG"]
    manager = device.get_playlist_manager()
    items = [(group, item) for group in manager.playlists for item in group.plugins]
    entries = manager.schedule.copy()
    original = (request.form if request.method == "POST" else request.args).get("edit", "")
    exception_id = (request.form if request.method == "POST" else request.args).get("exception")
    error = None
    status = 400
    if request.method == "POST":
        form = request.form
        action = form.get("action")
        enable = manager.uses_schedule
        if action in ("default", "exception", "remove_exception"):
            try:
                updated = weekly_change(manager, form)
                device.write_config(weekly_schedule=updated)
            except ValueError as exc:
                error = str(exc)
            except OSError:
                logger.exception("Could not save display schedule")
                error = "Couldn’t save the schedule. Check the frame’s storage and try again."
                status = 500
            else:
                current_app.config["REFRESH_TASK"].signal_config_change()
                return redirect(url_for("playlist.schedule"), code=303)
        elif manager.weekly_schedule:
            error = "A default display is already active. Reload the schedule to make changes."
        elif action == "activate":
            if not entries:
                error = "Add a time before activating the schedule."
            else:
                enable = True
        elif action == "remove":
            entries.pop(original, None)
        elif action == "save":
            if form.get("repeat") == "hourly":
                slot = ":" + form.get("minute", "")
                valid = re.fullmatch(r":[0-5][0-9]", slot)
            else:
                slot = form.get("time", "")
                valid = re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", slot)
            key = next(([p.plugin_id, p.name] for _, p in items
                        if f"{p.plugin_id}:{p.name}" == form.get("item")), None)
            if form.get("repeat") not in ("hourly", "daily") or not valid or not key:
                error = "Choose a saved item and a valid time."
            elif slot in entries and original != slot:
                error = "That time already has an entry. Edit it or choose another time."
            else:
                entries.pop(original, None)
                entries[slot] = key
        else:
            error = "Unknown schedule action."
        if not error:
            manager.schedule = dict(sorted(entries.items()))
            manager.schedule_enabled = enable
            device.write_config()
            if enable:
                current_app.config["REFRESH_TASK"].signal_config_change()
            return redirect(url_for("playlist.schedule"), code=303)
    weekly = manager.weekly_schedule
    editing = next((rule for rule in weekly["exceptions"] if rule["id"] == exception_id), None) if weekly else None
    new_item = None
    if "item" in request.args and not exception_id and "change" not in request.args:
        plugin, _, name = request.args["item"].partition(":")
        new_item = manager.find_plugin(plugin, name)
    return render_template("schedule.html", items=items, entries=manager.schedule, weekly=weekly,
                           days=DAYS, exception_id=exception_id, editing=editing, manager=manager, new_item=new_item,
                           edit=original if original in manager.schedule else "",
                           error=error, **schedule_context(device)), status if error else 200


@playlist_bp.route('/add_plugin', methods=['POST'])
def add_plugin():
    device_config = current_app.config['DEVICE_CONFIG']
    refresh_task = current_app.config['REFRESH_TASK']
    playlist_manager = device_config.get_playlist_manager()

    try:
        plugin_settings = parse_form(request.form)
        refresh_settings = json.loads(plugin_settings.pop("refresh_settings"))
        plugin_id = plugin_settings.pop("plugin_id")

        playlist = refresh_settings.get('playlist')
        instance_name = refresh_settings.get('instance_name')
        save_item = refresh_settings.get("refreshType") == "save"
        if save_item:
            if not playlist_manager.uses_schedule:
                return jsonify(error="Activate the schedule first."), 400
            if not playlist_manager.playlists:
                playlist_manager.add_default_playlist()
            playlist = playlist_manager.playlists[0].name
        if not playlist:
            return jsonify({"error": "Playlist name is required"}), 400
        if not instance_name or not instance_name.strip():
            return jsonify({"error": "Instance name is required"}), 400
        if not all(char.isalpha() or char.isspace() or char.isnumeric() for char in instance_name):
            return jsonify({"error": "Instance name can only contain alphanumeric characters and spaces"}), 400
        refresh_type = refresh_settings.get('refreshType')
        if refresh_type not in ["interval", "scheduled", "save"]:
            return jsonify({"error": "Refresh type is required"}), 400

        existing = playlist_manager.find_plugin(plugin_id, instance_name)
        if existing:
            return jsonify({"error": f"Plugin instance '{instance_name}' already exists"}), 400

        if save_item:
            refresh_config = {}
        elif refresh_type == "interval":
            unit, interval = refresh_settings.get('unit'), refresh_settings.get("interval")
            if not unit or unit not in ["minute", "hour", "day"]:
                return jsonify({"error": "Refresh interval unit is required"}), 400
            if not interval:
                return jsonify({"error": "Refresh interval is required"}), 400
            refresh_interval_seconds = calculate_seconds(int(interval), unit)
            refresh_config = {"interval": refresh_interval_seconds}
        else:
            refresh_time = refresh_settings.get('refreshTime')
            if not refresh_settings.get('refreshTime'):
                return jsonify({"error": "Refresh time is required"}), 400
            refresh_config = {"scheduled": refresh_time}

        plugin_settings.update(handle_request_files(request.files))
        plugin_dict = {
            "plugin_id": plugin_id,
            "refresh": refresh_config,
            "plugin_settings": plugin_settings,
            "name": instance_name
        }
        result = playlist_manager.add_plugin_to_playlist(playlist, plugin_dict)
        if not result:
            return jsonify({"error": "Failed to add to playlist"}), 500

        if save_item:
            playlist_manager.schedule_enabled = True
        device_config.write_config()
    except Exception as e:
        return jsonify({"error": f"An error occurred: {str(e)}"}), 500
    return jsonify({"success": True, "message": "Scheduled refresh configured."})

@playlist_bp.route('/playlist')
def playlists():
    device_config = current_app.config['DEVICE_CONFIG']
    playlist_manager = device_config.get_playlist_manager()
    if playlist_manager.schedule_enabled or playlist_manager.weekly_schedule:
        return redirect(url_for("playlist.schedule"))
    refresh_info = device_config.get_refresh_info()
    plugins_list = device_config.get_plugins()

    zone = device_config.get_config("timezone", default="UTC")
    selected = playlist_manager.determine_active_playlist(datetime.now(pytz.timezone(zone)))
    return render_template(
        'playlist.html',
        selected=selected,
        zone=zone,
        cycle_minutes=device_config.get_config("plugin_cycle_interval_seconds", default=3600) // 60,
        playlist_config=playlist_manager.to_dict(),
        refresh_info=refresh_info.to_dict(),
        plugins={p["id"]: p for p in plugins_list}
    )

@playlist_bp.route('/create_playlist', methods=['POST'])
def create_playlist():
    device_config = current_app.config['DEVICE_CONFIG']
    playlist_manager = device_config.get_playlist_manager()

    data = request.json
    playlist_name = data.get("playlist_name")
    start_time = data.get("start_time")
    end_time = data.get("end_time")

    if not playlist_name or not playlist_name.strip():
        return jsonify({"error": "Playlist name is required"}), 400
    if not valid_window(start_time, end_time):
        return jsonify({"error": "Choose different start and end times. For all day, use 00:00 to 24:00."}), 400

    try:
        playlist = playlist_manager.get_playlist(playlist_name)
        if playlist:
            return jsonify({"error": f"Playlist with name '{playlist_name}' already exists"}), 400

        result = playlist_manager.add_playlist(playlist_name, start_time, end_time)
        if not result:
            return jsonify({"error": "Failed to create playlist"}), 500

        # save changes to device config file
        device_config.write_config()

    except Exception as e:
        logger.exception("EXCEPTION CAUGHT: " + str(e))
        return jsonify({"error": f"An error occurred: {str(e)}"}), 500

    return jsonify({"success": True, "message": "Created new Playlist!"})


@playlist_bp.route('/update_playlist/<string:playlist_name>', methods=['PUT'])
def update_playlist(playlist_name):
    device_config = current_app.config['DEVICE_CONFIG']
    playlist_manager = device_config.get_playlist_manager()

    data = request.get_json()

    new_name = data.get("new_name")
    start_time = data.get("start_time")
    end_time = data.get("end_time")
    if not new_name or not start_time or not end_time:
        return jsonify({"success": False, "error": "Missing required fields"}), 400
    if not valid_window(start_time, end_time):
        return jsonify({"error": "Choose different start and end times. For all day, use 00:00 to 24:00."}), 400
    if new_name != playlist_name and playlist_manager.get_playlist(new_name):
        return jsonify({"error": "A playlist already uses that name."}), 400

    playlist = playlist_manager.get_playlist(playlist_name)
    if not playlist:
        return jsonify({"error": f"Playlist '{playlist_name}' does not exist"}), 400

    result = playlist_manager.update_playlist(playlist_name, new_name, start_time, end_time)
    if not result:
        return jsonify({"error": "Couldn’t update the playlist."}), 500
    if device_config.refresh_info.playlist == playlist_name:
        device_config.refresh_info.playlist = new_name
    if playlist_manager.active_playlist == playlist_name:
        playlist_manager.active_playlist = new_name
    device_config.write_config()

    return jsonify({"success": True, "message": f"Updated playlist '{playlist_name}'!"})

@playlist_bp.route('/delete_playlist/<string:playlist_name>', methods=['DELETE'])
def delete_playlist(playlist_name):
    device_config = current_app.config['DEVICE_CONFIG']
    playlist_manager = device_config.get_playlist_manager()

    if not playlist_name:
        return jsonify({"error": f"Playlist name is required"}), 400

    playlist = playlist_manager.get_playlist(playlist_name)
    if not playlist:
        return jsonify({"error": f"Playlist '{playlist_name}' does not exist"}), 400

    if any(playlist_manager.item_in_use(p.plugin_id, p.name) for p in playlist.plugins):
        return jsonify(error="Change the schedule before deleting these items."), 400
    # Delete all images associated with plugin instances in this playlist
    from blueprints.plugin import _delete_plugin_instance_images
    for plugin_instance in playlist.plugins:
        _delete_plugin_instance_images(device_config, plugin_instance)

    playlist_manager.delete_playlist(playlist_name)
    device_config.write_config()

    return jsonify({"success": True, "message": f"Deleted playlist '{playlist_name}'!"})

def valid_window(start, end):
    try:
        return (start != end and datetime.strptime(start, "%H:%M").strftime("%H:%M") == start
                and (end == "24:00" or datetime.strptime(end, "%H:%M").strftime("%H:%M") == end))
    except (TypeError, ValueError):
        return False


@playlist_bp.app_template_filter('format_relative_time')
def format_relative_time(iso_date_string):
    # Parse the input ISO date string
    dt = datetime.fromisoformat(iso_date_string)

    # Get the timezone from the parsed datetime
    if dt.tzinfo is None:
        return dt.strftime("%d %b %Y, %H:%M")

    # Get the current time in the same timezone as the input datetime
    now = datetime.now(dt.tzinfo)
    delta = now - dt

    # Compute time difference
    diff_seconds = delta.total_seconds()
    diff_minutes = diff_seconds / 60

    # Define formatting
    time_format = "%H:%M" if current_app.config['DEVICE_CONFIG'].get_config("time_format") == "24h" else "%I:%M %p"
    month_day_format = "%b %d at " + time_format  # Example: Feb 12 at 04:30 PM

    # Determine relative time string
    if diff_seconds < 120:
        return "just now"
    elif diff_minutes < 60:
        return f"{int(diff_minutes)} minutes ago"
    elif dt.date() == now.date():
        return "today at " + dt.strftime(time_format)
    elif dt.date() == (now.date() - timedelta(days=1)):
        return "yesterday at " + dt.strftime(time_format)
    else:
        return dt.strftime(month_day_format).replace(" 0", " ")  # Removes leading zero in day

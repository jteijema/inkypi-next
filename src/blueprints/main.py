from flask import Blueprint, request, jsonify, current_app, render_template, send_file
import os
from blueprints.playlist import schedule_context

main_bp = Blueprint("main", __name__)

@main_bp.route('/')
def main_page():
    device_config = current_app.config['DEVICE_CONFIG']
    return render_template('inky.html', plugins=device_config.get_plugins(),
                           **_display_context(device_config))


def _display_context(device):
    last = device.get_refresh_info()
    manager = device.get_playlist_manager()
    playlist = manager.get_playlist(last.playlist)
    item = playlist.find_plugin(last.plugin_id, last.plugin_instance) if playlist else None
    calendar = next((p for group in manager.playlists for p in group.plugins
                     if p.plugin_id == "calendar"), None)
    image = device.current_image_file
    return dict(config=device.get_config(), last=last, item=item, calendar=calendar,
                **schedule_context(device),
                failed=current_app.config["REFRESH_TASK"].last_attempt_failed,
                 busy=current_app.config["REFRESH_TASK"].busy,
                 previewing=current_app.config["REFRESH_TASK"].phase == "preview",
                image_version=os.stat(image).st_mtime_ns if os.path.isfile(image) else None)


@main_bp.get('/display-panel')
def display_panel():
    return render_template('display_panel.html', **_display_context(current_app.config['DEVICE_CONFIG']))

@main_bp.route('/api/current_image')
def get_current_image():
    """Serve current_image.png with conditional request support (If-Modified-Since)."""
    image_path = current_app.config['DEVICE_CONFIG'].current_image_file
    
    if not os.path.exists(image_path):
        return jsonify({"error": "Image not found"}), 404
    
    return send_file(image_path, mimetype='image/png', conditional=True)


@main_bp.route('/api/plugin_order', methods=['POST'])
def save_plugin_order():
    """Save the custom plugin order."""
    device_config = current_app.config['DEVICE_CONFIG']

    data = request.get_json() or {}
    order = data.get('order', [])

    if not isinstance(order, list):
        return jsonify({"error": "Order must be a list"}), 400

    device_config.set_plugin_order(order)

    return jsonify({"success": True})

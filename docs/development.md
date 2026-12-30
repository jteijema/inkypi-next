# Developing InkyPi Next

Use Python 3.13 and the mock display to work without a Raspberry Pi, GPIO,
systemd or root access. See [AGENTS.md](../AGENTS.md) for a map of the code and tests.

## Setup

Run these commands from the repository root in a trusted checkout:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r install/requirements-dev.txt
python -m pytest -q
```

With `uv`, you can run the suite without activating an environment:

```bash
uv run --isolated --no-project --python 3.13 --with-requirements install/requirements-dev.txt python -m pytest -q
```

## Try the dashboard

In the activated environment, download the browser dependencies once, then start the server:

```bash
bash install/update_vendors.sh
python src/inkypi.py --dev
```

Alternatively, [Devbox](https://www.jetify.com/devbox) users can run `devbox run test`
and `devbox run dev`. HTML-based renderers may also need Chromium or Chrome.

Open <http://127.0.0.1:8080>, choose **Clock**, select **Digital Clock** and
request an immediate update. Inspect `.inkypi-dev/output/latest.png`. The default
frame is 800 × 480. The clock works without API keys or a network connection.
Stop the server with Ctrl+C.

**Keep `--dev` in the command.** It binds to loopback, forces a mock display
and disables power controls and system journal access. Without it the server
uses the device configuration and listens on all interfaces on port 80.

## Local state

The first run reads `src/config/device_dev.json` as a sample. Settings saves go
to `.inkypi-dev/device.json`. To try fresh settings, stop the server and move
that local JSON file aside. Keep the tracked sample free of personal data.

The mock frame uses `.inkypi-dev/.env` for API key settings, `plugins/` under
`.inkypi-dev/` for cached renders and `output/` there for display history.
Uploaded files still go to `src/static/images/saved/` by default. Use synthetic
data: plugins run as your user and can access files and the network.

## Test the schedule

Save two clock items with different faces using **Save and schedule**. Set one as
the default. Under **Weekly exceptions**, use the other for a short window that
starts in the next few minutes. Verify that the frame switches at the start and
returns to the default at the end, even if the refresh interval is longer than
the window.

`src/weekly_schedule.py` determines the active item and next update in the
frame’s time zone. `tests/test_weekly_schedule.py` covers full days, overnight
windows, overlaps, clock changes and restarts. `tests/test_schedule.py` covers
the earlier hourly and daily schedules that remain active until a default is set.

## Trace a refresh

`src/inkypi.py` builds the Flask app with `create_app()`. In pytest, use
`create_app(dev_dir=tmp_path)` and `app.test_client()` to exercise a route
without opening a port. The factory leaves the worker stopped.

`POST /update_now` queues a manual refresh. A `202` means the request was
accepted. Follow the returned `status_url` until it completes or fails.
`src/refresh_task.py` runs the plugin and sends the image to the display
manager. An unchanged image can skip a panel write.

For a complete example including worker startup and cleanup, run:

```bash
python -m pytest -q tests/test_dashboard.py::test_offline_clock_reaches_mock_panel
```

Run the full suite before submitting. The mock verifies image generation;
physical color, rotation and refresh timing still need a real panel.

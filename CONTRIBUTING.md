# Contributing to InkyPi Next

Open [issues and pull requests](https://github.com/jteijema/inkypi-next) against
`jteijema/inkypi-next`. GitHub may suggest the original InkyPi repository as the
base for a pull request. Check that the base is **jteijema/inkypi-next:main**.

## Report a problem

Check [troubleshooting](docs/troubleshooting.md) first. Include the dashboard
version and the shortest steps that reproduce the problem. For a refresh bug,
include the frame’s time zone, default display, refresh interval and whether
you used **Show now** or waited for an automatic update. For an exception,
include the selected days, **All day** or the start and end times, and its
refresh interval. If you still use playlists or timed entries, describe those instead.

Use made-up event names and times. Calendar subscription URLs can grant access
to the whole calendar. Remove them, API keys and personal details before sharing
anything. Share only the log lines needed to explain the problem.

## Propose a change

1. Follow the [development guide](docs/development.md) to run with a mock display.
2. Keep the change focused. Include a regression test for a bug and update any
   affected instructions. Use sample data and mock external services.
3. Run `python -m pytest -q` and `git diff --check`. Explain what you verified
   and what still needs a real panel. For visual changes, include a sanitized
   screenshot or preview if possible.

An AI agent handles issues. [@jteijema](https://github.com/jteijema) reviews pull requests.

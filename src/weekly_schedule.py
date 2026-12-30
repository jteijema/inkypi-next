"""Default display and non-overlapping exceptions in the frame's local time."""

import re
from datetime import datetime


DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY = 24 * 60
WEEK = 7 * DAY


def minutes(clock):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
        raise ValueError("Choose valid start and end times.")
    return int(clock[:2]) * 60 + int(clock[3:])


def windows(rule):
    """Split Sunday nights at the week boundary. End points are exclusive."""
    if rule.get("all_day"):
        start, duration = 0, DAY
    else:
        start, end = minutes(rule["start"]), minutes(rule["end"])
        duration = (end - start) % DAY
        if not duration:
            raise ValueError("Choose different times or select All day.")
    for day in rule["days"]:
        left = day * DAY + start
        right = left + duration
        yield left, min(right, WEEK)
        if right > WEEK:
            yield 0, right - WEEK


def check_exception(candidate, exceptions):
    if not candidate["days"] or any(day not in range(7) for day in candidate["days"]):
        raise ValueError("Choose at least one day of the week.")
    spans = list(windows(candidate))
    for other in exceptions:
        if other["id"] == candidate["id"]:
            continue
        for start, end in windows(other):
            if any(left < end and start < right for left, right in spans):
                days = ", ".join(DAYS[d] for d in other["days"])
                hours = "all day" if other.get("all_day") else f"{other['start']}–{other['end']}"
                raise ValueError(
                    f"Overlaps {other['item'][1]} ({days}, {hours}). "
                    "Choose different days or hours, or change that exception."
                )


def active_rule(schedule, when):
    minute = when.weekday() * DAY + when.hour * 60 + when.minute
    for rule in schedule["exceptions"]:
        if any(start <= minute < end for start, end in windows(rule)):
            return rule
    return schedule["default"]


def next_update(schedule, now, last):
    """Return the next automatic update, or the current minute if overdue.

    Intervals count elapsed minutes. Exception boundaries follow the frame's
    clock, including repeated or skipped local times at daylight saving changes.
    """
    minute = int(now.timestamp()) // 60
    rule = active_rule(schedule, now)
    if not last or last["rule"] != rule or last["minute"] > minute:
        return now.replace(second=0, microsecond=0), rule

    due = last["minute"] + rule["interval"]
    if due <= minute:
        return now.replace(second=0, microsecond=0), rule

    # Look back to the last automatic check as well: a reboot or slow render
    # can span an entire exception, even when the current item is unchanged.
    if schedule["exceptions"]:
        spans = [(left, right, entry) for entry in schedule["exceptions"]
                 for left, right in windows(entry)]
        for tick in range(last["minute"] + 1, due + 1):
            when = datetime.fromtimestamp(tick * 60, now.tzinfo)
            local = when.weekday() * DAY + when.hour * 60 + when.minute
            other = next((entry for left, right, entry in spans if left <= local < right),
                         schedule["default"])
            if other != rule:
                if tick <= minute:
                    return now.replace(second=0, microsecond=0), rule
                return when, other
    return datetime.fromtimestamp(due * 60, now.tzinfo), rule

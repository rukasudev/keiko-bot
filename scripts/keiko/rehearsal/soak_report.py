"""Read the soak's CSV and say whether v1 keeps its memory, against v0.9's growth.

python3 -m rehearsal.soak_report /opt/keiko-rehearsal/evidence/soak.csv [--warmup-hours 2]

The curve read is the current process only (the last StartedAt), after a warm-up. The
growth is a least-squares slope of the resident memory in MB (10^6 bytes) a day, the
unit of the Grafana alert "Memory growing" (docs/releasing.md): more than 10 MB a day
over 6 hours, for 6 hours. It runs on the VM's own Python, 3.9.
"""

from __future__ import annotations

import argparse
import csv
import sys

DAY = 86400
MEGABYTE = 1e6
GIB = 1024**3
LIMIT = 1536 * 1024**2
ALERT_MB_A_DAY = 10
ALERT_WINDOW = 6 * 3600
MIN_HOURS = 48
GAP_SECONDS = 15 * 60
V090_MB_A_DAY = 27
V091_MB_A_DAY = 61


def main(argv: list[str]) -> int:
    """Print the report of the CSV named first; 0 only when the soak passed."""
    parser = argparse.ArgumentParser()
    parser.add_argument("csv")
    parser.add_argument("--warmup-hours", type=float, default=2)
    options = parser.parse_args(argv)
    with open(options.csv, encoding="utf-8") as handle:
        rows = [
            row for row in csv.DictReader(handle) if row["status"] not in ("absent", "")
        ]
    if not rows:
        print("# Rehearsal memory soak\n\nNo sample of keiko-bot yet.")
        return 1

    process, kept = current_process(rows, options.warmup_hours)
    lines = [
        "# Rehearsal memory soak",
        "",
        f"- Process: started at {process[0]['started_at']}, {len(process)} samples; "
        f"{len(kept)} after the {options.warmup_hours:g} h warm-up.",
    ]
    if len(kept) < 2:
        print("\n".join([*lines, "- No sample after the warm-up yet."]))
        return 1

    measured = measure(rows, kept)
    reasons = failures(measured)
    print("\n".join([*lines, *described(measured), "", verdict(reasons, measured)]))
    return 0 if not reasons else 1


def current_process(rows: list[dict], warmup_hours: float) -> tuple[list, list]:
    """The samples of the last process, and those past its warm-up."""
    started = rows[-1]["started_at"]
    process = [row for row in rows if row["started_at"] == started and row["rss_bytes"]]
    first = int(process[0]["epoch"]) if process else 0
    kept = [row for row in process if int(row["epoch"]) - first >= warmup_hours * 3600]
    return process, kept


def measure(rows: list[dict], kept: list[dict]) -> dict:
    """The numbers the report and the verdict read."""
    points = [(int(row["epoch"]), float(row["rss_bytes"])) for row in kept]
    cgroup = [
        (int(row["epoch"]), float(row["cgroup_bytes"]))
        for row in kept
        if row["cgroup_bytes"]
    ]
    last_day = [point for point in points if point[0] >= points[-1][0] - DAY]
    return {
        "points": points,
        "first": kept[0],
        "last": kept[-1],
        "hours": (points[-1][0] - points[0][0]) / 3600,
        "growth": slope(points) * DAY / MEGABYTE,
        "growth_last_day": slope(last_day) * DAY / MEGABYTE,
        "cgroup_growth": slope(cgroup) * DAY / MEGABYTE if cgroup else float("nan"),
        "peak": max(value for _, value in points),
        "peak_cgroup": max((value for _, value in cgroup), default=0),
        "streak": longest_alert_streak(points),
        "restarts": int(rows[-1]["restarts"] or 0),
        "oom": any(row["oom_killed"] == "true" for row in rows),
        "gaps": [
            later - earlier
            for (earlier, _), (later, _) in zip(points, points[1:])
            if later - earlier > GAP_SECONDS
        ],
        "grown": grown_structures(held(kept[0]), held(kept[-1])),
    }


def slope(points: list[tuple[int, float]]) -> float:
    """The least-squares slope of (seconds, bytes) points, in bytes a second."""
    count = len(points)
    if count < 2:
        return 0.0

    mean_moment = sum(moment for moment, _ in points) / count
    mean_value = sum(value for _, value in points) / count
    spread = sum((moment - mean_moment) ** 2 for moment, _ in points)
    if spread == 0:
        return 0.0

    return (
        sum((moment - mean_moment) * (value - mean_value) for moment, value in points)
        / spread
    )


def longest_alert_streak(points: list[tuple[int, float]]) -> float:
    """The longest run, in seconds, of samples whose last 6 hours grew past the alert."""
    longest = 0.0
    start = None
    for index, (moment, _) in enumerate(points):
        window = [
            point for point in points[: index + 1] if point[0] >= moment - ALERT_WINDOW
        ]
        covered = moment - window[0][0] >= ALERT_WINDOW * 0.9
        firing = covered and slope(window) * DAY / MEGABYTE > ALERT_MB_A_DAY
        start = (start if start is not None else moment) if firing else None
        if start is not None:
            longest = max(longest, moment - start)
    return longest


def held(row: dict) -> dict[str, float]:
    """The `keiko_held_entries` of one sample, by structure."""
    found = {}
    for item in row["held_entries"].split(";"):
        name, _, value = item.partition("=")
        try:
            found[name] = float(value)
        except ValueError:
            continue
    return found


def grown_structures(first: dict[str, float], last: dict[str, float]) -> list[str]:
    """The structures that more than doubled and gained more than 100 entries."""
    return [
        f"{name} {first.get(name, 0):.0f} → {value:.0f}"
        for name, value in sorted(last.items())
        if value > 2 * first.get(name, 0) and value - first.get(name, 0) > 100
    ]


def described(measured: dict) -> list[str]:
    """The report's lines."""
    points = measured["points"]
    lines = [
        f"- Window: {measured['hours']:.1f} h, from {measured['first']['ts_utc']} "
        f"to {measured['last']['ts_utc']}; {measured['last']['guilds']} servers on Discord.",
        f"- Resident memory: {points[0][1] / MEGABYTE:.0f} MB at the start, "
        f"{points[-1][1] / MEGABYTE:.0f} MB at the end, peak "
        f"{measured['peak'] / MEGABYTE:.0f} MB.",
        f"- Growth: **{measured['growth']:+.1f} MB a day** over the window, "
        f"{measured['growth_last_day']:+.1f} MB a day over the last 24 h "
        f"(container cgroup: {measured['cgroup_growth']:+.1f} MB a day).",
        f"- For reference: v0.9.0 grew {V090_MB_A_DAY} MB a day (16 days on the VPS), "
        f"v0.9.1 about {V091_MB_A_DAY} MB a day in its first 52 h. The Memory growing "
        f"alert fires above {ALERT_MB_A_DAY} MB a day for 6 h.",
        f"- Longest stretch with the alert firing: {measured['streak'] / 3600:.1f} h.",
        f"- Peak against the limits: {measured['peak'] / GIB:.2f} GiB of the 1.2 GiB "
        f"alert, {measured['peak_cgroup'] / LIMIT * 100:.0f}% of the 1536 MiB "
        "MEMORY_LIMIT.",
        f"- Restarts: {measured['restarts']}; killed for lack of memory: "
        f"{'yes' if measured['oom'] else 'no'}.",
        "- Structures that grew (keiko_held_entries, more than doubled and +100): "
        + (", ".join(measured["grown"]) or "none"),
    ]
    if measured["gaps"]:
        lines.append(
            f"- Gaps over 15 min (the Mac asleep?): {len(measured['gaps'])}, "
            f"the longest {max(measured['gaps']) / 60:.0f} min."
        )
    return lines


def failures(measured: dict) -> list[str]:
    """Why the soak does not pass yet; empty when it passes."""
    checks = (
        (measured["hours"] < MIN_HOURS, f"only {measured['hours']:.1f} h measured"),
        (
            measured["growth"] >= ALERT_MB_A_DAY,
            f"grows {measured['growth']:.1f} MB a day",
        ),
        (
            measured["streak"] >= ALERT_WINDOW,
            "the Memory growing alert would have fired",
        ),
        (
            measured["restarts"] > 0 or measured["oom"],
            "the container restarted or died",
        ),
        (measured["peak"] >= 1.2 * GIB, "the peak passed 1.2 GiB"),
        (bool(measured["grown"]), "a structure in memory kept growing"),
    )
    return [reason for failed, reason in checks if failed]


def verdict(reasons: list[str], measured: dict) -> str:
    """The last line: passed, incomplete (only too short) or failed, and why."""
    if not reasons:
        return "**Verdict: PASSED**"

    short_only = len(reasons) == 1 and measured["hours"] < MIN_HOURS
    word = "INCOMPLETE" if short_only else "FAILED"
    return f"**Verdict: {word}** ({'; '.join(reasons)})"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

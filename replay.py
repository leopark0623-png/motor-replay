"""Offline motor command/feedback replay. All times are integer milliseconds."""
import argparse
import csv
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class Limits:
    on_rpm: int = 900
    off_rpm: int = 100
    dwell_ms: int = 100
    max_gap_ms: int = 100
    start_ms: int = 500
    stop_ms: int = 400

    def __post_init__(self):
        if any(type(v) is not int or v > 10**9 for v in asdict(self).values()):
            raise ValueError("settings must be integers up to 1e9")
        if not 0 <= self.off_rpm < self.on_rpm:
            raise ValueError("require 0 <= off_rpm < on_rpm")
        if self.max_gap_ms <= 0 or not 0 < self.dwell_ms <= min(self.start_ms, self.stop_ms):
            raise ValueError("use positive gap and dwell, with dwell within both deadlines")


@dataclass(frozen=True)
class Sample:
    ms: int
    command: int
    rpm: float


def read_log(stream):
    reader = csv.reader(stream, strict=True)
    if next(reader, None) != ["time_ms", "run", "rpm"]:
        raise ValueError("expected time_ms,run,rpm")
    rows = []
    for cells in reader:
        if len(rows) >= 20000:
            raise ValueError("maximum 20000 samples")
        try:
            t, cmd, speed = cells
            if not t.isascii() or not t.isdecimal() or cmd not in ("0", "1"):
                raise ValueError
            row = Sample(int(t), int(cmd), float(speed))
            if row.ms > 10**12 or not math.isfinite(row.rpm) or not 0 <= row.rpm <= 1e9:
                raise ValueError
            if rows and row.ms <= rows[-1].ms:
                raise ValueError
        except ValueError:
            raise ValueError(f"invalid sample or non-increasing time on line {reader.line_num}") from None
        rows.append(row)
    if len(rows) < 2:
        raise ValueError("need at least two samples")
    return rows


class Motion:
    """Retain the last confirmed speed band until the opposite band persists."""
    def __init__(self):
        self.state = None
        self.since = None
        self.candidate = None

    def observe(self, point, limits):
        target = (1 if point.rpm >= limits.on_rpm else
                  0 if point.rpm <= limits.off_rpm else None)
        if target is None or target == self.state:
            self.since = None
            return None
        if self.since is None or target != self.candidate:
            self.since, self.candidate = point.ms, target
        if point.ms - self.since < limits.dwell_ms:
            return None
        old, first = self.state, self.since
        self.state, self.since = target, None
        return old, target, first


def replay(rows, limits=Limits()):
    """Process validated samples in timestamp order, with no interpolation."""
    motion = Motion()
    previous = None
    pending = None
    events = []
    gaps = []
    edges = 0

    def close(outcome, at, **extra):
        nonlocal pending
        events.append({**pending, "outcome": outcome, "at_ms": at, **extra})
        pending = None

    for point in rows:
        now = point.ms
        edge = previous is not None and point.command != previous.command
        gap = previous is not None and now - previous.ms > limits.max_gap_ms
        if edge:
            edges += 1
        if gap:
            gaps.append([previous.ms, now])
            if pending:
                close("gap", now)
            motion = Motion()
        if pending and now > pending["deadline_ms"]:
            close("timeout", pending["deadline_ms"])
        if edge:
            if pending:
                close("reversed", now)
            delay = limits.start_ms if point.command else limits.stop_ms
            pending = {"kind": "start" if point.command else "stop",
                       "command_ms": now, "deadline_ms": now + delay}
            # Pre-command samples cannot count towards response dwell.
            motion.since = None
            if gap or motion.state is None:
                close("unknown_origin", now)
            elif motion.state == point.command:
                close("already_at_target", now)

        transition = motion.observe(point, limits)
        if transition:
            old, target, first = transition
            if pending and target == point.command:
                close("confirmed", now, first_sample_ms=first,
                      latency_ms=now - pending["command_ms"])
            elif target != point.command:
                events.append({"kind": "feedback", "outcome": "mismatch",
                               "at_ms": now, "run": point.command, "observed": target})
            elif old is not None:
                events.append({"kind": "feedback", "outcome": "recovered", "at_ms": now})
        # A confirmation exactly at the deadline counts. A gap after it cannot
        # invalidate a timeout that is already fully observed.
        if pending and now == pending["deadline_ms"]:
            close("timeout", now)
        previous = point
    if pending:
        close("truncated", previous.ms)
    outcomes = {event["outcome"] for event in events}
    if outcomes & {"timeout", "mismatch"}:
        verdict = "fail"
    elif gaps or not edges or outcomes - {"confirmed"}:
        verdict = "review"
    else:
        verdict = "pass"
    return {"verdict": verdict, "samples": len(rows), "commands": edges,
            "confirmed": sum(e["outcome"] == "confirmed" for e in events),
            "gaps_ms": gaps, "limits": asdict(limits), "events": events}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--svg", type=Path, help="write a new timeline file")
    for name, default in asdict(Limits()).items():
        parser.add_argument("--" + name.replace("_", "-"), type=int, default=default)
    args = parser.parse_args()
    try:
        limits = Limits(**{key: getattr(args, key) for key in asdict(Limits())})
        with args.csv_path.open(encoding="utf-8-sig", newline="") as stream:
            rows = read_log(stream)
        result = replay(rows, limits)
        if args.svg:
            from timeline import render
            image = render(rows, result)
            with args.svg.open("x", encoding="utf-8") as out:
                out.write(image)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return {"pass": 0, "fail": 1, "review": 3}[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Read-only streaming audit. No EEG preprocessing or scientific quality claims."""
import argparse
from collections import Counter
import json
from pathlib import Path


def inspect(directory):
    counts = Counter()
    issues = []
    try:
        metadata = json.loads((directory / "session.json").read_text(encoding="utf-8"))
        if not isinstance(metadata, dict) or not isinstance(metadata.get("state"), str):
            raise ValueError("invalid session metadata")
    except (OSError, ValueError):
        # An interrupted recorder may have flushed streams before session.json.
        # Continue the audit without assuming that any recording was finalized.
        metadata = {}
        issues.append("session.json: missing, unreadable or incomplete metadata")
    finalized = set()
    videos = set()
    for path in sorted(directory.glob("*.jsonl")):
        previous_sample = None
        with path.open("rb") as source:
            for number, line in enumerate(source, 1):
                try:
                    # Decode one line at a time so a split UTF-8 character at
                    # the end cannot hide intact records in the same buffer.
                    row = json.loads(line.decode("utf-8"))
                    if not isinstance(row, dict):
                        raise ValueError
                    kind = row.get("type", "frame" if path.name == "frames.jsonl" else "unknown")
                    if not isinstance(kind, str):
                        raise ValueError
                    if kind in ("frame", "video_finalized"):
                        video = row.get("file")
                        if not isinstance(video, str) or not video or Path(video).name != video or "\x00" in video:
                            raise ValueError
                    if kind == "sample":
                        if not isinstance(row.get("values"), list) or len(row["values"]) != 8:
                            raise ValueError
                        for key in ("host_ns", "received_host_ns"):
                            if key in row and type(row[key]) is not int:
                                raise ValueError
                except ValueError:
                    counts["malformed_rows"] += 1
                    if counts["malformed_rows"] <= 20:
                        issues.append("%s:%d: invalid/incomplete record" % (path.name, number))
                    continue
                counts[kind] += 1
                if kind in ("error", "video_frame_dropped", "screen_stop_error", "eeg_pipe_error", "sample_discontinuity"):
                    # Summarize below rather than collecting potentially unbounded messages.
                    continue
                if kind == "video_finalized":
                    if row.get("status") == 2 and not row.get("error"):
                        finalized.add(row["file"])
                    else:
                        issues.append("Video failed to finalize: " + row["file"])
                if kind == "frame":
                    videos.add(row["file"])
                if kind == 'sample':
                    if 'host_ns' not in row or 'received_host_ns' not in row:
                        counts['missing_sample_timestamps'] += 1
                    else:
                        lag = row['received_host_ns'] - row['host_ns']
                        counts['future_timestamp'] += int(lag < -5_000_000)
                        counts['stale_timestamp'] += int(lag > 250_000_000)
                        if previous_sample is not None:
                            counts['timestamp_nonmonotonic'] += int(row['host_ns'] <= previous_sample)
                        previous_sample = row['host_ns']
    if counts["malformed_rows"] > 20:
        issues.append("malformed_rows: %d (showing first 20)" % counts["malformed_rows"])
    if metadata.get("state") != "closed":
        issues.append("Session is not cleanly closed: " + metadata.get("state", "unknown"))
    for video in sorted(videos):
        if video not in finalized or not (directory / video).is_file():
            issues.append("Missing or unfinished video: " + video)
    if not videos and metadata.get('mode') != 'typing_only':
        issues.append("No encoded screen frames")
    if metadata.get("eeg_required") and counts["sample"] == 0:
        issues.append("EEG was required but no samples were recorded")
    for kind in ("error", "clock_violation", "future_timestamp", "stale_timestamp", "timestamp_nonmonotonic", "missing_sample_timestamps", "video_frame_dropped", "screen_stop_error", "eeg_pipe_error", "sample_discontinuity"):
        if counts[kind]:
            issues.append("%s: %d (review the source logs)" % (kind, counts[kind]))
    return {"directory": str(directory), "metadata_state": metadata.get("state"),
            "counts": dict(counts), "video_files": len(videos), "issues": issues,
            "passed_structural_audit": not issues}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    report = inspect(args.directory)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed_structural_audit"] else 1)

#!/usr/bin/env python3
"""Read-only streaming audit. No EEG preprocessing or scientific quality claims."""
import argparse
from collections import Counter
import json
from pathlib import Path


def inspect(directory):
    metadata = json.loads((directory / "session.json").read_text())
    counts = Counter()
    issues = []
    finalized = set()
    videos = set()
    for path in sorted(directory.glob("*.jsonl")):
        previous_sample = None
        with path.open() as source:
            for number, line in enumerate(source, 1):
                try:
                    row = json.loads(line)
                except ValueError:
                    issues.append("%s:%d: invalid/incomplete JSON" % (path.name, number))
                    continue
                kind = row.get("type", "frame" if path.name == "frames.jsonl" else "unknown")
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
                if kind == "sample" and len(row.get("values", [])) != 8:
                    issues.append("EEG sample width is not eight")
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

#!/usr/bin/env python3
"""Eight-channel LSL -> JSONL. Importable without pylsl for offline tests.

Read mach_absolute_time directly: older Python versions have a process-relative
monotonic origin. Retain original LSL timestamps and correction for audit/rebuild.
"""
import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import signal
import sys
import time
from collections import deque


class ClockQuality:
    """Causality/freshness checks, not a claim of physical timing accuracy."""
    def __init__(self, future_ms=5, age_ms=250):
        self.future_ns = future_ms * 1e6
        self.age_ns = age_ms * 1e6
        self.previous = None
        self.lags = deque(maxlen=15000)

    def observe(self, record):
        stamp, received = record['host_ns'], record['received_host_ns']
        lag = received - stamp
        if lag < -self.future_ns:
            raise ValueError('EEG timestamp is %.1f ms in the future; fix the source adapter clock anchor/sample-rate mapping' % (-lag / 1e6))
        if lag > self.age_ns:
            raise ValueError('EEG sample is %.1f ms old; clear source backlog and verify timestamp mapping' % (lag / 1e6))
        if self.previous is not None and stamp <= self.previous:
            raise ValueError('Mapped EEG timestamps went backwards or repeated')
        self.previous = stamp
        self.lags.append((received, lag))
        record['receipt_minus_sample_ns'] = lag

    def summary(self):
        lags = sorted(lag for _, lag in self.lags)
        return {'type': 'clock_quality', 'host_ns': host_ns(),
                'receipt_minus_sample_min_ns': lags[0],
                'receipt_minus_sample_median_ns': lags[len(lags)//2],
                'receipt_minus_sample_max_ns': lags[-1],
                'physical_alignment_verified': False}


def clock_mapping(local_clock, samples=7):
    candidates = []
    for _ in range(samples):
        before = host_ns()
        lsl = local_clock()
        after = host_ns()
        candidates.append((after-before, (before+after)//2, lsl))
    bracket, midpoint, lsl = min(candidates)
    return midpoint-round(lsl*1e9), midpoint, lsl, bracket

_CLOCK = None


def host_ns():
    """CoreMedia-compatible host time, independent of Python's clock origin."""
    global _CLOCK
    if _CLOCK is None:
        class Timebase(ctypes.Structure):
            _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        absolute = library.mach_absolute_time
        absolute.argtypes = []
        absolute.restype = ctypes.c_uint64
        info = library.mach_timebase_info
        info.argtypes = [ctypes.POINTER(Timebase)]
        info.restype = ctypes.c_int
        scale = Timebase()
        if info(ctypes.byref(scale)) != 0 or scale.denom == 0:
            raise RuntimeError("Cannot read macOS host clock timebase")
        _CLOCK = (library, absolute, scale.numer, scale.denom)
    _, absolute, numer, denom = _CLOCK
    return absolute() * numer // denom


def emit(record):
    print(json.dumps(record, allow_nan=False, separators=(",", ":")), flush=True)


def choose_stream(streams, name, channels):
    matches = [s for s in streams if s.type().upper() == "EEG"
               and (not name or s.name() == name)]
    if len(matches) != 1:
        raise ValueError("Expected exactly one matching EEG stream; found %d. Set an exact stream name." % len(matches))
    stream = matches[0]
    if stream.channel_count() != channels:
        raise ValueError("Expected %d EEG channels; stream advertises %d" % (channels, stream.channel_count()))
    if stream.nominal_srate() <= 0:
        raise ValueError("EEG stream must advertise a positive sampling rate")
    return stream


def map_sample(values, source_time, correction, offset_ns, received_ns, channels):
    if len(values) != channels or not all(math.isfinite(float(v)) for v in values):
        raise ValueError("EEG sample has invalid width or nonfinite values")
    if not math.isfinite(source_time) or source_time <= 0:
        raise ValueError("EEG sample has invalid source timestamp")
    return {"type": "sample", "values": [float(v) for v in values],
            "source_lsl_seconds": source_time, "clock_correction_seconds": correction,
            "host_ns": round((source_time + correction) * 1e9) + offset_ns,
            "received_host_ns": received_ns}


def run(args):
    import pylsl

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    # Collect for the full window so the first discovered device cannot hide an
    # ambiguous second device. Do not silently attach to a different headset.
    streams = pylsl.resolve_streams(wait_time=3)
    info = choose_stream(streams, args.stream_name, args.channels)
    # No automatic recovery into a possibly different device after disconnection.
    inlet = pylsl.StreamInlet(info, max_buflen=10, recover=False)
    try:
        inlet.open_stream(timeout=3)
        full_info = inlet.info(timeout=3)
        emit({"type": "stream_metadata", "name": info.name(), "source_id": info.source_id(),
              "uid": info.uid(), "channels": info.channel_count(), "nominal_srate": info.nominal_srate(),
              "lsl_xml": full_info.as_xml(), "units": "as advertised in lsl_xml; not inferred",
              "host_clock": "mach_absolute_time via libSystem (nanoseconds)"})
        last_sample = time.monotonic()
        next_anchor = 0
        correction = 0
        offset = 0
        sequence = 0
        previous_time = None
        quality = ClockQuality(args.max_future_ms, args.max_age_ms)
        first_received = None
        ready_sent = False
        while running:
            now = time.monotonic()
            if now >= next_anchor:
                correction = inlet.time_correction(timeout=2)
                offset, midpoint, lsl, bracket = clock_mapping(pylsl.local_clock)
                emit({"type": "clock_anchor", "host_ns": midpoint,
                      "lsl_seconds": lsl, "lsl_to_host_offset_ns": offset,
                      "clock_correction_seconds": correction, "local_mapping_bracket_ns": bracket})
                if quality.lags:
                    emit(quality.summary())
                if sequence == 0:
                    discarded = inlet.flush()
                    emit({"type": "startup_buffer_discarded", "samples": discarded, "host_ns": host_ns()})
                    last_sample = time.monotonic()
                next_anchor = now + 5
            values, timestamp = inlet.pull_sample(timeout=0.25)
            received = host_ns()
            if values is None:
                if time.monotonic() - last_sample > 5:
                    raise RuntimeError("No EEG samples for five seconds; recording must pause")
                continue
            record = map_sample(values, timestamp, correction, offset, received, args.channels)
            try:
                quality.observe(record)
            except ValueError as exc:
                emit({'type': 'clock_violation', 'message': str(exc), 'rejected_sample': record,
                      'host_ns': received})
                raise
            if first_received is None:
                first_received = received
            if previous_time is not None:
                delta = timestamp - previous_time
                expected = 1 / info.nominal_srate()
                if delta <= 0 or delta > 1.5 * expected:
                    emit({"type": "sample_discontinuity", "source_delta_seconds": delta,
                          "expected_delta_seconds": expected, "host_ns": received})
            previous_time = timestamp
            record["sequence"] = sequence
            emit(record)
            if not ready_sent and args.ready_file and received-first_received >= args.calibration_seconds*1e9:
                target = Path(args.ready_file)
                temporary = target.with_suffix(".tmp")
                temporary.write_text(json.dumps({"first_sample_host_ns": record["host_ns"], "channels": args.channels}))
                os.replace(temporary, target)
                ready_sent = True
            sequence += 1
            last_sample = time.monotonic()
        emit({"type": "bridge_stopped", "samples": sequence, "host_ns": host_ns()})
    finally:
        inlet.close_stream()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stream-name", default="")
    parser.add_argument("--channels", type=int, default=8)
    parser.add_argument("--ready-file", default="")
    parser.add_argument('--max-future-ms', type=float, default=5)
    parser.add_argument('--max-age-ms', type=float, default=250)
    parser.add_argument('--calibration-seconds', type=float, default=2)
    args = parser.parse_args()
    if not all(math.isfinite(v) and v >= 0 for v in
               (args.max_future_ms, args.max_age_ms, args.calibration_seconds)):
        parser.error('Timing limits must be finite and nonnegative')
    if sys.platform != "darwin":
        parser.error("The native recorder clock mapping requires macOS")
    try:
        run(args)
    except Exception as exc:
        print("EEG bridge failed: %s" % exc, file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

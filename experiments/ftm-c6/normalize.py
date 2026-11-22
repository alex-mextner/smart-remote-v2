#!/usr/bin/env python3
"""Convert directed ESP-IDF session reports to spatial-fusion v1 range events."""

import argparse
import json
import math
import sys
from pathlib import Path

from spatial_fusion.events import parse_event, write_jsonl


def integer(row, key, low, high):
    value = row.get(key)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"invalid {key}")
    return value


def normalize(lines, calibration):
    source = calibration["initiator_id"]
    synthetic = calibration["synthetic"]
    if not isinstance(source, str) or not source.strip() or type(synthetic) is not bool:
        raise ValueError("invalid source identity or synthetic marker")
    anchors = calibration["responders"]
    prior = {}
    for number, line in enumerate(lines, 1):
        if len(line) > 8192:
            raise ValueError(f"line {number} is too long")
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") in (
            "unsupported_revision",
            "responder_unconfigured_wifi_off",
        ):
            continue
        if integer(row, "schema", 1, 1) != 1:
            raise ValueError("unsupported schema")
        bssid = row["bssid"].lower()
        if bssid not in anchors:
            raise ValueError(f"unsurveyed responder at line {number}")
        anchor = anchors[bssid]
        channel = integer(row, "channel", 1, 11)
        if channel != anchor["channel"]:
            raise ValueError(f"channel mismatch at line {number}")
        boot = integer(row, "boot", 1, 2**32 - 1)
        attempt = integer(row, "attempt", 1, 100)
        start = integer(row, "start_us", 0, 2**63 - 1)
        end = integer(row, "report_us", start, 2**63 - 1)
        old_attempt, old_end = prior.get(boot, (0, -1))
        if attempt <= old_attempt or start < old_end:
            raise ValueError(f"duplicate or nonmonotonic report at line {number}")
        prior[boot] = (attempt, end)
        if row["status"] in ("report_failed", "start_failed", "timeout"):
            continue
        if row["status"] != "ok" or integer(row, "sdk_status", 0, 0) != 0:
            raise ValueError(f"unknown result at line {number}")
        integer(row, "entries", 1, 255)
        centimeters = integer(row, "distance_cm", 0, 2**32 - 2)
        bias = anchor["range_bias_m"]
        if type(bias) not in (int, float) or not math.isfinite(bias):
            raise ValueError("invalid range bias")
        raw = {
            "schema_version": 1,
            "type": "range",
            "synthetic": synthetic,
            "event_id": f"{source}:{boot}:{attempt}",
            "source_id": source,
            "target_id": calibration["target_id"],
            "frame_id": calibration["frame_id"],
            "clock_id": f"{source}:boot:{boot}",
            # ESP-IDF does not give a global timestamp for its session distance estimate.
            "timestamp": (start + end) / 2_000_000,
            "data": {
                "anchor_id": anchor["anchor_id"],
                "anchor_position_m": anchor["position_m"],
                "anchor_covariance_m2": anchor["position_covariance_m2"],
                "variance_m2": anchor["range_variance_m2"],
                "range_m": centimeters / 100 - bias,
            },
        }
        yield parse_event(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calibration", type=Path)
    parser.add_argument("reports", type=Path)
    args = parser.parse_args()
    with args.calibration.open() as config, args.reports.open() as records:
        write_jsonl(normalize(records, json.load(config)), sys.stdout)


if __name__ == "__main__":
    main()

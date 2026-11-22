"""Consume normalized JSONL and optionally publish fresh physical estimates to HA."""

import argparse
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import stat
import sys
import time

import aiohttp
from spatial_fusion.filter import FilterConfig, FilterState

from .ha import HAClient, HAError, position_command
from .stream import ClockAlignment, FusionSession


def strict_json(text):
    def pairs(rows):
        result = {}
        for key,value in rows:
            if key in result: raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def invalid(_): raise ValueError("nonfinite JSON number")
    return json.loads(text, object_pairs_hook=pairs, parse_constant=invalid)


def load_config(path, *, live):
    raw = path.read_bytes()
    if len(raw) > 262144: raise ValueError("config too large")
    config = strict_json(raw)
    required = {"schema_version","synthetic","target_id","frame_id","body_frame_id",
                "clock_id","initial_state","clock_uncertainty_s","validation"}
    optional = {"clock_alignments","filter","ha_url","ieee","wall_clock_uncertainty_s"}
    if not isinstance(config,dict) or not required <= config.keys() or config.keys()-required-optional:
        raise ValueError("config fields do not match schema")
    if type(config["schema_version"]) is not int or config["schema_version"] != 1:
        raise ValueError("unsupported config version")
    if type(config["synthetic"]) is not bool:
        raise ValueError("synthetic must be boolean")
    evidence = config["validation"]
    if not isinstance(evidence,dict) or set(evidence) != {"method","reference","error_bound_m"}:
        raise ValueError("explicit validation evidence is required")
    if not isinstance(evidence["reference"],str) or not evidence["reference"]:
        raise ValueError("validation reference is required")
    if live:
        if config["synthetic"] or evidence["method"] != "held_out_physical_trace":
            raise ValueError("live mode requires physical held-out validation, not synthetic fixtures")
        if not {"ha_url","ieee","wall_clock_uncertainty_s"} <= config.keys():
            raise ValueError("live mode requires HA endpoint, paired IEEE and clock-error bound")
        bound = config["wall_clock_uncertainty_s"]
        if type(bound) not in (int,float) or not 0 <= bound <= .05:
            raise ValueError("synchronize publisher/HA wall clocks within 50 ms before live use")
    elif evidence["method"] not in {"held_out_physical_trace","synthetic_fixture"}:
        raise ValueError("unknown validation method")
    initial = config["initial_state"]
    if not isinstance(initial,dict) or "covariance" not in initial or "timestamp_s" not in initial:
        raise ValueError("an explicit initial state, time and covariance are required")
    tracker = FusionSession(target_id=config["target_id"], frame_id=config["frame_id"],
                            body_frame_id=config["body_frame_id"], clock_id=config["clock_id"],
                            initial_state=FilterState(**initial), synthetic=config["synthetic"],
                            clock_uncertainty_s=config["clock_uncertainty_s"],
                            validation_error_m=evidence["error_bound_m"],
                            config=FilterConfig(**config.get("filter",{})))
    alignments = {}
    for row in config.get("clock_alignments",[]):
        align = ClockAlignment(**row)
        if align.target_clock_id != config["clock_id"] or align.uncertainty_s > tracker.clock_uncertainty_s:
            raise ValueError("clock alignment does not match fusion clock/error budget")
        if align.source_clock_id in alignments: raise ValueError("duplicate clock alignment")
        alignments[align.source_clock_id] = align
    return config, tracker, alignments


def decode_line(line, alignments):
    if len(line) > 65536: raise ValueError("event line exceeds limit")
    text = line.decode('utf-8') if isinstance(line,bytes) else line
    text = text.strip()
    if text.startswith('@imu '): text = text[5:]
    elif not text.startswith('{'): return None  # ordinary ESP-IDF logs / @mag diagnostics
    raw = strict_json(text)
    if not isinstance(raw,dict): raise ValueError("event must be an object")
    align = alignments.get(raw.get('clock_id'))
    return align.map(raw) if align else raw


def token_from_file(path):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 4096:
        raise ValueError("token file must be a private regular file, mode 0600, at most 4 KiB")
    return path.read_text().strip()


async def publish_latest(tracker, config, token, stopped, counts):
    while not stopped.is_set():
        try:
            async with HAClient(config["ha_url"], token, timeout_s=2.) as client:
                # Authenticate once, then bound each position RPC more tightly.
                client.timeout_s = .2
                while not stopped.is_set():
                    now = time.monotonic()
                    estimate = tracker.publication(now_s=now)
                    if estimate["eligible"]:
                        estimate["valid_for_s"] -= config["wall_clock_uncertainty_s"]
                        if estimate["valid_for_s"] > .02:
                            command = position_command(estimate, config["ieee"],
                                                       now_s=time.monotonic(), wall_now_s=time.time())
                            await client.call('smart_remote_v2/position', **command)
                            counts['published'] += 1
                    try:
                        await asyncio.wait_for(stopped.wait(), timeout=.1)
                    except TimeoutError:
                        pass
        except HAError as error:
            if error.code in {'authentication_failed','unauthorized','unknown_command','invalid_format'}:
                stopped.set()
                raise
            counts['connection_failures'] += 1
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
            counts['connection_failures'] += 1
        if not stopped.is_set():
            try: await asyncio.wait_for(stopped.wait(), timeout=1.)
            except TimeoutError: pass


async def live(config, tracker, alignments, token):
    # A live pipe/FIFO makes acquisition explicit; a file is replayed with --replay.
    if not stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode):
        raise ValueError("live mode reads a current measurement pipe/FIFO on stdin")
    reader = asyncio.StreamReader(limit=65537)
    protocol = asyncio.StreamReaderProtocol(reader)
    transport,_ = await asyncio.get_running_loop().connect_read_pipe(lambda:protocol, sys.stdin.buffer)
    stopped = asyncio.Event()
    counts = {'published':0, 'connection_failures':0, 'invalid_events':0}
    publisher = asyncio.create_task(publish_latest(tracker, config, token, stopped, counts))
    try:
        while not stopped.is_set():
            read_task = asyncio.create_task(reader.readline())
            done,_ = await asyncio.wait({read_task,publisher}, return_when=asyncio.FIRST_COMPLETED)
            if publisher in done:
                read_task.cancel()
                with suppress(asyncio.CancelledError): await read_task
                await publisher
                break
            line = await read_task
            if not line: break
            try:
                event = decode_line(line,alignments)
                if event is not None: tracker.ingest(event, now_s=time.monotonic())
            except (ValueError, KeyError, TypeError, ArithmeticError):
                counts['invalid_events'] += 1
    finally:
        stopped.set(); transport.close(); publisher.cancel()
        with suppress(asyncio.CancelledError): await publisher
    counts.update(accepted=tracker.accepted_count,rejected=tracker.rejected_count,
                  context_only=tracker.context_count)
    return counts


def replay(path, tracker, alignments):
    count = 0
    with path.open('rb') as source:
        while line := source.readline(65537):
            count += 1
            if count > 100000: raise ValueError("replay line limit exceeded")
            row = decode_line(line,alignments)
            if row is not None:
                # Replay has no network path. Its simulated now is acquisition time.
                tracker.ingest(row, now_s=row['timestamp'])
    return dict(mode='replay', synthetic=tracker.synthetic, lines=count,
                accepted=tracker.accepted_count,rejected=tracker.rejected_count,
                context_only=tracker.context_count,state=tracker.estimator.snapshot().to_dict(),
                publication=tracker.publication(now_s=tracker.estimator.snapshot().timestamp_s))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--replay',type=Path)
    mode.add_argument('--live',action='store_true')
    parser.add_argument('--token-file',type=Path)
    args = parser.parse_args()
    try:
        config,tracker,alignments = load_config(args.config, live=args.live)
        if args.live:
            if not args.token_file: raise ValueError('live mode requires --token-file')
            result = asyncio.run(live(config,tracker,alignments,token_from_file(args.token_file)))
        else:
            if args.token_file: raise ValueError('replay never accepts an HA token')
            result = replay(args.replay,tracker,alignments)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    except (ValueError,TypeError,KeyError,OSError,HAError) as error:
        print(f'fusion bridge stopped: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == '__main__': main()

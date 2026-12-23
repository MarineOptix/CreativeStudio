#!/usr/bin/env python3
"""Acceptance checks for a built pilot. Read-only, no network."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".deps"))

from build import find_ffmpeg  # noqa: E402


def ffmpeg_info(ffmpeg: str, video: Path) -> str:
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(video)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    return proc.stderr


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("job", help="path to job.json")
    args = parser.parse_args()

    job_path = Path(args.job).resolve()
    job = json.loads(job_path.read_text(encoding="utf-8"))
    base = job_path.parent
    video = (base / job["output"]).resolve()
    fmt = job["format"]
    want_duration = float(fmt["duration"])
    want_frames = round(want_duration * int(fmt["fps"]))
    want_size = f"{fmt['width']}x{fmt['height']}"
    problems: list[str] = []
    warnings: list[str] = []

    print(f"checking {video}")
    if not video.exists():
        print("FAIL: output does not exist")
        raise SystemExit(1)

    info = ffmpeg_info(find_ffmpeg(), video)
    duration_match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", info)
    duration = None
    if duration_match:
        duration = (int(duration_match.group(1)) * 3600
                    + int(duration_match.group(2)) * 60
                    + float(duration_match.group(3)))
    else:
        problems.append("duration not found")

    if duration is not None and abs(duration - want_duration) > 1 / int(fmt["fps"]) + 0.02:
        problems.append(f"duration {duration:.3f}s, expected {want_duration:.3f}s")

    if f", {want_size}" not in info:
        # Stream lines use "720x1280" and a comma before it in most builds.
        if want_size not in info:
            problems.append(f"resolution is not {want_size}")
    if f"{fmt['fps']} fps" not in info:
        problems.append(f"fps is not {fmt['fps']}")
    if "Audio:" not in info:
        problems.append("audio stream missing")

    decode = subprocess.run(
        [find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
         "-i", str(video), "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    if decode.returncode != 0 or decode.stderr.strip():
        problems.append(f"decode errors: {decode.stderr.strip()[:300]}")

    progress = subprocess.run(
        [find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostats",
         "-progress", "pipe:1", "-i", str(video), "-map", "0:v:0",
         "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    counts = re.findall(r"frame=(\d+)", progress.stdout)
    frames = int(counts[-1]) if counts else None
    if frames != want_frames:
        problems.append(f"video frames {frames}, expected {want_frames}")

    voice = job.get("voiceover") or {}
    if not voice.get("file") and voice.get("status") != "silent":
        warnings.append("voiceover is pending: output is silent, not a final cut")
    if job.get("draft_badge"):
        warnings.append("draft badge is burned in")

    print(f"  duration: {duration}s" if duration is not None else "  duration: ?")
    print(f"  frames:   {frames}")
    print(f"  format:   {want_size} @ {fmt['fps']} fps")
    for warning in warnings:
        print(f"WARN: {warning}")
    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        raise SystemExit(1)
    print("OK: structural checks passed")


if __name__ == "__main__":
    main()

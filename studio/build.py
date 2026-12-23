#!/usr/bin/env python3
"""Build a vertical PassMuster-style short from a job.json.

Local only. No network calls, no paid APIs. Every scene can be replaced by
editing one timeline entry and rebuilding; untouched scenes produce identical
bytes (the encoder is deterministic for the same input and arguments).

Usage:
    python studio/build.py jobs/pilot-c-15s/job.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".deps"))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FONT_BOLD = Path(r"C:\Windows\Fonts\arialbd.ttf")
FONT_REGULAR = Path(r"C:\Windows\Fonts\arial.ttf")

CAPTION_FONT_SIZE = 44
CAPTION_MAX_WIDTH = 600
CAPTION_BOTTOM_MARGIN = 360  # keep clear of the platform UI


def find_ffmpeg() -> str:
    for env_name in ("FFMPEG_BINARY", "FFMPEG"):
        value = os.environ.get(env_name)
        if value and Path(value).exists():
            return value
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    raise SystemExit(
        "ffmpeg not found. Run .\\setup.ps1 from the studio root "
        "or set FFMPEG_BINARY."
    )


def run(cmd: list[str], cwd: Path | None = None) -> None:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        print("FFMPEG FAILED:", " ".join(cmd), file=sys.stderr)
        print(proc.stderr[-6000:], file=sys.stderr)
        raise SystemExit(proc.returncode)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def resolve(base: Path, value: str) -> Path:
    p = Path(value)
    return (base / p).resolve() if not p.is_absolute() else p.resolve()


def validate_timeline(job: dict) -> None:
    duration = float(job["format"]["duration"])
    timeline = sorted(job["timeline"], key=lambda x: float(x["start"]))
    cursor = 0.0
    for entry in timeline:
        start, end = float(entry["start"]), float(entry["end"])
        if abs(start - cursor) > 1e-6:
            raise SystemExit(
                f"Timeline gap/overlap before {entry['id']}: "
                f"expected {cursor:.3f}, got {start:.3f}"
            )
        if end <= start:
            raise SystemExit(f"Entry {entry['id']} has non-positive duration")
        cursor = end
    if abs(cursor - duration) > 1e-6:
        raise SystemExit(
            f"Timeline ends at {cursor:.3f}s, job duration is {duration:.3f}s"
        )


def encode_video_segment(ffmpeg: str, entry: dict, dst: Path, base: Path,
                         w: int, h: int, fps: int) -> None:
    src = resolve(base, entry["source"])
    if not src.exists():
        raise SystemExit(f"Missing scene source: {src}")
    src_in = float(entry.get("source_in", 0.0))
    src_out = float(entry["source_out"])
    if src_out <= src_in:
        raise SystemExit(f"{entry['id']}: source_out must exceed source_in")

    crop = entry.get("crop")
    if not crop:
        raise SystemExit(f"{entry['id']}: crop is required for video sources")
    cw, ch, cx, cy = int(crop["w"]), int(crop["h"]), int(crop["x"]), int(crop["y"])
    if abs((cw / ch) - (w / h)) > 0.01:
        raise SystemExit(
            f"{entry['id']}: crop {cw}x{ch} does not match output {w}x{h}"
        )
    if abs((float(entry["end"]) - float(entry["start"]))
           - (src_out - src_in)) > 1e-6:
        # Retiming is intentional only when explicitly requested.
        ratio = (float(entry["end"]) - float(entry["start"])) / (src_out - src_in)
    else:
        ratio = 1.0

    frames = round((float(entry["end"]) - float(entry["start"])) * fps)
    filters = [
        f"crop={cw}:{ch}:{cx}:{cy}",
        f"scale={w}:{h}:flags=lanczos",
        f"fps={fps}",
        f"setpts=(PTS-STARTPTS)*{ratio:.9f}",
        f"fps={fps}",
        "tpad=stop_mode=clone:stop_duration=1",
        "format=yuv420p",
    ]

    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{src_in:.6f}", "-t", f"{src_out - src_in:.6f}", "-i", str(src),
        "-an", "-vf", ",".join(filters),
        "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "fast", "-crf", "16",
        "-pix_fmt", "yuv420p", str(dst),
    ]
    run(cmd)


def encode_image_segment(ffmpeg: str, entry: dict, dst: Path, base: Path,
                         w: int, h: int, fps: int) -> None:
    src = resolve(base, entry["source"])
    if not src.exists():
        raise SystemExit(f"Missing image source: {src}")
    frames = round((float(entry["end"]) - float(entry["start"])) * fps)
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-loop", "1", "-framerate", str(fps), "-i", str(src),
        "-vf", f"scale={w}:{h}:flags=lanczos,fps={fps},format=yuv420p",
        "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "fast", "-crf", "16",
        "-pix_fmt", "yuv420p", str(dst),
    ]
    run(cmd)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont,
              max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=font) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def render_caption(text: str, w: int, h: int, dst: Path) -> None:
    font = ImageFont.truetype(str(FONT_BOLD), CAPTION_FONT_SIZE)
    image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    lines = wrap_text(draw, text, font, CAPTION_MAX_WIDTH)
    line_height = CAPTION_FONT_SIZE + 14
    block_height = line_height * len(lines)
    top = h - CAPTION_BOTTOM_MARGIN - block_height
    for index, line in enumerate(lines):
        center_y = top + line_height * index + line_height // 2
        draw.text((w / 2, center_y), line, font=font, anchor="mm",
                  fill=(255, 255, 255, 255), stroke_width=4,
                  stroke_fill=(0, 0, 0, 235))
    image.save(dst)


def render_badge(text: str, w: int, h: int, dst: Path) -> None:
    font = ImageFont.truetype(str(FONT_BOLD), 24)
    image = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    pad_x, pad_y = 20, 11
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    x0, y0 = 30, 150
    x1 = x0 + text_w + pad_x * 2
    y1 = y0 + text_h + pad_y * 2
    draw.rounded_rectangle([x0, y0, x1, y1], radius=(y1 - y0) // 2,
                           fill=(246, 195, 59, 255),
                           outline=(12, 32, 75, 255), width=2)
    draw.text((x0 + pad_x + text_w / 2, y0 + pad_y + text_h / 2), text,
              font=font, anchor="mm", fill=(12, 32, 75, 255))
    image.save(dst)


def build(job_path: Path, ffmpeg: str, out_override: str | None,
          no_badge: bool) -> Path:
    job = load_json(job_path)
    base = job_path.parent
    validate_timeline(job)

    fmt = job["format"]
    w, h, fps = int(fmt["width"]), int(fmt["height"]), int(fmt["fps"])
    duration = float(fmt["duration"])
    frames = round(duration * fps)

    brand = load_json(ROOT / "brands" / job["brand"] / "brand.json")

    build_dir = base / "build"
    seg_dir = build_dir / "segments"
    cap_dir = build_dir / "captions"
    seg_dir.mkdir(parents=True, exist_ok=True)
    cap_dir.mkdir(parents=True, exist_ok=True)
    for old in seg_dir.glob("seg_*.mp4"):
        old.unlink()

    entries = sorted(job["timeline"], key=lambda x: float(x["start"]))
    segment_paths: list[Path] = []
    for index, entry in enumerate(entries):
        dst = seg_dir / f"seg_{index:02d}_{entry['id']}.mp4"
        if entry["kind"] == "video":
            encode_video_segment(ffmpeg, entry, dst, base, w, h, fps)
        elif entry["kind"] == "image":
            encode_image_segment(ffmpeg, entry, dst, base, w, h, fps)
        else:
            raise SystemExit(f"Unknown kind: {entry['kind']}")
        segment_paths.append(dst)
        print(f"scene {index:02d} {entry['id']}: {dst.name}")

    concat_list = seg_dir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in segment_paths) + "\n",
        encoding="utf-8",
    )

    # Caption and badge overlays.
    overlay_inputs: list[list[str]] = []
    overlay_paths: list[tuple[Path, str | None]] = []
    for index, cap in enumerate(job.get("captions", [])):
        cap_png = cap_dir / f"caption_{index:02d}.png"
        render_caption(cap["text"], w, h, cap_png)
        overlay_paths.append(
            (cap_png, f"enable='between(t,{float(cap['start'])},{float(cap['end'])})'")
        )
    for item in job.get("overlays", []):
        overlay_file = resolve(base, item["source"])
        if not overlay_file.exists():
            raise SystemExit(f"Missing overlay: {overlay_file}")
        overlay_paths.append(
            (overlay_file,
             f"enable='between(t,{float(item['start'])},{float(item['end'])})'")
        )
    badge_text = job.get("draft_badge")
    if badge_text and not no_badge:
        badge_png = cap_dir / "badge.png"
        render_badge(badge_text, w, h, badge_png)
        overlay_paths.append((badge_png, None))

    inputs: list[str] = ["-f", "concat", "-safe", "0", "-i", str(concat_list)]
    for p, _ in overlay_paths:
        inputs += ["-loop", "1", "-framerate", str(fps), "-i", str(p)]

    audio_index = 1 + len(overlay_paths)
    voice = job.get("voiceover") or {}
    voice_file = voice.get("file")
    if voice_file:
        voice_path = resolve(base, voice_file)
        if not voice_path.exists():
            raise SystemExit(f"Missing voiceover file: {voice_path}")
        inputs += ["-i", str(voice_path)]
        audio_filter = (
            f"[{audio_index}:a]aresample=48000,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad=whole_dur={duration},atrim=0:{duration},"
            "asetpts=PTS-STARTPTS[aout]"
        )
    else:
        inputs += [
            "-f", "lavfi", "-t", f"{duration}",
            "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        ]
        audio_filter = f"[{audio_index}:a]atrim=0:{duration},asetpts=PTS-STARTPTS[aout]"

    fade_out = float(job.get("audio_fade_out", 0) or 0)
    if fade_out > 0:
        fade_start = max(0.0, duration - fade_out)
        audio_filter = audio_filter.replace(
            "asetpts=PTS-STARTPTS[aout]",
            f"afade=t=out:st={fade_start:.3f}:d={fade_out:.3f},asetpts=PTS-STARTPTS[aout]",
        )

    filter_parts = [f"[0:v]fps={fps},format=yuv420p[base0]"]
    last = "base0"
    for i, (_, enable) in enumerate(overlay_paths):
        nxt = f"base{i + 1}"
        opts = "overlay=0:0:eof_action=pass"
        if enable:
            opts += f":{enable}"
        filter_parts.append(f"[{i + 1}:v]format=rgba[ov{i}]")
        filter_parts.append(f"[{last}][ov{i}]{opts}[{nxt}]")
        last = nxt
    filter_parts.append(audio_filter)
    filter_complex = ";".join(filter_parts)

    output = resolve(base, job["output"])
    if out_override:
        output = Path(out_override).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", f"[{last}]", "-map", "[aout]",
        "-t", f"{duration}", "-frames:v", str(frames), "-r", str(fps),
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        "-metadata", f"title={job.get('title', job['id'])}",
        "-metadata", f"comment=status={job.get('status', 'draft')}; built locally; see job.json",
        str(output),
    ]
    run(cmd)
    print(f"output -> {output} ({frames} frames, {duration:.2f}s)")
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("job", help="path to job.json")
    parser.add_argument("--out", help="override output path")
    parser.add_argument("--no-badge", action="store_true",
                        help="do not burn the draft badge")
    args = parser.parse_args()

    ffmpeg = find_ffmpeg()
    build(Path(args.job).resolve(), ffmpeg, args.out, args.no_badge)


if __name__ == "__main__":
    main()

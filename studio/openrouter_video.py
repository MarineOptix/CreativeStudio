#!/usr/bin/env python3
"""OpenRouter Video API helper for x-ai/grok-imagine-video-1.5-lite.

Safety rules:
- no network call is made by `quote` (unless --live is passed);
- `submit` is a dry run unless both --confirm and --max-usd are given;
- the API key is read only from OPENROUTER_API_KEY and never printed;
- a submitted job id is saved to disk before polling, so a timeout can be
  resumed without a new paid POST;
- 401/402/403 stop immediately; 429 backs off; failed jobs are not resubmitted.

Usage:
    python studio/openrouter_video.py quote jobs/pilot-c-15s/generation.json
    python studio/openrouter_video.py quote jobs/pilot-c-15s/generation.json --live
    python studio/openrouter_video.py submit jobs/pilot-c-15s/generation.json \
        --scene g1-port --max-usd 0.20 --confirm
    python studio/openrouter_video.py resume --state jobs/pilot-c-15s/generation-log/<job>.json
    python studio/openrouter_video.py status --job-id <id>
"""

from __future__ import annotations

import argparse
import math
import sys
import video_catalog
import visuals
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_local_env() -> None:
    """Load creative-studio/.env without overriding existing environment values."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    try:
        lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip('"').strip("'")
        if not name or not value:
            continue
        if name not in os.environ or not os.environ.get(name):
            os.environ[name] = value


load_local_env()

API_BASE = "https://openrouter.ai/api/v1"
MODELS_URL = f"{API_BASE}/videos/models"
MODEL_ID = "x-ai/grok-imagine-video-1.5-lite"
RESOLUTIONS = ("480p", "720p", "1080p")
ASPECT_RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3", "21:9", "5:2")

# Retrieved from GET /api/v1/videos/models on 2026-12-17.
# Keys are cents from OpenRouter's pricing_skus for this model.
DEFAULT_PRICING = {
    "cents_per_image_input": "1",
    "cents_per_video_output_second_480p": "2",
    "cents_per_video_output_second_720p": "3",
    "cents_per_video_output_second_1080p": "14",
}


class ApiError(RuntimeError):
    def __init__(self, status: int, body: bytes, headers: dict | None = None):
        self.status = status
        self.body = body
        self.headers = headers or {}
        super().__init__(api_message(body) or f"HTTP {status}")


def api_message(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        return body.decode("utf-8", errors="replace").strip()[:800]
    error = data.get("error", data) if isinstance(data, dict) else data
    if isinstance(error, dict):
        return str(error.get("message") or error)
    return str(error)[:800]


def http_json(method: str, url: str, key: str | None = None,
              payload: dict | None = None, timeout: int = 90) -> tuple[int, dict]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, (json.loads(raw.decode("utf-8")) if raw else {})
    except urllib.error.HTTPError as exc:
        body = exc.read()
        raise ApiError(exc.code, body, dict(exc.headers)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"network error: {exc.reason}") from exc


def download(url: str, key: str, destination: Path, timeout: int = 300) -> None:
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {key}"}
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            with temporary.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
    except urllib.error.HTTPError as exc:
        body = exc.read()
        raise ApiError(exc.code, body, dict(exc.headers)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"network error: {exc.reason}") from exc
    temporary.replace(destination)


def load_plan(path: Path) -> dict:
    plan = json.loads(path.read_text(encoding="utf-8"))
    if not plan.get("model"):
        raise SystemExit("plan is missing model")
    for scene in plan.get("scenes", []):
        for field in ("id", "duration", "prompt"):
            if field not in scene:
                raise SystemExit(f"scene is missing {field}: {scene}")
        if not 1 <= int(scene["duration"]) <= 15:
            raise SystemExit(f"{scene['id']}: duration must be 1..15 seconds")
    if not plan.get("scenes"):
        raise SystemExit("plan has no scenes")
    return plan


def find_scene(plan: dict, scene_id: str) -> dict:
    for scene in plan["scenes"]:
        if scene["id"] == scene_id:
            return scene
    known = ", ".join(scene["id"] for scene in plan["scenes"])
    raise SystemExit(f"unknown scene {scene_id!r}; known: {known}")


def full_prompt(plan: dict, scene: dict) -> str:
    override = (scene.get("prompt_override") or "").strip()
    if override:
        return override
    prompt = scene["prompt"].strip()
    if scene.get("generate_audio") is True:
        # Audio scenes are self-contained: their prompt already describes sound.
        return prompt
    common = (plan.get("common_block") or "").strip()
    return f"{common} {prompt}".strip()


def save_scene_prompt(plan_path: Path, scene_id: str, prompt: str) -> dict:
    """Save a full prompt override for one scene; empty prompt removes it."""
    plan = load_plan(plan_path)
    scene = find_scene(plan, scene_id)
    prompt = prompt.strip()
    if prompt:
        scene["prompt_override"] = prompt
    else:
        scene.pop("prompt_override", None)
    temporary = plan_path.with_suffix(plan_path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(plan_path)
    return plan


def build_request(plan: dict, scene: dict, resolution: str,
                  aspect_ratio: str, audio: bool) -> dict:
    scene_audio = scene.get("generate_audio", audio)
    request = {
        "model": scene.get("model", plan["model"]),
        "prompt": full_prompt(plan, scene),
        "duration": int(scene["duration"]),
        "resolution": resolution,
        "aspect_ratio": aspect_ratio,
        "generate_audio": bool(scene_audio),
    }
    if scene.get("visuals"):
        if scene.get("frame_images") or scene.get("input_references"):
            raise ValueError("Mixed local and external image sources")
        request.update(visuals.inputs(scene["visuals"]))
    for optional in ("frame_images", "input_references", "provider"):
        if scene.get(optional):
            request[optional] = scene[optional]
    return request


def image_inputs(request: dict) -> int:
    return len(request.get("frame_images") or []) + len(request.get("input_references") or [])


def live_pricing() -> tuple[dict, str]:
    _, data = http_json("GET", MODELS_URL)
    for entry in data.get("data", []):
        if entry.get("id") == MODEL_ID:
            return dict(entry.get("pricing_skus") or {}), "live /api/v1/videos/models"
    raise RuntimeError(f"model {MODEL_ID} not found in {MODELS_URL}")


def pricing_for(use_live: bool) -> tuple[dict, str]:
    if use_live:
        try:
            return live_pricing()
        except Exception as exc:
            print(f"WARN: live pricing unavailable ({exc}); using checked local table")
    return dict(DEFAULT_PRICING), "local table checked 2026-12-17"


def estimate(request: dict, pricing: dict) -> tuple[float, float, float]:
    resolution = request["resolution"]
    key = f"cents_per_video_output_second_{resolution}"
    if key not in pricing:
        raise SystemExit(f"no price for resolution {resolution} in {key}")
    video = float(pricing[key]) / 100 * int(request["duration"])
    images = image_inputs(request) * float(pricing.get("cents_per_image_input", "0")) / 100
    return video + images, video, images


def state_dir_for(plan: dict, plan_path: Path) -> Path:
    value = plan.get("state_dir", "generation-log")
    path = Path(value)
    return (plan_path.parent / path).resolve() if not path.is_absolute() else path


def safe_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-._" else "_" for ch in value)


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def target_for(plan: dict, plan_path: Path, scene: dict, resolution: str) -> Path:
    template = scene.get("target", "generated/{id}-{resolution}.mp4")
    target = template.format(id=scene["id"], resolution=resolution)
    path = Path(target)
    path = (plan_path.parent / path).resolve() if not path.is_absolute() else path
    if (plan.get("preserve_takes") or scene["id"].startswith("scene-")) and path.exists():
        from uuid import uuid4
        path = path.with_name(f"{path.stem}-take-{uuid4().hex[:12]}{path.suffix}")
    return path


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def poll_and_download(job_id: str, key: str, state_path: Path, state: dict,
                      interval: float, timeout: float) -> int:
    deadline = time.time() + timeout
    delay = max(2.0, interval)
    while True:
        try:
            _, response = http_json("GET", f"{API_BASE}/videos/{urllib.parse.quote(job_id)}", key)
        except ApiError as exc:
            print(f"poll failed: HTTP {exc.status} {exc}")
            return 1
        status = response.get("status")
        state["status"] = status
        state["last_polled_at"] = now()
        for key_name in ("usage", "error", "unsigned_urls"):
            if response.get(key_name) is not None:
                state[key_name] = response[key_name]
        save_state(state_path, state)
        print(f"[{now()}] {job_id}: {status}")
        if status in ("completed", "failed", "cancelled", "expired"):
            break
        if time.time() > deadline:
            print("TIMEOUT: the job is still running. Do not submit it again.")
            print(f"Resume with: python studio/openrouter_video.py resume --state {state_path}")
            return 2
        time.sleep(delay)
        delay = min(delay * 1.5, 30.0)

    if status != "completed":
        print(f"job ended with {status}; no new POST was made")
        return 1

    target = Path(state["target"])
    try:
        download(f"{API_BASE}/videos/{urllib.parse.quote(job_id)}/content", key, target)
    except Exception as exc:
        print(f"download failed: {exc}")
        return 1
    state["downloaded"] = str(target)
    state["completed_at"] = now()
    cost = (response.get("usage") or {}).get("cost")
    if cost is None:
        print("WARN: usage.cost is missing from the job response")
    save_state(state_path, state)

    ledger = state_path.parent / "ledger.jsonl"
    record = {
        "time": now(),
        "job_id": job_id,
        "scene": state.get("scene"),
        "model": state.get("model"),
        "resolution": state.get("resolution"),
        "duration": state.get("duration"),
        "usage_cost_usd": cost,
        "target": str(target),
    }
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"downloaded -> {target}")
    print(f"usage.cost: {cost if cost is not None else 'unknown'}")
    return 0


def cmd_quote(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).resolve()
    plan = load_plan(plan_path)
    models, source, _ = video_catalog.catalog(sys.modules[__name__], args.live)
    print(f"pricing source: {source}")
    print(f"model: {plan['model']}")
    print("")
    default_res = plan.get("defaults", {}).get("resolution", "720p")
    for resolution in RESOLUTIONS:
        total = 0.0
        parts = []
        for scene in plan["scenes"]:
            request = build_request(
                plan, scene, resolution,
                plan.get("defaults", {}).get("aspect_ratio", "9:16"),
                plan.get("defaults", {}).get("generate_audio", False),
            )
            try:
                _, cost = video_catalog.quote(models.get(request["model"]), request)
            except ValueError as exc:
                parts.append(f"{scene['id']} unavailable: {exc}")
                total = float("nan")
                continue
            total += cost
            parts.append(f"{scene['id']}={cost:.4f}")
        marker = " (default)" if resolution == default_res else ""
        print(f"{resolution}{marker}: {'  '.join(parts)}  TOTAL=${total:.4f}")
    print("")
    print("Prices exclude any provider surcharge for audio/reference inputs beyond the")
    print("listed image-input SKU. Confirm the limit before a paid call.")
    return 0


def cmd_submit(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).resolve()
    plan = load_plan(plan_path)
    scene = find_scene(plan, args.scene)
    defaults = plan.get("defaults", {})
    resolution = args.resolution or defaults.get("resolution", "720p")
    aspect_ratio = args.aspect_ratio or defaults.get("aspect_ratio", "9:16")
    audio = bool(defaults.get("generate_audio", False))
    if resolution not in RESOLUTIONS:
        raise SystemExit(f"invalid resolution: {resolution}")
    if aspect_ratio not in ASPECT_RATIOS:
        raise SystemExit(f"invalid aspect_ratio: {aspect_ratio}")

    request = build_request(plan, scene, resolution, aspect_ratio, audio)
    audio = bool(request["generate_audio"])
    if args.max_usd is not None and (not math.isfinite(args.max_usd) or args.max_usd <= 0):
        return 2
    try:
        models, source, _ = video_catalog.catalog(sys.modules[__name__],
                                                  not args.no_live_pricing, strict=True)
        _, estimate_usd = video_catalog.quote(models.get(request["model"]), request)
    except ValueError as exc:
        print(f"REFUSED: {exc}")
        return 2
    print(f"model: {request['model']}")
    print(f"scene: {scene['id']}  duration: {request['duration']}s  "
          f"resolution: {resolution}  aspect: {aspect_ratio}  audio: {audio}")
    print(f"pricing source: {source}")
    print(f"estimate: ${estimate_usd:.4f}")
    print(f"prompt: {request['prompt']}")
    if args.max_usd is None:
        print("")
        print("DRY RUN: --max-usd is required, and --confirm is required to send.")
        print("Nothing was sent.")
        return 0
    if estimate_usd > args.max_usd + 1e-9:
        print(f"REFUSED: estimate ${estimate_usd:.4f} exceeds --max-usd ${args.max_usd:.4f}")
        return 2
    if not args.confirm:
        print("")
        print("DRY RUN: nothing was sent. Re-run with --confirm to accept this charge.")
        return 0

    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        print("REFUSED: OPENROUTER_API_KEY is not set in the environment")
        return 2

    payload = dict(request)
    if scene.get("visuals"):
        payload.update(visuals.inputs(scene["visuals"], plan_path.parent))
    print(f"submitting to {API_BASE}/videos ...")
    delay = 5.0
    for attempt in range(1, 6):
        try:
            status, response = http_json("POST", f"{API_BASE}/videos", key, payload)
            break
        except ApiError as exc:
            if exc.status == 429:
                retry_after = exc.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else delay
                except ValueError:
                    wait = delay
                print(f"429 rate limited; waiting {wait:.0f}s (attempt {attempt}/5)")
                time.sleep(wait)
                delay = min(delay * 2, 60)
                continue
            print(f"submit failed: HTTP {exc.status}")
            return 1
        except Exception as exc:
            print(f"submit failed: {exc}")
            return 1
    else:
        print("REFUSED: still rate limited after 5 attempts; nothing else was sent")
        return 1

    job_id = response.get("id")
    if not job_id:
        print(f"submit returned no job id: {response}")
        return 1
    state = {
        "job_id": job_id,
        "generation_id": response.get("generation_id"),
        "status": response.get("status", "pending"),
        "scene": scene["id"],
        "model": request["model"],
        "resolution": resolution,
        "duration": request["duration"],
        "aspect_ratio": aspect_ratio,
        "audio": audio,
        "pricing_source": source,
        "estimate_usd": round(estimate_usd, 4),
        "max_usd": args.max_usd,
        "submitted_at": now(),
        "request": request,
        "target": str(target_for(plan, plan_path, scene, resolution)),
    }
    state_path = state_dir_for(plan, plan_path) / f"{safe_name(job_id)}.json"
    save_state(state_path, state)
    print(f"submitted: {job_id} (generation_id={state['generation_id']})")
    print(f"state saved: {state_path}")
    if args.no_wait:
        print(f"Resume with: python studio/openrouter_video.py resume --state {state_path}")
        return 0
    return poll_and_download(job_id, key, state_path, state,
                             args.poll_interval, args.timeout)


def cmd_resume(args: argparse.Namespace) -> int:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        print("REFUSED: OPENROUTER_API_KEY is not set in the environment")
        return 2
    state_path = Path(args.state).resolve() if args.state else None
    if state_path:
        if not state_path.exists():
            print(f"missing state file: {state_path}")
            return 2
        state = json.loads(state_path.read_text(encoding="utf-8"))
        job_id = state["job_id"]
    else:
        if not args.job_id:
            print("REFUSED: pass --state or --job-id")
            return 2
        job_id = args.job_id
        state = {
            "job_id": job_id,
            "scene": args.scene or "unknown",
            "model": MODEL_ID,
            "resolution": args.resolution or "720p",
            "duration": args.duration,
            "target": str(Path(args.out).resolve()) if args.out else None,
        }
        if not state["target"]:
            print("REFUSED: --out is required when --state is not used")
            return 2
        state_path = Path(args.out).resolve().parent / f"{safe_name(job_id)}.json"
        save_state(state_path, state)
    return poll_and_download(job_id, key, state_path, state,
                             args.poll_interval, args.timeout)


def cmd_status(args: argparse.Namespace) -> int:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        print("REFUSED: OPENROUTER_API_KEY is not set in the environment")
        return 2
    try:
        _, response = http_json("GET", f"{API_BASE}/videos/{urllib.parse.quote(args.job_id)}", key)
    except ApiError as exc:
        print(f"status failed: HTTP {exc.status} {exc}")
        return 1
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    quote = sub.add_parser("quote", help="calculate cost without sending anything")
    quote.add_argument("plan")
    quote.add_argument("--live", action="store_true", help="fetch current pricing")
    quote.set_defaults(func=cmd_quote)

    submit = sub.add_parser("submit", help="submit one scene (requires --confirm)")
    submit.add_argument("plan")
    submit.add_argument("--scene", required=True)
    submit.add_argument("--max-usd", type=float, help="hard cap for this request")
    submit.add_argument("--confirm", dest="confirm", action="store_true",
                        help="accept the estimated charge")
    submit.add_argument("--resolution", choices=RESOLUTIONS)
    submit.add_argument("--aspect-ratio", choices=ASPECT_RATIOS)
    submit.add_argument("--no-live-pricing", action="store_true")
    submit.add_argument("--no-wait", action="store_true")
    submit.add_argument("--poll-interval", type=float, default=5.0)
    submit.add_argument("--timeout", type=float, default=900.0)
    submit.set_defaults(func=cmd_submit)

    resume = sub.add_parser("resume", help="poll and download an existing job")
    resume.add_argument("--state", help="state JSON written by submit")
    resume.add_argument("--job-id")
    resume.add_argument("--out", help="target file when --state is not used")
    resume.add_argument("--scene")
    resume.add_argument("--resolution", choices=RESOLUTIONS)
    resume.add_argument("--duration", type=int)
    resume.add_argument("--poll-interval", type=float, default=5.0)
    resume.add_argument("--timeout", type=float, default=900.0)
    resume.set_defaults(func=cmd_resume)

    status = sub.add_parser("status", help="fetch a job status (free)")
    status.add_argument("--job-id", required=True)
    status.set_defaults(func=cmd_status)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

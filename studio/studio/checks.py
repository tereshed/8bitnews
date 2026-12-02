"""Registry of `studio validate` checks, keyed by a fixed `id`; each shows
up the same way in `package.json`'s `validate.checks`
(video_package.schema.json). A new check is one more `@register` function
here (studio/README.md, «studio validate»)."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Callable

import jsonschema
import numpy as np
from PIL import Image

from . import constants, repo
from .audio import decode, fit, measure, silences, voice_over_rest_db
from .channel_assets import load_channel_assets
from .config import audio_settings, check_settings, max_file_size_bytes, max_keyframe_cell_diff
from .constants import FPS
from .engine import (
    _compose_anchor_sprite,
    active_plates,
    ai_label_font,
    ai_label_text,
    draw_ai_label,
    scene_transition_duration,
)
from .errors import TemplateValidationError
from .frame import SCALE, FrameFormat, burns_subtitles, channel_frame
from .palette import hex_to_rgb
from .scene_images import attempt_findings
from .srt import parse_srt
from .template_pkg import load_template
from .timeline import load_timeline
from .validate import validate_template
from .video import probe, probe_duration_s, video_stream_md5

# How far package.duration_s may drift from the measured video.mp4 length.
DURATION_TOLERANCE_S = 0.1

CHECKS: dict[str, Callable[[Path, dict, dict], dict]] = {}


def register(check_id: str):
    def deco(fn: Callable[[Path, dict, dict], dict]):
        CHECKS[check_id] = fn
        return fn

    return deco


def _parse_rate(rate: str) -> float:
    num, _, den = rate.partition("/")
    return float(num) / float(den) if den else float(num)


@register("format")
def _check_format(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    video_path = package_dir / package["files"]["video"]["path"]
    probe_data = probe(video_path)
    v_stream = next((s for s in probe_data["streams"] if s["codec_type"] == "video"), None)
    a_stream = next((s for s in probe_data["streams"] if s["codec_type"] == "audio"), None)
    value = {
        "width": v_stream.get("width") if v_stream else None,
        "height": v_stream.get("height") if v_stream else None,
        "fps": _parse_rate(v_stream["r_frame_rate"]) if v_stream else None,
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
    }
    frame = channel_frame(channel_profile)  # format.aspect: 1080x1920 for 9:16, 1920x1080 for 16:9
    expected = {"width": frame.output_w, "height": frame.output_h, "fps": 30, "video_codec": "h264", "audio_codec": "aac"}
    ok = all(value[k] == expected[k] for k in expected)
    note = f"{frame.output_w}x{frame.output_h} 30fps H.264+AAC" if ok else f"got {value}, expected {expected}"
    return {"id": "format", "ok": ok, "value": value, "expected": expected, "note": note}


@register("duration")
def _check_duration(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """Measures video.mp4 itself: package.duration_s alone can't catch a
    truncated or swapped file, so it only has to agree with the measurement."""
    measured = probe_duration_s(package_dir / package["files"]["video"]["path"])
    declared = package["duration_s"]
    bounds = channel_profile["format"]["duration_s"]
    lo, hi = bounds["min"], bounds["max"]
    problems = []
    if not lo <= measured <= hi:
        problems.append(f"outside channel range [{lo},{hi}]s")
    if abs(measured - declared) > DURATION_TOLERANCE_S:
        problems.append(f"differs from package.duration_s by more than {DURATION_TOLERANCE_S}s")
    summary = f"video.mp4 {measured:.2f}s, package.duration_s {declared:.2f}s"
    note = f"{summary}: " + "; ".join(problems) if problems else f"{summary}, within [{lo},{hi}]s"
    return {"id": "duration", "ok": not problems, "value": measured, "expected": {"min": lo, "max": hi}, "note": note}


@register("file_size")
def _check_file_size(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    video_path = package_dir / package["files"]["video"]["path"]
    size = video_path.stat().st_size
    limit = max_file_size_bytes()
    ok = size <= limit
    note = f"{size} bytes <= {limit} byte limit" if ok else f"{size} bytes exceeds {limit} byte limit"
    return {"id": "file_size", "ok": ok, "value": size, "expected": limit, "note": note}


def _subtitle_problems(package_dir: Path, package: dict) -> list[str]:
    """Problems with subtitles.srt against timeline.json and script.json,
    grouped by kind (scene words, cue order, cue text and timing); the first
    one is what the check reports. Stops at the first cue whose text doesn't
    match, since every later cue would be off as well."""
    cues = parse_srt(package_dir / package["files"]["subtitles"]["path"])
    timeline = load_timeline(package_dir / package["files"]["timeline"]["path"])
    script = json.loads((package_dir / package["files"]["script"]["path"]).read_text())
    tol = 1.0 / FPS
    problems: list[str] = []

    # Timeline words are the script's original words: a pronunciation
    # respelling must never reach the subtitles.
    script_ids = [scene["id"] for scene in script["scenes"]]
    timeline_ids = [scene.scene_id for scene in timeline.scenes]
    if timeline_ids != script_ids:
        problems.append(f"timeline.json scenes {timeline_ids} != script scenes {script_ids}")
    narration = {scene["id"]: scene["narration"].split() for scene in script["scenes"]}
    for scene in timeline.scenes:
        got = [w.text for w in scene.words]
        want = narration.get(scene.scene_id, [])
        if got != want:
            i = next((k for k, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
            problems.append(
                f"timeline.json {scene.scene_id} word {i + 1}: {got[i] if i < len(got) else '<none>'!r}, "
                f"script narration has {want[i] if i < len(want) else '<none>'!r}"
            )

    for a, b in zip(cues, cues[1:]):
        if b.start_s < a.end_s - tol:
            problems.append(
                f"SRT cue {a.index} ({a.start_s:.3f}-{a.end_s:.3f}s) overlaps cue {b.index} starting {b.start_s:.3f}s"
            )
    for cue in cues:
        if not cue.start_s < cue.end_s:
            problems.append(f"SRT cue {cue.index} ends at {cue.end_s:.3f}s, not after its start {cue.start_s:.3f}s")

    # Hand words to cues in order: a cue's text without whitespace must equal
    # its words glued together (wrap_words may split a long word across
    # lines, so cue tokens and words don't map one to one).
    words = [w for scene in timeline.scenes for w in scene.words]
    wi = 0
    for cue in cues:
        target = "".join(cue.text.split())
        first = wi
        glued = ""
        while wi < len(words) and len(glued) < len(target):
            glued += words[wi].text
            wi += 1
        mine = words[first:wi]
        if not mine or glued != target:
            problems.append(
                f"SRT cue {cue.index} text {' '.join(cue.text.split())!r} != timeline words "
                f"{' '.join(w.text for w in mine)!r}"
            )
            return problems
        for w in mine:
            if not (w.start_s >= cue.start_s - tol and w.end_s <= cue.end_s + tol):
                problems.append(
                    f"word {w.text!r} {w.start_s:.3f}-{w.end_s:.3f}s is outside its SRT cue {cue.index} "
                    f"({cue.start_s:.3f}-{cue.end_s:.3f}s)"
                )
    if wi < len(words):
        problems.append(
            f"{len(words) - wi} timeline word(s) after the last SRT cue, starting with {words[wi].text!r}"
        )
    return problems


@register("subtitles_cover_words")
def _check_subtitles_cover_words(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    problems = _subtitle_problems(package_dir, package)
    ok = not problems
    note = (
        "every word is in the text and time of its SRT cue (1 frame tolerance)"
        if ok
        else f"{problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else "")
    )
    return {"id": "subtitles_cover_words", "ok": ok, "value": len(problems), "expected": 0, "note": note}


def _result(check_id: str, problems: list[str], ok_note: str, value=None, expected=None) -> dict:
    note = ok_note if not problems else problems[0] + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else "")
    return {"id": check_id, "ok": not problems, "value": len(problems) if value is None else value,
            "expected": 0 if expected is None else expected, "note": note}


def _media_entries(package: dict) -> list[tuple[str, dict]]:
    """Every file record of the package: `files.*` and each scene's keyframes."""
    entries = [(f"files.{name}", entry) for name, entry in package["files"].items()]
    for scene in package.get("scenes", []):
        for i, entry in enumerate(scene.get("keyframes", [])):
            entries.append((f"scenes[{scene['id']}].keyframes[{i}]", entry))
    return entries


@register("package_schema")
def _check_package_schema(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """package.json against video_package.schema.json (with this run's
    validate block standing in, since build runs the checks before writing
    it), and every recorded sha256/bytes against the file on disk."""
    problems = []
    candidate = package if "validate" in package else dict(
        package, validate={"passed": True, "checks": [{"id": "package_schema", "ok": True}]}
    )
    validator = jsonschema.Draft202012Validator(repo.load_contract_schema("video_package.schema.json"))
    for e in sorted(validator.iter_errors(candidate), key=lambda e: [str(p) for p in e.path]):
        problems.append(f"schema: {'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}")
    root = package_dir.resolve()
    for where, entry in _media_entries(package):
        if "path" not in entry:
            problems.append(f"{where}: no local path (key-only record), so the file can't be checked")
            continue
        path = (package_dir / entry["path"]).resolve()
        if not path.is_relative_to(root):
            problems.append(f"{where}: {entry['path']!r} points outside the package directory")
            continue
        if not path.is_file():
            problems.append(f"{where}: {entry['path']!r} does not exist")
            continue
        data = path.read_bytes()
        if len(data) != entry.get("bytes"):
            problems.append(f"{where}: {entry['path']} is {len(data)} bytes, package says {entry.get('bytes')}")
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            problems.append(f"{where}: {entry['path']} sha256 differs from the package record")
    problems.extend(_keyframe_record_problems(package_dir, package))
    return _result("package_schema", problems, "package.json matches the schema and every file hash")


def _keyframe_record_problems(package_dir: Path, package: dict) -> list[str]:
    """package.scenes[].keyframes (what Legal and QA open) and timeline.json's
    keyframe records (frame number and time the pixel checks use) describe
    the same frames."""
    timeline = load_timeline(package_dir / package["files"]["timeline"]["path"])
    records = {kf["path"]: kf for kf in json.loads((package_dir / package["files"]["timeline"]["path"]).read_text())["keyframes"]}
    listed = set()
    problems = []
    for scene in package["scenes"]:
        for entry in scene["keyframes"]:
            listed.add(entry["path"])
            rec = records.get(entry["path"])
            if rec is None:
                problems.append(f"{entry['path']}: listed for {scene['id']} but has no timeline.json keyframe record")
                continue
            if rec["scene_id"] != scene["id"]:
                problems.append(f"{entry['path']}: timeline.json says scene {rec['scene_id']}, package says {scene['id']}")
            if abs(rec["t_s"] - rec["frame"] / FPS) > 1e-6:
                problems.append(f"{entry['path']}: t_s {rec['t_s']} is not frame {rec['frame']} / {FPS}")
            on_screen = timeline.scene_at(rec["t_s"])
            if on_screen is None or on_screen.scene_id != scene["id"]:
                problems.append(f"{entry['path']}: at {rec['t_s']:.2f}s the timeline shows {getattr(on_screen, 'scene_id', None)}, not {scene['id']}")
    for path in sorted(set(records) - listed):
        problems.append(f"{path}: timeline.json keyframe not listed in package scenes")
    return problems


def _template_dir(package_dir: Path, package: dict) -> Path:
    return package_dir / package.get("render", {}).get("template_dir", "template")


@register("template_valid")
def _check_template_valid(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    template_dir = _template_dir(package_dir, package)
    try:
        validate_template(template_dir, package["channel_id"], burned_subtitles=burns_subtitles(channel_profile))
    except TemplateValidationError as e:
        lines = str(e).splitlines()
        return _result("template_valid", [" ".join(lines[:2])] + lines[2:], "")
    data = json.loads((template_dir / "template.json").read_text())
    template_id = data["id"]
    if template_id != package["template"]:
        return _result("template_valid", [f"{template_dir.name}/ is template {template_id!r}, package says {package['template']!r}"], "")
    aspect, channel_aspect = load_template(template_dir).frame.aspect, channel_frame(channel_profile).aspect
    if aspect != channel_aspect:
        return _result("template_valid", [f"{template_dir.name}/ is drawn for a {aspect} frame, the channel's "
                                          f"format.aspect is {channel_aspect}"], "")
    return _result("template_valid", [], f"{template_dir.name}/ passes studio template validate")


def _keyframes(package_dir: Path, package: dict) -> list[dict]:
    """The keyframes the package lists (scenes[].keyframes: what Legal and QA
    open), each as its timeline.json record {path, scene_id, kind, frame,
    t_s}. A listed keyframe without a record is an error (package_schema
    reports the details)."""
    records = {kf["path"]: kf for kf in json.loads((package_dir / package["files"]["timeline"]["path"]).read_text())["keyframes"]}
    out = []
    for scene in package["scenes"]:
        for entry in scene["keyframes"]:
            if entry["path"] not in records:
                raise ValueError(f"{entry['path']} has no timeline.json keyframe record")
            out.append(records[entry["path"]])
    return out


def _logical(img: Image.Image) -> np.ndarray:
    """An output frame back at its logical size (one pixel per 4x4 cell)."""
    return np.asarray(img.convert("RGB"))[::SCALE, ::SCALE]


@register("keyframes_grid")
def _check_keyframes_grid(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """Pixel art on the channel's frame grid (270x480 for 9:16, 480x270 for
    16:9), the cover too. Not one palette any more: scene pictures keep the
    generator's colors (owner, 29.10)."""
    frame = channel_frame(channel_profile)
    paths = [kf["path"] for kf in _keyframes(package_dir, package)] + [package["files"]["cover"]["path"]]
    problems = []
    for rel in paths:
        img = Image.open(package_dir / rel)
        if img.size != frame.output_size:
            problems.append(f"{rel}: {img.size[0]}x{img.size[1]}, expected {frame.output_w}x{frame.output_h}")
            continue
        a = np.asarray(img.convert("RGB"))
        cells = a.reshape(frame.logical_h, SCALE, frame.logical_w, SCALE, 3)
        if not (cells == cells[:, :1, :, :1, :]).all():
            bad = int((~(cells == cells[:, :1, :, :1, :]).all(axis=(1, 3, 4))).sum())
            problems.append(f"{rel}: {bad} of {frame.logical_w * frame.logical_h} {SCALE}x{SCALE} cells are not one color")
    return _result("keyframes_grid", problems, f"{len(paths)} images: {frame.output_w}x{frame.output_h}, 4x4 grid")


class _Context:
    """What the pixel checks re-derive a frame's expected content from: the
    package's own script, timeline and template copy."""

    def __init__(self, package_dir: Path, package: dict, channel_profile: dict):
        self.frame = channel_frame(channel_profile)
        self.script = json.loads((package_dir / package["files"]["script"]["path"]).read_text())
        self.timeline = load_timeline(package_dir / package["files"]["timeline"]["path"])
        self.template = load_template(_template_dir(package_dir, package))
        self.assets = load_channel_assets(package["channel_id"], package["anchor"]["id"])
        self.scenes = {s["id"]: s for s in self.script["scenes"]}

    def timing(self, scene_id: str):
        return next(s for s in self.timeline.scenes if s.scene_id == scene_id)

    def in_transition(self, scene_id: str, t: float) -> bool:
        """A scene shorter than its transition gets keyframes mid-blend, where
        plates and face legitimately mix two scenes: the pixel checks skip them."""
        index = next(i for i, s in enumerate(self.timeline.scenes) if s.scene_id == scene_id)
        return t - self.timeline.scenes[index].start_s < scene_transition_duration(self.template, index)

    def real_person_in_frame(self, scene_id: str) -> bool:
        """format.md's rule, stated independently of the engine: a real person
        in the scene, or -- for an anchor shot -- in the next `scene` shot,
        which the screen behind the anchor may show (it shows the anchor
        scene's own picture when the studio drew one)."""
        order = self.script["scenes"]
        i = next(k for k, s in enumerate(order) if s["id"] == scene_id)
        if order[i].get("real_people"):
            return True
        if order[i]["shot"] == "anchor":
            screen = next((s for s in order[i + 1:] if s["shot"] == "scene"), None)
            return bool(screen and screen.get("real_people"))
        return False


def _label_problem(frame: np.ndarray, ctx: "_Context", text: str) -> str | None:
    """The AI line must be exactly `text` drawn where the template puts it:
    every pixel of its strip and glyphs, nothing drawn over them (keyframes
    are lossless). Only the line's own pixels are compared."""
    canvas = Image.new("RGBA", ctx.frame.size, (0, 0, 0, 0))
    draw_ai_label(canvas, ctx.template, text, ai_label_font(ctx.template, ctx.assets))
    want = np.asarray(canvas)
    drawn = want[:, :, 3] == 255
    differ = int((frame[drawn] != want[drawn][:, :3]).any(axis=1).sum())
    if differ:
        return f"{differ} of {int(drawn.sum())} pixels differ from the {text!r} line"
    return None


def _image(package_dir: Path, rel: str, frame: FrameFormat) -> np.ndarray:
    img = Image.open(package_dir / rel)
    if img.size != frame.output_size:
        raise ValueError(f"{rel} is {img.size[0]}x{img.size[1]}, not {frame.output_w}x{frame.output_h}")
    return _logical(img)


@register("ai_label")
def _check_ai_label(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """format.md, stated independently of the engine, in the channel's words
    (`labels.json`): every frame has the voice label, joined by the illustration
    label while a real person is in frame; the cover, whatever its picture, has
    the cover's line (`AiLabels.cover`: its picture and its title are generated)."""
    ctx = _Context(package_dir, package, channel_profile)
    labels = ctx.assets.labels
    problems = []
    frames = [(kf["path"], kf["scene_id"], kf["t_s"]) for kf in _keyframes(package_dir, package)]
    checked = 0
    for rel, scene_id, t in frames:
        st = ctx.timing(scene_id)
        mid_transition = ctx.in_transition(scene_id, t)
        person = ctx.real_person_in_frame(scene_id)
        if mid_transition:
            # the AI line holds still over a transition, and both scenes are in frame
            prev = ctx.timeline.scenes[ctx.timeline.scenes.index(st) - 1]
            person = person or ctx.real_person_in_frame(prev.scene_id)
        want = labels.line(person)
        shown = ai_label_text(active_plates(ctx.script, st, ctx.template, t), labels)
        if shown != want and not mid_transition:  # active_plates is one scene's; render_frame adds the other's
            problems.append(f"{rel} ({scene_id}, {t:.2f}s): the engine draws the AI line {shown!r}, not {want!r}")
        checked += 1
        why = _label_problem(_image(package_dir, rel, ctx.frame), ctx, want)
        if why:
            problems.append(f"{rel} ({scene_id}, {t:.2f}s): AI line missing: {why}")
    rel = package["files"]["cover"]["path"]
    checked += 1
    why = _label_problem(_image(package_dir, rel, ctx.frame), ctx, labels.cover)
    if why:
        problems.append(f"{rel} (the cover): no {labels.cover!r} line: {why}")
    return _result("ai_label", problems, f"AI line in place on {checked} images")


@register("face_clear")
def _check_face_clear(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """On anchor keyframes the anchor's face is exactly the sprite for that
    moment: nothing drawn over it. The cover has no anchor (build._render_cover)."""
    ctx = _Context(package_dir, package, channel_profile)
    anchor = ctx.assets.anchor
    cfg = ctx.template.data["studio"]["anchor"]
    face = anchor.face_rect_in_frame(cfg)
    pose = "serious" if ctx.script.get("serious_mode") else "normal"
    frames = [(kf["path"], kf["scene_id"], kf["t_s"]) for kf in _keyframes(package_dir, package)]
    problems, checked = [], 0
    for rel, scene_id, t in frames:
        if ctx.scenes[scene_id]["shot"] != "anchor" or ctx.in_transition(scene_id, t):
            continue
        checked += 1
        st = ctx.timing(scene_id)
        eyes = "closed" if anchor.is_blinking(t) else "open"
        mouth = anchor.mouth_level_for_volume(st.volume_at(t))
        sprite = _compose_anchor_sprite(ctx.assets, pose, eyes, mouth)
        sprite = np.asarray(sprite.resize((sprite.width * cfg["scale"], sprite.height * cfg["scale"]), Image.NEAREST))
        sx, sy = face["x"] - cfg["x"], face["y"] - cfg["y"]
        want = sprite[sy:sy + face["h"], sx:sx + face["w"]]
        got = _image(package_dir, rel, ctx.frame)[face["y"]:face["y"] + face["h"], face["x"]:face["x"] + face["w"]]
        opaque = want[:, :, 3] == 255
        differ = int((got[opaque] != want[opaque][:, :3]).any(axis=1).sum())
        if differ:
            problems.append(f"{rel} ({scene_id}, {t:.2f}s): {differ} of {int(opaque.sum())} face pixels differ from the anchor sprite")
    return _result("face_clear", problems, f"anchor face clear on {checked} image(s)")


@register("video_matches_keyframes")
def _check_video_matches_keyframes(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """Each keyframe PNG against the video frame with the same number, cell by
    4x4 cell: the keyframes Legal and QA look at are the frames that ship.
    A per-cell limit catches a missing plate that a whole-frame mean hides."""
    keyframes = _keyframes(package_dir, package)
    numbers = sorted({kf["frame"] for kf in keyframes})
    select = "+".join(f"eq(n\\,{n})" for n in numbers)
    cmd = ["ffmpeg", "-v", "error", "-i", str(package_dir / package["files"]["video"]["path"]),
           "-vf", f"select={select}", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    frame = channel_frame(channel_profile)
    size = frame.output_w * frame.output_h * 3
    if len(raw) != size * len(numbers):
        return _result("video_matches_keyframes",
                       [f"video.mp4 gave {len(raw) // size} of the {len(numbers)} keyframe frame numbers"], "")
    video = {n: np.frombuffer(raw[i * size:(i + 1) * size], np.uint8).reshape(frame.output_h, frame.output_w, 3)
             for i, n in enumerate(numbers)}
    limit = max_keyframe_cell_diff()
    problems, worst = [], 0.0
    for kf in keyframes:
        png = np.asarray(Image.open(package_dir / kf["path"]).convert("RGB")).astype(np.int16)
        if png.shape != (frame.output_h, frame.output_w, 3):
            problems.append(f"{kf['path']}: {png.shape[1]}x{png.shape[0]}, not {frame.output_w}x{frame.output_h}")
            continue
        cells = np.abs(png - video[kf["frame"]]).reshape(frame.logical_h, SCALE, frame.logical_w, SCALE, 3).mean(axis=(1, 3, 4))
        worst = max(worst, float(cells.max()))
        over = int((cells > limit).sum())
        if over:
            problems.append(f"{kf['path']}: {over} 4x4 cell(s) differ from video frame {kf['frame']} by up to "
                            f"{cells.max():.0f} (limit {limit})")
    return _result("video_matches_keyframes", problems,
                   f"{len(keyframes)} keyframes match their video frames (worst cell diff {worst:.1f}, limit {limit})",
                   value=round(worst, 1), expected=limit)


@register("no_black_frames")
def _check_no_black_frames(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """No black frame anywhere in the video (a frame outside every scene
    renders black: the pauses between scenes once did)."""
    # pic_th=1.0: only an entirely black picture counts -- a dark night-report
    # scene still carries the AI line's light lettering.
    cmd = ["ffmpeg", "-nostats", "-i", str(package_dir / package["files"]["video"]["path"]),
           "-vf", f"blackdetect=d={1 / FPS:.3f}:pix_th=0.10:pic_th=1.0", "-an", "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return _result("no_black_frames", [f"ffmpeg could not read video.mp4: {proc.stderr.strip()[-200:]}"], "")
    err = proc.stderr
    spans = re.findall(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)", err)
    problems = [f"black from {float(a):.2f}s to {float(b):.2f}s" for a, b in spans]
    return _result("no_black_frames", problems, "no black frames")


@register("disclosures")
def _check_disclosures(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """countries/us/policy.md «Раскрытие»: AI voice and visuals disclosed, and
    the AI-content flag set for every enabled platform of the channel."""
    d = package.get("disclosures", {})
    problems = [f"disclosures.{k} is not true" for k in ("ai_voice", "ai_visuals") if d.get(k) is not True]
    enabled = [p for p, cfg in channel_profile.get("platforms", {}).items() if cfg.get("enabled")]
    for platform in enabled:
        if d.get("platforms", {}).get(platform, {}).get("ai_label") is not True:
            problems.append(f"disclosures.platforms.{platform}.ai_label is not true")
    return _result("disclosures", problems, f"AI voice and visuals disclosed; ai_label on {', '.join(enabled)}")


def _picture_cards(package: dict, redrawn: bool) -> list[str]:
    """Each neutral card standing in for a picture (`images.scenes`), with what its attempts found: all of
    them in the note, Video and Script act on the list. `redrawn`: those `--redraw` named, or those it didn't."""
    cards = [s for s in (package.get("images") or {}).get("scenes", []) if s.get("fallback")]
    return [f"{s['id']} ({len(s.get('attempts', []))} attempt(s): {', '.join(attempt_findings(s.get('attempts', []))) or 'nothing on record'})"
            for s in cards if bool(s.get("redraw_requested")) == redrawn]


@register("picture_fallback")
def _check_picture_fallback(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """A neutral card in place of a picture never gets past QA, so it stops here (at about $0.78 less). The
    answer is a rebuild that draws the picture again; fix owner Video (newsroom/tools/stage_report.py)."""
    cards = _picture_cards(package, redrawn=False)
    note = f"neutral card instead of a picture, redraw these: {'; '.join(cards)}" if cards else "no neutral card"
    return {"id": "picture_fallback", "ok": not cards, "value": len(cards), "expected": 0, "note": note}


@register("picture_fallback_redrawn")
def _check_picture_fallback_redrawn(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """A neutral card again on a picture `--redraw` named: drawing it once more won't help, its `visual` has
    to change; fix owner Script (newsroom/tools/stage_report.py)."""
    cards = _picture_cards(package, redrawn=True)
    note = (f"redrawing did not help, the scene's visual has to change to avoid what was found: {'; '.join(cards)}"
            if cards else "no neutral card on a redrawn picture")
    return {"id": "picture_fallback_redrawn", "ok": not cards, "value": len(cards), "expected": 0, "note": note}


def _audio_files(package_dir: Path, package: dict) -> list[tuple[str, Path]]:
    files = package["files"]
    out = [("video.mp4", package_dir / files["video"]["path"])]
    if "video_no_music" in files:
        out.append(("video_no_music.mp4", package_dir / files["video_no_music"]["path"]))
    return out


@register("loudness")
def _check_loudness(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """Integrated loudness (EBU R128) of every soundtrack, on the encoded
    file: architecture §8, about -14 LUFS."""
    target, tol = constants.LOUDNESS_LUFS, constants.LOUDNESS_TOLERANCE_LU
    value, problems = {}, []
    for name, path in _audio_files(package_dir, package):
        lufs = measure(path).lufs
        value[name] = lufs
        if abs(lufs - target) > tol:
            problems.append(f"{name}: {lufs:.1f} LUFS, outside {target} ± {tol}")
    return _result("loudness", problems, ", ".join(f"{k} {v:.1f} LUFS" for k, v in value.items()),
                   value=value, expected={"lufs": target, "tolerance_lu": tol})


@register("true_peak")
def _check_true_peak(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    limit = constants.MAX_TRUE_PEAK_DBTP
    value, problems = {}, []
    for name, path in _audio_files(package_dir, package):
        peak = measure(path).true_peak_dbtp
        value[name] = peak
        if peak > limit:
            problems.append(f"{name}: true peak {peak:.1f} dBTP above {limit} dBTP")
    return _result("true_peak", problems, ", ".join(f"{k} {v:.1f} dBTP" for k, v in value.items()),
                   value=value, expected={"max_dbtp": limit})


@register("silence")
def _check_silence(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """No stretch of silence longer than the limit in any soundtrack."""
    threshold, max_s = constants.SILENCE_THRESHOLD_DB, constants.MAX_SILENCE_S
    longest, problems = 0.0, []
    for name, path in _audio_files(package_dir, package):
        for start, end in silences(path, threshold, max_s):
            end = min(end, probe_duration_s(path))
            longest = max(longest, end - start)
            problems.append(f"{name}: silent from {start:.2f}s to {end:.2f}s")
    return _result("silence", problems, f"no silence over {max_s}s below {threshold} dB",
                   value=round(longest, 2), expected={"max_s": max_s})


def _speech(timeline) -> list[tuple[float, float]]:
    return [(w.start_s, w.end_s) for s in timeline.scenes for w in s.words if w.end_s > w.start_s]


@register("music_under_voice")
def _check_music_under_voice(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """While the voice speaks, everything else in video.mp4 -- the music --
    stays at least the configured number of dB under it. Measured on what
    shipped: the voice stem (the voice as synthesized) is fitted to the
    soundtrack by least squares over the word spans and subtracted; what is
    left is the music (plus a little limiter and AAC error, ~25 dB down). A
    stem that isn't the voice in the video leaves the voice in the remainder
    and fails too."""
    if not package.get("music", {}).get("enabled"):
        return _result("music_under_voice", [], "no music")
    files = package["files"]
    if "voice_stem" not in files:
        return _result("music_under_voice", ["music is enabled but files.voice_stem is missing"], "")
    sr = int(audio_settings()["sample_rate"])
    shipped = decode(package_dir / files["video"]["path"], sr, channels=2)
    voice = decode(package_dir / files["voice_stem"]["path"], sr, channels=1)[:, 0]
    speech = _speech(load_timeline(package_dir / files["timeline"]["path"]))
    gap = voice_over_rest_db(shipped, voice, sr, speech)
    if gap is None:
        return _result("music_under_voice", ["the voice stem is not the voice in video.mp4"], "")
    need = check_settings()["min_voice_over_music_db"]
    problems = []
    if gap < need:
        problems.append(f"music only {gap:.1f} dB under the voice while it speaks (need {need} dB)")
    return _result("music_under_voice", problems, f"voice {gap:.1f} dB over the music while it speaks",
                   value=round(gap, 1), expected={"min_db": need})


def _outside(intervals: list[tuple[float, float]], n: int, sample_rate: int) -> np.ndarray:
    keep = np.ones(n, dtype=bool)
    for a, b in intervals:
        keep[max(0, int(a * sample_rate)):min(n, int(b * sample_rate))] = False
    return keep


@register("video_no_music")
def _check_video_no_music(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    """format.md «Музыка и длина»: a video with music longer than 60 s also
    ships video_no_music.mp4 -- the same picture (same encoded stream) with
    nothing but voice and sound effects. The music is looked for by its
    shape, not by its level: the voice and music stems are fitted to both
    soundtracks by least squares (outside the sound effects), so even quiet
    music -- enough for a Content ID match -- shows up as a music gain. A
    different track shows up as sound neither stem explains, and, plainest,
    as sound in the voice's pauses, where the cut should be silent."""
    files = package["files"]
    music_on = package.get("music", {}).get("enabled")
    limit = constants.YOUTUBE_MUSIC_MAX_S
    if "video_no_music" not in files:
        if music_on and package["duration_s"] > limit:
            return _result("video_no_music", [f"{package['duration_s']:.1f}s with music: files.video_no_music "
                                              f"is required over {limit:g}s"], "")
        return _result("video_no_music", [], "not needed" + ("" if music_on else ": no music"))
    missing = [k for k in ("voice_stem", "music_stem") if k not in files]
    if missing:
        return _result("video_no_music", [f"files.{', files.'.join(missing)} missing: can't tell what is in "
                                          "video_no_music.mp4"], "")
    path = package_dir / files["video_no_music"]["path"]
    video = package_dir / files["video"]["path"]
    problems = []
    if video_stream_md5(path) != video_stream_md5(video):
        problems.append("video_no_music.mp4 does not carry the same picture as video.mp4")
    if abs(probe_duration_s(path) - probe_duration_s(video)) > DURATION_TOLERANCE_S:
        problems.append("video_no_music.mp4 and video.mp4 differ in length")

    sr = int(audio_settings()["sample_rate"])
    voice = decode(package_dir / files["voice_stem"]["path"], sr, channels=1)[:, 0]
    music = decode(package_dir / files["music_stem"]["path"], sr, channels=2)
    full, cut = decode(video, sr, channels=2), decode(path, sr, channels=2)
    sfx = json.loads((package_dir / files["timeline"]["path"]).read_text()).get("sfx", [])
    n = min(len(voice), len(music), len(full), len(cut))
    mask = _outside([(ev["t_s"] - 0.02, ev["t_s"] + ev.get("duration_s", 0.0) + 0.05) for ev in sfx]
                    + [(0, 0.05), (n / sr - 0.05, n / sr)], n, sr)
    # Channel by channel: music panned or out of phase between them would
    # cancel out of a mono sum.
    shares, other_full, other_cut = [], [], []
    for c in range(2):
        (_, music_full), rest_full = fit(full[:, c], [voice, music[:, c]], mask)
        (_, music_cut), rest_cut = fit(cut[:, c], [voice, music[:, c]], mask)
        if music_full <= 0:
            problems.append("files.music_stem is not the music in video.mp4")
            break
        shares.append(abs(music_cut / music_full))
        other_full.append(rest_full)
        other_cut.append(rest_cut)
    cfg = check_settings()
    share = max(shares) if shares else None
    rise = max((cut_db - full_db for cut_db, full_db in zip(other_cut, other_full)), default=0.0)
    if share is not None and share > cfg["no_music_max_music_share"]:
        problems.append(f"the music is in video_no_music.mp4 at {share:.0%} of its level in video.mp4: "
                        "there is music in it")
    if rise > cfg["no_music_max_other_rise_db"]:
        problems.append(f"video_no_music.mp4 holds sound neither stem explains, {rise:.1f} dB more than "
                        "video.mp4 does: there is music in it")
    # The voice's pauses (and not the sound effects'): nothing but the voice
    # in a cut without music. Measured on what is left once the voice stem
    # is fitted and taken out, channel by channel: a word's tail can run past
    # its timing into the pause (the ninth-circuit trial: -33.5 dB of pure
    # voice there), music can't hide in it.
    speech = _speech(load_timeline(package_dir / files["timeline"]["path"]))
    in_speech = ~_outside(speech, n, sr)
    pauses = mask & _outside([(a - 0.03, b + 0.08) for a, b in speech], n, sr)
    pause_db = None
    if pauses.sum() >= 0.3 * sr and in_speech.any():
        levels = []
        for c in range(2):
            (gain,), _ = fit(cut[:n, c], [voice[:n]], mask)
            rest = cut[:n, c] - gain * voice[:n]
            levels.append(10 * np.log10((np.mean(rest[pauses] ** 2) + 1e-20) / (np.mean(cut[:n, c][in_speech] ** 2) + 1e-20)))
        pause_db = float(max(levels))
        if pause_db > cfg["no_music_max_pause_db"]:
            problems.append(f"video_no_music.mp4 is not silent in the voice's pauses ({pause_db:.1f} dB next to the "
                            "voice): there is music in it")
    share_note = f"music at {share:.1%} of video.mp4's" if share is not None else "music not found in video.mp4"
    pause_note = f", pauses {pause_db:.1f} dB" if pause_db is not None else ""
    return _result("video_no_music", problems,
                   f"same picture, no music ({share_note}, unexplained {rise:+.1f} dB{pause_note})",
                   value={"music_share": None if share is None else round(share, 4), "other_rise_db": round(rise, 1),
                          "pause_db": None if pause_db is None else round(pause_db, 1)},
                   expected={"max_music_share": cfg["no_music_max_music_share"],
                             "max_other_rise_db": cfg["no_music_max_other_rise_db"],
                             "max_pause_db": cfg["no_music_max_pause_db"]})


def run_checks(package_dir: Path, package: dict, channel_profile: dict) -> dict:
    checks = []
    for check_id, fn in CHECKS.items():
        try:
            checks.append(fn(package_dir, package, channel_profile))
        except Exception as e:  # noqa: BLE001 - a crashed check must fail loud, not vanish from the report
            checks.append({"id": check_id, "ok": False, "note": f"check crashed: {e}"})
    passed = all(c["ok"] for c in checks)
    return {"passed": passed, "checks": checks}

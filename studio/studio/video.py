"""Encodes a sequence of logical frames (studio.frame: 270x480 for 9:16,
480x270 for 16:9) into the channel's final H.264 MP4 at ×4 (1080x1920,
1920x1080; docs/architecture.md §12: '×4 nearest-neighbour...
(-sws_flags neighbor)'), and builds a PNG contact sheet for inspection
without needing to open the video."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image

from .constants import FPS
from .frame import SCALE, FrameFormat

# A near-lossless master: the platforms re-encode every upload, and pixel art at x4 is cheap to keep (the
# 82-s trial: 2.0 MB and 53 dB PSNR at x264's defaults, 2.8 MB and 65 dB here). -refs 4 keeps 1080x1920 (and
# 1920x1080, the same number of macroblocks) at H.264 level 4.0: `-tune animation` doubles the slow preset's
# references, which would need level 5.0.
X264_QUALITY = ("-crf", "14", "-preset", "slow", "-tune", "animation", "-refs", "4")


def write_frames_png(frames: list[Image.Image], out_dir: Path, frame_format: FrameFormat) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, frame in enumerate(frames):
        assert frame.size == frame_format.size, frame.size
        path = out_dir / f"frame_{i:06d}.png"
        frame.save(path)
        paths.append(path)
    return paths


def upscale_nearest(frame: Image.Image) -> Image.Image:
    """Exact ×SCALE pixel replication of a logical frame (whatever its format);
    mathematically identical to ffmpeg's scale=...:flags=neighbor for an
    integer scale factor, so the contact sheet (built in Python) and the MP4
    (built by ffmpeg below) always agree pixel-for-pixel."""
    return frame.resize((frame.width * SCALE, frame.height * SCALE), Image.NEAREST)


def build_contact_sheet(frames: list[Image.Image], out_path: Path) -> None:
    out_w, out_h = frames[0].width * SCALE, frames[0].height * SCALE
    sheet = Image.new("RGB", (out_w, out_h * len(frames)))
    for i, frame in enumerate(frames):
        sheet.paste(upscale_nearest(frame), (0, i * out_h))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def encode_mp4(frames_dir: Path, out_path: Path, duration_s: float, frame_format: FrameFormat, fps: int = FPS,
               tone_hz: float = 440.0) -> None:
    """ffmpeg assembles frame_%06d.png (logical) into an H.264 MP4 at the
    format's output size, nearest-neighbour scaled, with a test sine tone
    standing in for the voice track (no TTS in E2a-1)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "frame_%06d.png"),
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={tone_hz}:duration={duration_s}",
        "-vf",
        f"scale={frame_format.output_w}:{frame_format.output_h}:flags=neighbor",
        "-c:v",
        "libx264",
        *X264_QUALITY,
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def encode(frames_dir: Path, audio_path: Path, out_path: Path, frame_format: FrameFormat, fps: int = FPS) -> None:
    """frame_%06d.png (logical) plus a real audio track into an H.264/AAC MP4
    at the format's output size -- same ×4 nearest-neighbour scaling as
    `encode_mp4`, but with real audio instead of a test tone."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(frames_dir / "frame_%06d.png"),
        "-i",
        str(audio_path),
        "-vf",
        f"scale={frame_format.output_w}:{frame_format.output_h}:flags=neighbor",
        "-c:v",
        "libx264",
        *X264_QUALITY,
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def encode_video_only(frames_dir: Path, out_path: Path, frame_format: FrameFormat, fps: int = FPS) -> None:
    """frame_%06d.png (logical) -> the H.264 picture at the format's output
    size (1080x1920, 1920x1080) with no audio; `mux` then adds each
    soundtrack to this one picture, so video.mp4 and video_no_music.mp4 carry
    the very same video stream."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-framerate", str(fps), "-i", str(frames_dir / "frame_%06d.png"),
        "-vf", f"scale={frame_format.output_w}:{frame_format.output_h}:flags=neighbor",
        "-c:v", "libx264", *X264_QUALITY, "-pix_fmt", "yuv420p", "-an", str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def mux(video_path: Path, audio_path: Path, out_path: Path, bitrate: str = "192k", sample_rate: int = 48000) -> None:
    """Copies the picture of `video_path` and encodes `audio_path` to AAC."""
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path), "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-c:a", "aac", "-b:a", bitrate, "-ar", str(sample_rate), "-shortest", str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def video_stream_md5(path: Path) -> str:
    """MD5 of the video packets (not the container): equal for two files
    that share one encoded picture."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy", "-f", "md5", "-"]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
    return out.removeprefix("MD5=")


def probe(path: Path) -> dict:
    """ffprobe's format + streams description of a media file."""
    cmd = ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def probe_duration_s(path: Path) -> float:
    """Measured length of a rendered file (ffprobe `format.duration`): what
    `studio build` writes to `package.duration_s` and what the `duration`
    check compares against the channel range."""
    return float(probe(path)["format"]["duration"])

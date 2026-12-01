"""The 9:16 news video is not changed by the 16:9 frame (studio/studio/frame.py):
the frames the engine draws, and what a build ships -- the cover, the
keyframes, the subtitles, the timeline -- are pixel for pixel and byte for
byte what they were before the frame became a format (origin/main 369e6f3,
01.12.2026). The fingerprints below were taken from that commit; a change to
any of them is a change to every news video, never a side effect.

Pixels are compared, not PNG bytes, so another zlib can't fail the test; the
video's pixels are held to the keyframes by `video_matches_keyframes`.
Run as a script it prints the current ones: `PYTHONPATH=. python tests/test_vertical_unchanged.py`
(from studio/, with STUDIO_REPO_ROOT set)."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from studio.builtin_script import BUILTIN_SCRIPT, builtin_timeline
from studio.channel_assets import load_channel_assets
from studio.constants import FPS
from studio.engine import render_frame
from studio.paths import TEMPLATES_DIR
from studio.template_pkg import load_template

GOLDEN_FRAMES = {
    "nes-desk/8bitnews-us/normal": "7dd8fb1e3e3104a8eed0e484365c1a45468c8b284d645a840905c1a7bd7de3b8",
    "nes-desk/8bitnews-us/serious": "6b0bc23787afd9ae86428cd87aac2d9baec7356269e25e657d0cc682335cbae0",
    "nes-desk/8bitnews-es/normal": "45cf21051bbf2dc863135954946a87799f537e45e958f954f4e961faf5d6ee22",
    "nes-desk/8bitnews-es/serious": "de4be9dcbcdcdaac4e8345480e14c5b9db4d8577b5519415b73e822db941750b",
    "night-report/8bitnews-us/normal": "de59d16265ae267d4d17dcd2f80997f74a3bd9ca104ceabc621bac44c86f41ac",
    "night-report/8bitnews-us/serious": "bf281b195156d2fc2e9622070932676c18aa1c8a404e8b4b002910fb9ef2a6b9",
    "night-report/8bitnews-es/normal": "126450328170f54c7ed52b7d48826122ece260c8dfe4b7063727e9df65b9f0af",
    "night-report/8bitnews-es/serious": "4c98ea11a02ba1e02847616eee0627506523e7ce4d856666116ae27ea0eb7b50",
}

GOLDEN_BUILD = {
    "render": [1080, 1920],
    "format_note": "1080x1920 30fps H.264+AAC",
    "grid_note": "9 images: 1080x1920, 4x4 grid",
    "cover": "783f1e69e1631bc3d445f5136b57cd5c3bf1dd8011f359bfa531e36faf69e3a4",
    "subtitles": "1c8f4beda8f298a0c3f39ade0c3bf652e1743cc3828ea2bac8ff3ea14116f15a",
    "timeline": "aaf3b87fadc67a778065327838c809a2876e6b752d5e7d76dc38b07db6d4493b",
    "keyframes/S1_first.png": "df94995e72708d8cdb4fc92f82b6336931b026c5e60bc356214b8b499b8579ba",
    "keyframes/S1_mid.png": "e199d1d03bff1a6f7e101ed1c1766fad89415a3d4da274b3ebb5f7022fe72475",
    "keyframes/S2_first.png": "3acca6635f4557be620a70a98b97108c9b81601fc33ecaedcde9c45a752c297d",
    "keyframes/S2_mid.png": "aa8d08929244a38f47b88ca1bd2a346751f76d19b18fccacf32eb75d87722caa",
    "keyframes/S3_first.png": "819cd40ab68b917c310b9bc6fe05a012b53c2036f701cc3747eb92d0936e4e5a",
    "keyframes/S3_mid.png": "a966d45198b4303159a70618566ade187b3addeab9b82294f296a975dae5eaaf",
    "keyframes/S4_first.png": "b198de8e4d0954ae37bfe34ebf9f5844b0b420f87c5064e996dfb33e1f5d2b7f",
    "keyframes/S4_mid.png": "b198de8e4d0954ae37bfe34ebf9f5844b0b420f87c5064e996dfb33e1f5d2b7f",
}


def _pixels(path: Path) -> str:
    img = Image.open(path).convert("RGB")
    return hashlib.sha256(f"{img.size}".encode() + np.asarray(img).tobytes()).hexdigest()


def frame_fingerprints() -> dict:
    """Every third frame of the built-in script through both 9:16 templates,
    normal and serious, for both channels."""
    out = {}
    for template_name in ("nes-desk", "night-report"):
        template = load_template(TEMPLATES_DIR / template_name)
        timeline = builtin_timeline(subtitle_style=template.data["subtitles"]["style"])
        for channel in ("8bitnews-us", "8bitnews-es"):
            assets = load_channel_assets(channel)
            for serious in (False, True):
                script = dict(BUILTIN_SCRIPT, serious_mode=serious)
                h = hashlib.sha256()
                for i in range(0, int(round(timeline.duration_s * FPS)), 3):
                    frame = render_frame(script, timeline, template, assets, i / FPS)
                    h.update(f"{frame.size}".encode() + frame.tobytes())
                out[f"{template_name}/{channel}/{'serious' if serious else 'normal'}"] = h.hexdigest()
    return out


def build_fingerprints(out_dir: Path, package: dict) -> dict:
    """What a build of short.json ships, but video.mp4 itself (its bytes are
    ffmpeg's: the checks hold its pixels to the keyframes)."""
    out = {"render": [package["render"]["width"], package["render"]["height"]],
           "format_note": next(c["note"] for c in package["validate"]["checks"] if c["id"] == "format"),
           "grid_note": next(c["note"] for c in package["validate"]["checks"] if c["id"] == "keyframes_grid")}
    for name in ("cover", "subtitles", "timeline"):
        path = out_dir / package["files"][name]["path"]
        out[name] = _pixels(path) if path.suffix == ".png" else hashlib.sha256(path.read_bytes()).hexdigest()
    for scene in package["scenes"]:
        for kf in scene["keyframes"]:
            out[kf["path"]] = _pixels(out_dir / kf["path"])
    return out


def test_the_engine_draws_every_9x16_frame_as_before():
    assert frame_fingerprints() == GOLDEN_FRAMES


def test_a_9x16_build_ships_what_it_did(built_package):
    assert build_fingerprints(built_package["out_dir"], built_package["package"]) == GOLDEN_BUILD


if __name__ == "__main__":
    import tempfile

    from studio.build import build_package

    print(json.dumps(frame_fingerprints(), indent=4))
    with tempfile.TemporaryDirectory() as tmp:
        fixtures = Path(__file__).resolve().parent / "fixtures"
        path = build_package(fixtures / "scripts" / "short.json", "8bitnews-us", Path(tmp),
                             channels_dir=fixtures / "channels", tts_name="stub")
        print(json.dumps(build_fingerprints(Path(tmp), json.loads(path.read_text())), indent=4))

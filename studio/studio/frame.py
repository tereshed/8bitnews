"""The video's frame: the logical size every frame is drawn at and the output
it is encoded to (×SCALE, nearest neighbour). The channel's `format.aspect`
(channel.yaml) chooses it, and the template must be drawn for the same frame
(template.json `aspect`):

- 9:16, the news Shorts: 270x480 logical, 1080x1920 out;
- 16:9, the series episode (owner, 01.12.2026): 480x270 logical, 1920x1080 out.

Everything that depends on the frame's size -- drawing, encoding, the cover,
the checks, the safe zones and the picture style -- takes it from here; there
is no frame size anywhere else. So does whether the subtitles are drawn in the
frame at all (`format.subtitles`, `burns_subtitles`)."""
from __future__ import annotations

from dataclasses import dataclass

from .errors import BuildError

SCALE = 4
"""Every logical pixel is a SCALE x SCALE block of the output, in every format."""


@dataclass(frozen=True)
class FrameFormat:
    aspect: str
    logical_w: int
    logical_h: int
    min_text_scale: int
    """The smallest `text_scale` (plates, the AI line) a template of this frame may
    use. A 16:9 frame is 480 logical pixels across a phone held upright, a 9:16
    frame 270: text has to be twice the 9:16 size to read at least as large
    (owner, 01.12.2026)."""
    min_subtitle_scale: int
    """The smallest `subtitles.style.font_scale`, for the same reason (the 9:16
    templates use 2)."""
    file_suffix: str
    """The frame's own channel files: studio/channels/<id>/safe_zones<suffix>.json
    and images<suffix>.json."""

    @property
    def size(self) -> tuple[int, int]:
        return self.logical_w, self.logical_h

    @property
    def output_w(self) -> int:
        return self.logical_w * SCALE

    @property
    def output_h(self) -> int:
        return self.logical_h * SCALE

    @property
    def output_size(self) -> tuple[int, int]:
        return self.output_w, self.output_h

    def channel_file(self, stem: str) -> str:
        """`safe_zones` -> "safe_zones.json" (9:16) or "safe_zones.16x9.json" (16:9)."""
        return f"{stem}{self.file_suffix}.json"


VERTICAL = FrameFormat("9:16", 270, 480, min_text_scale=1, min_subtitle_scale=1, file_suffix="")
WIDE = FrameFormat("16:9", 480, 270, min_text_scale=2, min_subtitle_scale=4, file_suffix=".16x9")
FORMATS = {f.aspect: f for f in (VERTICAL, WIDE)}


def frame_format(aspect) -> FrameFormat:
    """The frame of `aspect` ("9:16", "16:9"); BuildError for any other."""
    if isinstance(aspect, str) and aspect in FORMATS:
        return FORMATS[aspect]
    raise BuildError(f"aspect {aspect!r} is not a frame the studio draws: it knows {' and '.join(FORMATS)} "
                     "(channel.yaml format.aspect, template.json aspect)")


def channel_frame(channel_profile: dict) -> FrameFormat:
    """The channel's frame, from `format.aspect` in its channel.yaml (required by
    channels/channel.schema.json; a profile without it is the 9:16 the studio
    always drew)."""
    return frame_format(channel_profile.get("format", {}).get("aspect", VERTICAL.aspect))


def template_frame(template_data: dict) -> FrameFormat:
    """The frame a template is drawn for: template.json `aspect`, 9:16 when absent."""
    return frame_format(template_data.get("aspect", VERTICAL.aspect))


BURNED_IN = "burned_in"
SRT_ONLY = "srt_only"
SUBTITLE_MODES = (BURNED_IN, SRT_ONLY)


def burns_subtitles(channel_profile: dict) -> bool:
    """The channel's `format.subtitles`: "burned_in" (the news channels: drawn
    in the frame and written to subtitles.srt) or "srt_only" (the series
    episode, owner 01.12.2026: only subtitles.srt, uploaded to YouTube as a
    caption file; nothing drawn). A profile without it burns them in, as the
    studio always did; any other value is a BuildError."""
    mode = channel_profile.get("format", {}).get("subtitles", BURNED_IN)
    if mode not in SUBTITLE_MODES:
        raise BuildError(f"format.subtitles {mode!r}: the studio knows {' and '.join(SUBTITLE_MODES)}")
    return mode == BURNED_IN


def serious_look(channel_profile: dict) -> bool:
    """The channel's `format.serious_look`: whether serious mode also changes how
    the video looks -- the channel's serious picture style in the prompt
    (images.json `serious`), the scene pictures snapped to the template's muted
    colors, the studio in them. True (the news channels; also a profile without
    the field) as always. False (the series, owner 01.12.2026: every epoch has
    its own colors) keeps the colors; serious mode still sets the voice's pace
    and leaves out music and transition sounds."""
    value = channel_profile.get("format", {}).get("serious_look", True)
    if not isinstance(value, bool):
        raise BuildError(f"format.serious_look {value!r}: true or false")
    return value

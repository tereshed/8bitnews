# studio

The frame engine, template toolkit, voice and sound mix for 8bitnews video
rendering (`docs/architecture.md` §5 "Шаблоны: библиотека и выбор", §12).
Python 3.12, Pillow + NumPy for drawing and quantization, Kokoro-82M (ONNX)
for the voice, ffmpeg for the final MP4. No Remotion, no paid image/voice
APIs; nothing needs the network once the image is built.

## What's in this package (E2a-1)

- `template.schema.json` — the JSON Schema a template package must satisfy.
- `channels/8bitnews-us/` — assets shared by every template for this
  channel: the OFL pixel font, the NES palette, the logo, the anchors
  (`anchors/`: the brief they are drawn from and one sprite set per anchor),
  the platform safe-zone rectangles, and `labels.json`: the AI line's words
  in the channel's language and the optional `sources_url` (below, «The
  sources address»).
- `templates/nes-desk/`, `templates/night-report/` — two template packages
  (data only: `template.json` + PNGs), proving the engine draws any valid
  package without template-specific code.
- `studio/` (the Python package) — the deterministic frame engine, the
  timeline data structure, and the `template validate` / `template preview`
  CLI.
- `tests/` — pytest suite, run in Docker (`make studio-test`).

## Engine model

A frame is a pure function of `(script, timeline, template, channel_assets,
t_abs)` — same inputs always produce the same PNG bytes (`tests/test_determinism.py`).

- **Script** — a `newsroom/contracts/script.schema.json` document (read-only
  input; the engine does not change that contract).
- **Timeline** — `studio/timeline.py`: scenes with absolute start/end,
  per-word timings, subtitle cues, and a voice volume envelope the anchor's
  mouth animates against. It is independent of how it was produced.
  `studio/timeline.py:uniform_timeline` builds one purely from each scene's
  word count and a words-per-minute pace (no audio) — used by tests and by
  `template preview`. E2a-2 adds a TTS adapter that builds the same
  structure from real audio.
- **Template package** — data, not code (`docs/architecture.md` §5): the
  engine (`studio/engine.py`) renders any package that validates against
  `template.schema.json`. It never branches on a template's `id`.
- **Rendering** — every frame is drawn at the logical 270×480 resolution
  (480×270 for a 16:9 channel: «The series episode: 16:9» below; everything
  here holds for both frames)
  and later scaled ×4 to 1080×1920 with nearest-neighbour (`-sws_flags
  neighbor` in ffmpeg; `studio/video.py:upscale_nearest` does the pixel-
  identical thing in Python for the contact sheet). All drawing — plate
  backgrounds, scene images (via `studio/quantize.py:quantize`), and text
  (via `studio/text_render.py`, which rasterizes glyphs to a bilevel mask
  so there is no anti-aliased blend color) — paints the studio, plates and
  text only in colors from `channels/8bitnews-us/palette.json`. Scene
  pictures are the exception (below).
- **Palette subset vs. the anchor** — studio background/foreground layers
  and the placeholder card of a scene without a picture are snapped to the
  *template's* `palette.colors` (or `serious_colors` in serious mode)
  before anything else is drawn on top, in both modes. Scene *pictures*
  keep the generator's colors in normal mode, fitted to the 270×480 grid
  (owner, 29.10: the whole NES palette turned courtrooms brown and grey;
  before that, the 13 colors of `nes-desk` made faces lilac), unless the
  template sets `palette.scene_colors`; in serious mode they snap to
  `serious_colors`. The anchor sprite is composited
  **after** that and is never run through the template's palette at all —
  its pixels stay exactly whatever `channels/8bitnews-us/anchors/<id>/*.png`
  contain (skin/hair/suit tones that are deliberately not in every
  template's muted subset). This is the fix for two review findings: (1)
  serious mode used to re-quantize the *whole* frame, which turned the
  anchor's skin grey; (2) normal mode never restricted scene art to the
  template subset at all, which is why a no-asset scene in `night-report`
  rendered its debug placeholder in `nes-desk`'s pink, not night-report's
  muted colors.

### The AI line and the plates (`channels/8bitnews-us/format.md`, Legal R4/R5)

`studio/engine.py:active_plates` is the single source of truth for what is
shown, kept separate from pixel drawing so it is unit-testable
(`tests/test_ai_label.py`):

- **The AI line** (`plates.ai_label`, owner 29.10: "не в лоб", at the
  bottom; 04.11: on a strip, because the outlined line got lost over busy
  pictures) — one small grey line on a narrow black strip, centered at
  the template's `y` under the subtitles (or, with `plates.ai_label.right`,
  in the bottom right corner, at its own `text_scale`: nes-desk-wide, owner
  02.12.2026), on every frame: "AI voice", or
  "AI voice · AI illustration" while `ai_illustration` is active
  (`engine.ai_label_text`). It is there from the first frame to the last,
  which covers both the start and the "regular intervals" of the AI Act
  Code of Practice.
- `ai_illustration` — any frame where a real person's likeness may be in
  frame: the current scene's own `real_people` is non-empty, or (for an
  anchor shot) the next scene shot's is — the screen behind the anchor shows
  the anchor scene's own picture when it has one, else the next scene
  shot's (`_next_scene_shot`), so both count — "AI illustration" holds for that
  scene's entire duration either way. With hand-made `--assets`, an
  `<anchor scene id>.png` there is that anchor shot's screen picture.
- `scene_title` / `source_plate` — straight from the scene's
  `on_screen_text` / `source_plate` fields, wrapped to fit the template's
  own plate rect width (`studio/engine.py:_max_chars_for_rect`). Each plate
  is as wide as its longest line and centered in its rect; a plate with
  `below` sits under that plate when it is shown (`content_plate_boxes`):
  the source on top, the title under it, the title alone at the top.
- **The sources address** (format.md block 7 «Финал»: the address of the
  sources page in the frame; QA and Legal, 16.11) — on the screen of the
  last anchor shot, under the logo (`engine.logo_card`), when the channel's
  `labels.json` has `sources_url`, without a scheme. It is the channel's
  sources index, `hub.8bitlang.org/c/<channel id>`, not the video's own
  `/s/<code>` page: that code comes from the hub release, which exists only
  after the video is built. The address is drawn in the pixel font, split
  only before a `/` into the fewest, most even lines that fit inside the
  card's 8-px margin (`engine.address_lines`: `hub.8bitlang.org` and
  `/c/8bitnews-es`), each line centered, in the palette color with the most
  contrast on the screen's `border_color` (NES white on black in both
  templates). The logo keeps a whole-pixel scale, made smaller if both
  wouldn't fit otherwise (on the 170×136 screen it stays ×4). A part between
  slashes longer than a line, or a screen too small for both, is an error,
  never a cut or overflowing address. Without `sources_url`, the screen
  shows the logo only.

### Safe zones

`channels/8bitnews-us/safe_zones.json` has each platform's official
safe zone (TikTok, YouTube, Instagram, checked 29.10 — the platforms
publish them for ads only), their intersection `ads_common_rect`, and
`common_safe_rect`, the working area for organic posts, which have no ad
call-to-action in the bottom band. Templates in this repo place every
plate, the AI line, the subtitles and the cover title's plate inside
`common_safe_rect`, centered in the frame (owner, 29.10): on TikTok the
right end of a long line can reach under the button column. `studio
template validate` checks them against the file — and, separately, that
none of them but the cover's (the cover has no anchor), and no layer drawn
in front of the anchor (`front`), overlap the face of any active anchor (each `channels/8bitnews-us/anchors/<id>/manifest.json`
`face_rect`, mapped into frame coordinates by `studio.anchor.x/y/scale`
via `AnchorSprites.face_rect_in_frame`). A 16:9 channel's rectangles are
in `safe_zones.16x9.json` («The series episode: 16:9»).

### Subtitles

`studio build` splits the timed words into cues with the template's
`subtitles.style.max_lines`/`max_chars_per_line` (`split_cues`; the
channel-wide `MAX_SUBTITLE_CHARS_PER_LINE`/`MAX_SUBTITLE_LINES` in
`studio/constants.py` only cover a template without them), and the engine
re-wraps each cue the same way. Both templates draw subtitles at
`font_scale` 2 (16 px glyphs, 12 characters a line, owner 29.10: "должны
читаться лучше"), white on a black plate as wide as the longest line,
centered and bottom-aligned in `subtitles.rect` (`engine.subtitle_box`). A
cue with a word longer than a line ("administration") drops to scale 1,
24 characters a line, rather than break the word (a 16:9 template's scale 4
drops one step at a time: «The series episode: 16:9»).

### Motion

Every `shot: scene` picks one of its template's `pan`/`zoom` presets
deterministically by the scene's ordinal position in the script, round-
robin (`engine.py:_select_scene_motion`) — `studio template validate`
requires at least one `pan` or `zoom` preset to exist, since a template
with none would leave some scenes with no motion at all.

- **`pan`** (`dx_px`/`dy_px`, `duration_s`): the scene's image is rendered
  once at an oversized canvas (`LOGICAL_W + dx_px` × `LOGICAL_H + dy_px`),
  and the visible window crops a `LOGICAL_W`×`LOGICAL_H` rectangle that
  slides across it by whole pixels as the scene plays. No resize is ever
  applied to produce the pan itself — only `Image.crop`.
- **`zoom`** (`max_px`, `duration_s`): over the preset's duration the
  picture is fitted to a canvas that grows 2 px at a time up to `max_px`
  wider than the frame (and as much taller as keeps the 9:16 shape), and a
  centered `LOGICAL_W`×`LOGICAL_H` window is cropped out of it; after
  `duration_s` it holds. As with a pan, the picture is fitted from its
  source straight to that logical canvas and the frame is a crop, never a
  resize of a rendered frame (which is what produced inconsistent pixel
  widths in an early version), so every logical pixel of the output stays
  an exact 1:1 NES-grid pixel. An earlier version jumped to a 2× crop
  halfway through and held it for the rest of the scene: half the picture
  was off screen, and in trial 2 QA read S4's filing cabinets as a
  staircase.
- **`parallax`** (`layer_indices`, `shift_px`): while an anchor shot plays,
  the studio's background/foreground layers whose index is in
  `layer_indices` drift horizontally by `layer.parallax * shift_px`,
  following a triangle wave that is exactly 0 at both ends of the scene
  (so consecutive anchor shots never jump at the cut).
- **Transitions** (`cut`/`wipe`/`pixelate`/`slide`, `duration_s`): picked
  deterministically per scene boundary, round-robin over
  `template.transitions` by the new scene's index. Each type blends the
  previous scene's frozen last frame into the new scene's first
  `duration_s` seconds using only crop/paste (never pixel blending), so
  every pixel is always an exact color from one of the two source frames.
  A transition may carry a `sound` (below, «Sound»).
- `shot: anchor` scenes separately animate the anchor's blink and mouth
  (2-3 frames, driven by the timeline's volume envelope) regardless of
  which motion preset the scene shown on the screen behind the anchor is
  using (the anchor scene's own picture `<assets>/<id>.png`, else the next
  scene shot's; the last anchor shot shows the channel logo and the sources
  address, «The sources address» below). The screen
  sits centered above the anchor with a 2-px frame (`studio.screen`), and
  the desk is a layer drawn in front of the anchor (`front: true`).

## Making a new template without writing code

1. Copy `templates/nes-desk/` to `templates/<your-id>/`.
2. Edit `template.json`: studio layers, anchor position, palette subset
   (+ `serious_colors` if it supports serious mode), plate rects/colors
   (must stay inside `channels/8bitnews-us/safe_zones.json`'s
   `common_safe_rect`), subtitle rect/style, motion presets, transitions,
   cover layout, and `fit` (serious mode support, moods, tags).
3. Replace the PNGs in `assets/` — same filenames or update `template.json`
   and the `assets` list. Every color must come from
   `channels/8bitnews-us/palette.json`.
4. `python -m studio template validate templates/<your-id>` until it's
   clean, then `python -m studio template preview templates/<your-id> --out
   /tmp/preview` to look at it.

No change to any `.py` file is needed — `tests/test_render_second_template.py`
is exactly this check against `templates/night-report/`.

## Anchors (E2b-1)

The channel has several anchors, women and men, and each video is presented
by one of them (`channels/8bitnews-us/format.md`, "Ведущие";
`docs/architecture.md` §5, "Ведущие: ротация"). Each anchor is a sprite set in
`channels/8bitnews-us/anchors/<id>/`:

- `manifest.json`: `status` (`active` anchors are picked for new videos; a
  `retired` one stays loadable so an old package still validates),
  `voice_id` (the anchor's own Kokoro voice: one face, one voice), the
  `canvas` every anchor of the channel shares (`anchors/brief.json`, so any
  template places any anchor), `face_rect`, the poses, blink and mouth
  frames with their offsets, and `source`: the model, prompt and edits it
  was drawn with;
- `body.png` (the calm, neutral candidate itself: both the normal and the
  serious pose, since format.md wants the anchor neither smiling nor
  gesturing in serious mode), `eyes_open`/`eyes_closed` and
  `mouth_0`/`1`/`2` patches pasted over it at the manifest's offsets.

**Which anchor.** `studio build --anchor <id>`: in the pipeline hub picks it
(`anchor_pick`, E2c: not one of the channel's last videos' anchors). Without
it, the studio picks an active anchor from the script's content
(rendezvous hashing: adding or retiring an anchor moves only the scripts
it wins or held), so a rebuild keeps its anchor. A retired anchor is
accepted only by `--anchor`, to rebuild a video it presented, and the
package notes say so. `package.json` records `anchor.id` and
`anchor.chosen_by` (`argument` or `script`); `voice.voice_id` is that
anchor's voice.

**Every voice keeps the channel's pace.** Kokoro voices read at different
speeds at the same setting, and format.md's word budget assumes ~144 words
a minute whoever reads, so each voice has its own `speed` and
`serious_speed` in `config.json` `tts.kokoro.voices`, measured on the demo
script (words over the audio's length, scene pauses included, as the voice
casting measured). A voice without one fails the build.

**Drawing a new anchor** is a one-off with a person choosing, not part of a
video build (key: env `STUDIO_OPENROUTER_API_KEY`; every reply is cached
under `STUDIO_IMAGE_CACHE`, so running again pays nothing):

1. `studio anchor candidates --channel 8bitnews-us --out <dir> [--looks w1,m3]`
   draws one picture per look of `anchors/brief.json` (Gemini Flash Image
   through OpenRouter, about $0.07 each): an adult anchor, front view, on a
   flat green background, from a prompt that carries format.md's rules (not
   chibi, not a mascot, resembling no real person, no text or logos). Each
   becomes a sprite (`studio/sprite.py`): the background, and any pocket of
   it the figure encloses, is cut out; every picture pixel is snapped to the
   NES palette *before* downscaling and each sprite pixel takes its block's
   most common color, so outlines stay black instead of smearing into
   halos; snapping weighs hue more for near-neutral colors, so a white
   shirt stays white. `<dir>/<look>/studio.png` shows it in the default
   template's studio; a head cut off by the top edge or a refusal is drawn
   once more.
2. A person picks faces and a voice for each.
3. `studio anchor build --channel 8bitnews-us --from <dir>/<look> --id <id> --voice <voice>`
   asks a vision model (`google/gemini-3.5-flash-lite`) for the head, eyes
   and mouth boxes, has the image model edit the *same* picture three times
   (eyes closed; mouth slightly open; mouth open), lines each edit up with
   the original (image models redraw an edit a few pixels off) and cuts
   only the eyes or mouth patch out of it. An edit that changed nothing
   there, or redrew more than 15% of the rest of the face (the patch would
   not fit), is drawn again, up to three times; so is a set of boxes that
   doesn't make a face. About $0.21 an anchor. Before any paid call the
   voice must be pinned in `models.json`, measured in `config.json` and not
   another active anchor's. The set is built beside the roster
   (`anchors/.<id>.building`) and checked (`anchors.anchor_problems`, also
   run by the tests over the whole roster, with `roster_problems`: someone
   to pick, no two active anchors sharing a voice): canvas, sizes, palette,
   frames inside `face_rect`, opaque patches, the voice. Only a set that
   passes replaces `anchors/<id>/`.
   A replied refusal or an unreadable answer is never cached, so running
   the command again asks again.

`studio template validate` checks plates and subtitles against the face of
*every* active anchor, and that every anchor fits in the frame at the
template's `studio.anchor` place (the cover has no anchor).

## Scene pictures (E2b-2)

`studio build --images openrouter` draws the picture of every `shot: scene`,
the screen of every anchor shot whose `visual` says what the screen behind the
anchor shows (`scene_prompt.screen_content`: "…; the screen behind the anchor
shows X" → X, drawn to fill the screen; the last anchor shot keeps the channel
logo; if no screen picture passes the check, a screen-sized logo card stands in),
and a `custom` cover, with the image provider instead of reading them
from `--assets` (key: env `STUDIO_OPENROUTER_API_KEY`; models: `config.json`
`images`, Gemini Flash Image to draw and Gemini Flash Lite to check). The
frame engine then snaps each picture to the 270×480 grid (480×270 for a 16:9
template, which asks for 16:9 pictures: «The series episode: 16:9») and the
template's NES palette, like any scene asset.

**The prompt** (`studio/scene_prompt.py`, `studio/scene_images.py`) is the
channel's style (`channels/8bitnews-us/images.json`: NES pixel art, how
people are drawn, what no picture may contain), the template's own look
(`template.json` `image_style`, e.g. night-report's dark blue night; in
serious mode the channel's muted `serious` look instead), and the scene's
`visual` cleaned by `clean_visual`, a deterministic function with its own
tests:
- real people never reach the image model by name. Every scene is cleaned
  of *everyone* in the script's `real_people` (a scene can mention someone
  it doesn't show). Each name is reduced to its words (titles of any length,
  initials and suffixes dropped; accents and curly apostrophes folded), and
  the visual loses the full name with any middle names or initials, the
  surname in any case, every other word when capitalized, each with a title
  in front and a possessive behind: "Secretary of State Shirley Weber",
  "Donald J. Trump", "WEBER's office", "Pedro Sanchez" for "Pedro Sánchez",
  "President Xi" all become "a person". A surname that is also a word goes
  everywhere ("the price of eggs" for Tom Price): a leak is worse than a
  clumsy scene. Nicknames not in `real_people` ("AOC") can't be known.
  `leaked_names` then checks the whole prompt by the same rules, and a
  prompt that fails it is never sent (`BuildError`);
- quoted words and what something is "labeled" or "marked" with are
  dropped, and so are dates and numbers: the model draws them as text, and
  no redraw talked it out of a "calendar from Oct 13 to Oct 15" in the
  ninth-circuit trial. Calendars, notes and newspapers are asked for blank;
- motifs of known games (a question mark, a "?" block, power-ups, "GAME
  OVER", pipes, Tetris, Pac-Man) become neutral ones; a flag becomes a plain
  light grey flag (format.md's half-mast flag stays possible; a "one-color"
  flag came back red, a party color), and a bare flagpole flies one; the
  seal of a state or office, coats of arms, emblems and logos become plain
  shapes.

**The check.** Every picture goes to a vision model that answers in JSON
whether it shows text, logos, the flag of a real country or organization or
a seal, video game elements, photorealism, gore, or people the scene's
cleaned `visual` (given to the check) doesn't ask for; a key missing from
the answer counts as found. A picture that fails, one that doesn't decode,
one under 256 px on its short side, and a refusal are drawn again (a refusal
and an undecodable reply are never cached), the broken rule stated harder,
at most twice. If no attempt passes, the channel logo on the template's
darkest color stands in, `package.json` `notes` says which scene and
why, and the package fails `picture_fallback` (below), so it goes back to Video
before QA is paid for. Extra people alone are not worth a card: the first
attempt with nothing else wrong is kept, and the notes say so. Every attempt is kept in the package
(`images/attempts/`), with its prompt, check and cost in `package.json`
`images.scenes[].attempts`. Every cover carries the "AI illustration · AI
text" line (its picture shows the story, maybe its people by role, and its
title is generated), and `ai_label` checks it. A scene picture is asked to keep its top fifth plain
background (`images.json` `top_room`): the source and title plates go
there.

**Cost.** About $0.067 a picture and $0.001 a check, so a video of six
scene shots costs about $0.41, more with redraws; `package.json`
`images.cost_usd` has the exact figure. Replies are cached by request
(`STUDIO_IMAGE_CACHE`): rebuilding the same script pays nothing.

**Rebuilds.** `studio build --images openrouter --reuse-from <dir> [--reuse-package-id <id>] [--redraw S3,S7,cover]`:
`<dir>` holds an earlier package's `package.json` and `images/`
(`newsroom/tools/video_build.py --reuse-package` unpacks them from its
`media.package_archive`). A picture is taken from it, with no generator call and
at $0, when it was accepted (not a neutral card; its recorded check passed or it
was kept with only `extra_people`), the file still decodes and is the accepted
attempt, `--redraw` doesn't name it, and the prompt it would be drawn from is word
for word the earlier one: that prompt holds the channel's style, the template's
look, serious mode, the shot's frame and the visual cleaned of everyone in the
script, so anything that feeds the picture changing means a redraw, and scene ids
may shift. The report records `images.scenes[].reused_from` (package, its scene id
there, sha256) with empty `attempts`, and a line in `notes` lists what was reused and
what was drawn again and why. A remark on the cover or an anchor shot without a
picture of its own redraws the picture it shows. A redraw starts past the
generator variants the prompt already used, or the cache would hand back the
rejected picture. An unreadable `<dir>` means every picture is drawn, with a note.

**A neutral card fails the package**: `picture_fallback` (fix owner Video), or
`picture_fallback_redrawn` (fix owner Script: its `visual` has to change) when
`--redraw` named that picture; the note lists every card and what its attempts found.

## Picking template, anchor, track and cover layout (`studio pick`)

`studio pick --script s.json --channel 8bitnews-us --recent recent.json` prints what the
video is made with (`studio/pick.py`), chosen by code against the channel's last videos
(`recent.json`: hub `releases_recent`'s answer, or a list of `package.json`, newest first):

- **template** — among the channel's `format.templates` that fit the script
  (`fit.serious_mode`: `required` only for serious scripts, which then prefer such
  templates; `fit.moods` must include `script.music.mood` when there is music), not one
  of the last 3 videos' templates; `script.template` (an experiment arm) wins;
- **anchor** — an active anchor not used by the last 2 videos;
- **track** — approved, licensed for every enabled platform, the script's mood, energy
  within 1 of the nearest, not one of the last 5 videos' tracks; also its `music_key` in
  the store. None when the channel's `experiments.music_off` test (owner, 18.11.2026) puts
  the story in the arm without music: half of the scripts with music, by the hash of
  `script.dossier`, between the test's `from` and `until` (UTC). `studio build` leaves the
  music out for them too, whatever track it is given, and records the arm in
  `package.json` `experiment` (`{"id": "music_off", "arm": "on" | "off"}`, also in the
  pick) (`studio/experiments.py`);
- **cover_layout** — where the cover title's plate goes, `bottom` or `top` (owner,
  07.11.2026): the opposite of the newest recent video that recorded one (`cover.layout`
  or `pick.cover_layout`), by the script's hash when none did. Releases hub marks
  `rejected`, `changes_requested` or `failed` never reached the feed and don't count
  (`pick.recent_from_hub`), so a rebuild after "changes requested" keeps its turn;
  template, anchor and track still rotate against them.

Among what is left, the one used least recently wins (never used first), ties by a hash
of the script, so the same script and history always give the same pick.
`newsroom/tools/video_build.py` runs it and passes the result to `studio build`
(`--template`, `--anchor`, `--music-track`, `--cover-layout`).

`--keep keep.json` (a rebuild: the earlier package's `template`, `anchor`, `music_track`,
`cover_layout` and `package_archive`) keeps each of them unless `--exclude` names that
kind or it no longer holds: not among the candidates above any more (a retired anchor, a
template or track that no longer fits the script or the channel's enabled platforms), or
taken by a video that reached or may still reach the feed since, the earlier package
itself aside. That kind alone is then picked as above, and `notes` says why.

## Running things

```sh
make studio-image           # build the Docker image (Python 3.12, ffmpeg, Kokoro model)
make studio-test             # pytest, in Docker
make studio-preview          # renders templates/nes-desk into out/studio-preview/
make studio-build-sample     # the demo script, stub voice: quick, no model run
make studio-demo             # the demo reel with the real voice, then studio validate
```

Without Docker (needs a local Python 3.12 + the pinned `requirements.txt`):

```sh
cd studio
python -m studio template validate templates/nes-desk
python -m studio template preview templates/nes-desk --out /tmp/preview
```

`scripts/generate_assets.py` is the script that drew the placeholder PNGs
in `channels/8bitnews-us/` and `templates/*/assets/`; it is not part of the
shipped engine, just how the placeholders were made (documented so the
next pass can regenerate or replace them deliberately).

## `studio build` (E2a-2a)

`studio build --script <script.json> --channel <id> [--channels-dir <dir>]
[--template <dir-or-id>] [--assets <dir>] [--tts kokoro|stub]
[--music-file <file>] [--music-track <id>] [--cover-layout bottom|top]
[--images openrouter [--reuse-from <dir>] [--redraw <names>]] [--note <text>]
--out <dir>` turns a
`newsroom/contracts/script.schema.json` document into a self-contained
`newsroom/contracts/video_package.schema.json` package: `video.mp4`,
`video_no_music.mp4` (a video with music longer than 60 s), `subtitles.srt`,
`cover.png`, `timeline.json`, a copy of `script.json` and of the template
package used, every scene's `keyframes/<id>_first.png` / `_mid.png`, the
sound stems `stems/voice.flac` and `stems/music.flac`, and `package.json`
itself.

Pipeline (`studio/studio/build.py`): per-scene TTS (`studio/studio/tts.py`;
`studio.pronunciation` applies/undoes `script.pronunciations` hints around
it, general code, not the adapter's) -> `timeline.timeline_from_voice`
(real word timings, each scene as long as its voice audio, plus the
template's `timing.scene_pause_s` gap between scenes, none at either end;
a video up to 0.5 s over the channel's maximum gets those gaps closed a
little, with a note in the package, and the words stay) -> with `--images`,
a voice still outside the channel's length stops the build here with
"narration length: ...", how far off it is and about how many words, before
any picture is drawn; the final `duration` check still measures video.mp4
-> scene pictures -> frames rendered and written to disk one at a time -> the picture,
encoded once (`video.encode_video_only`: H.264, ×4 nearest-neighbour to
1080×1920 @ 30fps) -> the soundtrack (`audio.mix`, below) muxed onto it as
AAC, and for a long video with music a second soundtrack without music
muxed onto the same picture -> cover + keyframes -> a schema-validated
`package.json` with `studio validate`'s result already attached in
`validate`.

The TTS adapter comes from `--tts`, else the channel's
`format.voice.provider`; the voice is the anchor's (`voice_id` in its
manifest). Each adapter builds itself from its own settings in
`config.json` (`tts.<name>`: the stub's `wpm`/`serious_wpm`, each Kokoro
voice's `speed`/`serious_speed`), so `build` never branches on its name.

**Files in the container.** `studio-test` and `studio-build-sample` mount
the repo root read-only at `/repo` and set `STUDIO_REPO_ROOT=/repo`: the
channel's publishing profile (`<channels-dir>/<id>/channel.yaml`, default
`$STUDIO_REPO_ROOT/channels`, overridable with `--channels-dir` on both
`build` and `validate`) and the contract schemas
(`$STUDIO_REPO_ROOT/newsroom/contracts/*.schema.json`) are read from there,
separately from `studio/channels/<id>/` (the font/palette/anchor assets
`template.palette()`/`channel_assets.py` use). If the root isn't mounted,
`studio.repo.repo_root()` raises instead of silently skipping anything that
needs it.

**Subtitles.** `studio.subtitles.split_cues` replaces E2a-1's
`split_subtitles`: it groups actual timed words (not re-split narration
text) into cues capped at the active template's
`subtitles.style.max_lines`/`max_chars_per_line`, cutting after the last
sentence punctuation (or a comma from the 3rd word on) inside the maximal
group that still fits, and holding a cue up to the next one's start if the
gap is under 0.3s. The same cues go on screen and into `subtitles.srt`.

**Cover** (`build._render_cover`, owner 07.11.2026: a cover shows what
happened, not the studio). The story picture fills the whole 270×480 frame:
for `cover.frame: S*` that scene's own picture; for an anchor scene, what its
screen shows (`build._cover_picture_id`, as `engine._render_anchor_shot`): its
own landscape screen picture, center-cropped, else the next scene shot's; for
`custom` `<assets>/cover.png`; fitted and snapped like any scene picture
(`engine.scene_palette`). Only a build without pictures (no `--assets`, no
`--images`: sample builds, tests) uses the template's
`cover.layout.background`. A cover with no picture to show — the last anchor
scene, whose screen shows the logo, or a missing file — fails the build
before TTS and before any picture is paid for (`build.check_cover`, "no
picture for the cover": `video_build.py` hands it to Script), and so does a
`cover.text` containing the AI line's own words (`labels.json` `ai_text`, any
case). No anchor, no studio, no scene plates, no subtitles. `cover.text` (format.md: up to 30 characters) is word-wrapped
by `cover.layout.text_rect`'s w/h, its x/y no longer matter
(`cover_title.fit_cover_title`). `cover.layout.font_scale` controls the
title size independently of scene text (default 1 for older templates).
Both shipped templates use 2: 16 logical pixels, 64 pixels at 1080×1920,
with room for three 14-character lines. Prefer 2–4 short words, up to 24
characters, and check readability at 160px wide; shorten text rather than
shrinking the font. `fit_cover_title` raises a readable `BuildError` if the
title needs more lines than the rect has room for, checked before TTS; at
the larger size a word longer than a line fails too, instead of being split
or causing the font to shrink. The lines are centered in the subtitle colors
with their outline on one solid black plate, as wide as the widest line plus
padding and centered (`cover_title.cover_plate_box`): `--cover-layout
bottom` puts its lower edge 4 px above the AI strip, `top` its top 4 px
under the top of the channel's `common_safe_rect`. The AI line is always
there, "AI illustration · AI text" («Ilustración IA · Texto IA»,
`labels.json` `ai_text`): the picture and the title are generated (AI Act
art. 50(4)), so `cover.text` doesn't carry "AI text" itself. The cover is
drawn at 270×480 and upscaled, not re-quantized. `package.json` `cover`
records `{frame, layout, picture: <scene id> | custom | template}`
(`video_package.schema.json` `cover`). `studio
template validate` places both plates for the longest title a build accepts
and requires them inside `common_safe_rect` and clear of the AI line.

**Build scratch.** `frames/` (every logical frame) and the `_*` work files
are deleted at the end of the build; `--keep-work` keeps `frames/` for
debugging. `package.duration_s` is the measured length of `video.mp4`
(ffprobe), and `package.script` is the script's path relative to the repo
root when it lives inside it.

**Pronunciations** match whole words, case-sensitively: a hint's `text` may be
one word or a phrase ("Deutsche Welle"), which matches the same words in a row
with no punctuation between them; punctuation around the word or phrase and a
trailing 's stay. Where hints overlap, the longer phrase wins. A phrase's
respelling is timed back onto its original words one to one when it has as
many words, otherwise in proportion to their length. A hint that matches no
word is not applied: `build` prints a warning and records it in
`package.notes`.

**Plates never cut text.** `scene_title` and `source_plate` wrap scene text
to the plate width and hold up to `max_lines` lines (template schema, 1–3,
default 2). `build` refuses a script whose
`on_screen_text` or `source_plate` needs more lines (format.md: title up to
2 lines, source up to 3 — `scene_title` uses 2, `source_plate` 3), naming the scene, the
field and the line count (`build.check_plate_text`), before any TTS or
rendering. `studio template validate` requires such a plate to be at least
`10*max_lines+2` px high.

**Pauses between scenes** hold the previous scene's picture
(`Timeline.scene_at` returns the last scene that has started); before
E2a-2b they rendered black.

**`studio validate --package <dir>/package.json [--channels-dir <dir>]`**
runs the registry in `studio/studio/checks.py` and exits non-zero if any
check fails. Each check is a function registered under a fixed `id` with
`@register("<id>")`, returning `{id, ok, value, expected, note}`:

| id | what it checks |
|---|---|
| `format` | 1080×1920, 30 fps, H.264 + AAC (ffprobe) |
| `duration` | measured `video.mp4` length inside the channel range and within 0.1 s of `package.duration_s` |
| `file_size` | `video.mp4` ≤ `max_file_size_bytes` (`studio/config.json`) |
| `subtitles_cover_words` | SRT cue text and timing against `timeline.json` words (below) |
| `package_schema` | `package.json` against `video_package.schema.json`; `sha256`/`bytes` of every file record (`files.*` including `files.template` = `template/template.json`, scenes' keyframes) against the file, no path outside the package; every keyframe the package lists has its `timeline.json` record (scene, `t_s = frame/30`) |
| `template_valid` | the package's `template/` copy passes `studio template validate` and is the template `package.template` names |
| `keyframes_grid` | keyframes and cover: 1080×1920, every 4×4 cell one color (no palette: scene pictures keep their colors) |
| `ai_label` | on every keyframe, by pixels: the AI line's strip and glyph pixels equal the line drawn with its format.md text — «AI voice», «AI voice · AI illustration» whenever a real person is in frame (scene or the screen behind the anchor); «AI illustration · AI text» on every cover — stated independently of `engine.active_plates`, which must agree |
| `face_clear` | on anchor keyframes, the face rect equals the anchor sprite for that moment (pose, blink, mouth); the cover has no anchor |
| `video_matches_keyframes` | each keyframe PNG against the video frame with the same number, per 4×4 cell: no cell's mean difference above `max_keyframe_cell_diff` (`studio/config.json`) |
| `no_black_frames` | ffmpeg `blackdetect` (whole picture black, `pic_th=1.0`): no black frame anywhere; an unreadable video fails |
| `disclosures` | `ai_voice`, `ai_visuals` true and `ai_label` true for every enabled platform |
| `picture_fallback` | no neutral card stands in for a picture (`images.scenes[].fallback`), except on a picture `--redraw` named; the note lists each card and what its attempts found |
| `picture_fallback_redrawn` | no neutral card on a picture `--redraw` named: drawing it again didn't help (fix owner Script: `newsroom/tools/stage_report.py`) |
| `loudness` | integrated loudness (EBU R128, ffmpeg `ebur128`) of `video.mp4` and `video_no_music.mp4`, measured on the encoded files: −14 ± 1 LUFS (channel policy, `studio/constants.py`, not a setting) |
| `true_peak` | true peak of both files ≤ −1 dBTP (`constants.MAX_TRUE_PEAK_DBTP`) |
| `silence` | ffmpeg `silencedetect`: no stretch below −50 dB longer than 1.5 s in either file (`constants.SILENCE_THRESHOLD_DB`, `MAX_SILENCE_S`) |
| `music_under_voice` | with music, measured on `video.mp4` itself: over the word spans of `timeline.json`, the voice stem is fitted to each channel by least squares and subtracted; the voice must be at least 10 dB louder than what is left (`checks.min_voice_over_music_db`). The remainder is the music plus ~20–35 dB-down limiter and AAC error; channel by channel, so panned or out-of-phase music isn't lost in a mono sum; a stem that isn't the voice in the video leaves the voice in the remainder and fails |
| `video_no_music` | a video with music longer than 60 s (`constants.YOUTUBE_MUSIC_MAX_S`) has `files.video_no_music`; when there is one, it carries the very same video stream as `video.mp4` (packet MD5) and the same length, and holds no music: the voice and music stems are fitted to both soundtracks channel by channel (outside the sound effects), and the music's gain in the cut must stay under 5 % of its gain in `video.mp4` (`checks.no_music_max_music_share`) — quiet music, enough for a Content ID match, is found by its shape — while sound neither stem explains may exceed what `video.mp4` itself leaves (limiter and AAC error) by at most 6 dB (`checks.no_music_max_other_rise_db`), which catches another track; and in the voice's pauses (outside the sound effects), once the voice stem is fitted and taken out channel by channel, what is left is at least 35 dB under the voice (`checks.no_music_max_pause_db`) — a real Kokoro cut measures about −65 dB there (a word's tail running into a pause is voice, not music: the ninth-circuit trial has −33.5 dB of it), any music shows |

Keyframes taken mid-transition (only a scene shorter than its transition
gets them) are skipped by `face_clear`: there the picture legitimately
mixes two scenes. `ai_label` checks them too: the AI line is drawn after
the transition and holds still, saying "AI illustration" when either scene
has a real person in frame.

Negative tests in `tests/test_validate_checks.py` and
`tests/test_validate_audio.py` corrupt a copy of the
session build with `corrupt_copy` (which re-hashes every file record unless
`rehash=False`) and expect that one check to fail.
- `duration` measures `video.mp4` with ffprobe: it must be inside the
  channel's `format.duration_s` and within 0.1 s of `package.duration_s`.
- `subtitles_cover_words` reads cues from `subtitles.srt` and words from
  `timeline.json`. Words are handed to cues in order; each cue's text without
  whitespace must equal its words glued together (a word `wrap_words` split
  across lines still matches), each word must lie inside its cue's time
  (±1 frame), cues must not overlap, and every scene's words must equal the
  script's `narration.split()` (no pronunciation respelling in subtitles). The same registry backs
the `validate` field a fresh `studio build` writes into its own
`package.json`.

```sh
make studio-build-sample   # builds tests/fixtures/scripts/demo.json with the
                            # stub voice and the test loop into out/studio-sample/
```

## Voice: Kokoro (E2a-3)

`--tts kokoro` (the channel default, `channels/8bitnews-us/channel.yaml`
`format.voice`) runs Kokoro-82M v1.0 (Apache-2.0) offline through
onnxruntime: the onnx-community export that also outputs every phoneme
token's duration. `docker build` downloads the model, its tokenizer and the
voices listed in `models.json` from fixed Hugging Face URLs (one pinned
revision) and checks each file's sha256 (`scripts/fetch_models.py`);
espeak-ng 1.52 (the build the voice casting used) comes from the
`espeakng-loader` wheel, installed with `--require-hashes`.

**Voices.** Each anchor names its voice (`voice_id` in its manifest, see
"Anchors"). Another Kokoro voice: add its `voices/<id>.bin` entry from the
same revision to `models.json`, rebuild the image, and give it a measured
`speed`/`serious_speed` in `config.json` `tts.kokoro.voices`. Pauses after a
sentence and a clause: `sentence_pause_s` (0.25) and `clause_pause_s` (0.1).

**Word timings: Kokoro's own, not forced alignment.** The model reports how
many 25 ms frames it spends on every phoneme, and its audio follows those
frames exactly, so word timings come from the same pass that made the
sound — no second model, no extra dependency. Three corrections
(`studio/studio/kokoro.py`):
- espeak-ng phonemizes the whole scene at once (function words come out
  reduced, as in speech) and sometimes joins words ("in the" -> `ɪnðə`), so
  the phonemes are matched back to words character by character against
  each word phonemized on its own;
- the model folds silence into the edges of a phrase (half a second into a
  scene's last vowel) and starts a word after a pause a few frames before
  its token: each word's edges are snapped onto the audio (trimmed over
  quiet, widened over sound by up to 0.1 s, never into a neighbour);
- in running text the model pauses by itself (0.4–0.7 s after a full stop,
  0.2–0.5 s after a comma), but not always — "Alpha. Bravo." runs on with
  25 ms between — so the gap after a sentence is topped up to
  `sentence_pause_s` by splicing silence into its middle, with 8 ms fades
  on both sides; after a clause only where the model left a quiet gap (a
  comma it ran straight through is one it didn't mean to stop on). With
  this, the reading pace matches the voice casting the owner picked from:
  the ca-ballots trial read at 143 wpm (casting: 144). Each voice's speed
  is measured to that pace (see "Anchors": 144 wpm, 131 in serious mode).
- espeak misreads some written forms on its own: phonemizer cuts a line at
  a "." between digits ("61.3 percent" lost "point three percent" and
  shifted every later word), "$5" comes out "dollar five", "Oct." "ɑːkt".
  `kokoro.spoken_forms` hands espeak a spoken form instead — decimals digit
  by digit ("3.14" -> "3 point 1 4"), money with cents or its scale word
  ("$2.50" -> "2 dollars and 50 cents", "$1.5 million" -> "1 point 5
  million dollars"), ranges ("2-1" -> "2 to 1"), clock times ("10:05" ->
  "10 oh 5"), titles, months and company abbreviations, "U.S.'s" -> "US's";
  words and subtitles keep the original text. A word whose sounds still go
  missing fails the build rather than shifting the timings after it.
  Abbreviations ("Rep.", "Inc.") and initialisms ("U.S.") don't end a
  sentence (no 0.25 s pause) — "U.S." does at the end of a scene, "No."
  when no number follows; a mark inside closing quotes counts, and a
  standalone dash gives the word before it a clause pause.

`tests/test_kokoro.py` checks timings against an energy segmentation of the
audio where one exists — words separated by full stops, plain and spelled
out (a respelling, a number, a title): every edge within ±100 ms (measured
while building this: within 30 ms at speeds 1.0–1.3). Inside connected
speech there is no pause to check an edge against, so it checks
attribution instead: long and short words alternate, and a timing shifted
by one word fails.

**Pronunciation hints** (`script.pronunciations[].say`, a respelling such as
"ess-EYE-lee") are read by the respelling key (`kokoro._RESPELL`: "eye" ->
aɪ, "ay" -> eɪ, "y" -> j, ...) syllable by syllable, the stress on the
capitalized syllable and unstressed "uh" as ə — espeak alone reads "SAY" as
the letters S-A-Y and "nyer" as "nigher". Only the hints' own words are
read this way: `build` passes the adapter the positions of the tokens a
hint put there (`pronunciation.hinted_tokens`), so "US-led" — or the same
word elsewhere in the narration — stays espeak's.

**Spanish.** A voice speaks one language, named by the first letter of its id
(`ef_`, `em_` Spanish; `af_`, `am_` American English), and the adapter reads
in that language; a script in another language fails the build. espeak's `es`
is Castilian. It reads "8,2 %" and dates by itself; `kokoro.spoken_forms_es`
writes out what it misreads: "1.200" (phonemizer cuts the line at a dot between
digits, the rest of the sentence is lost), "EE. UU.", "UE", "PP", "14:30",
"15 €". A Spanish pronunciation hint is plain Spanish text ("Trump" -> "Tramp"),
read by espeak: Spanish spelling already says how a word sounds.

espeak-ng and phonemizer are GPL-3.0: fine for running our own pipeline,
but the image must not be handed to anyone else as is.

## Sound (E2a-3)

`audio.mix` (numpy at 48 kHz, ffmpeg to decode, limit and measure):
- **Music.** `--music-file`, else the catalog: `music/catalog.yaml`'s
  approved track licensed (commercial) for every enabled platform whose
  mood tags include `script.music.mood`, nearest in energy, ties by id
  (`studio.music.select_track`); `--music-track <id>` takes a given catalog
  track (hub `music_pick`). The track's file is
  `$STUDIO_MUSIC_DIR/<audio.key>` and must match the catalog sha256 (track
  audio isn't in git). `--music-file` alone is recorded as license
  "unverified" — demos and tests, not for publishing. No music when
  `script.music.enabled` is false; serious mode follows the script.
- **Mix.** The track is looped or cut to length, faded in (1 s) and out
  (2 s), set `music_bed_db` (−10 dB) under the voice's loudness and ducked
  by `duck_db` (−8 dB) under every phrase. Ducking follows the word timings,
  not a sidechain detector: the timeline already knows when the voice
  speaks, so the music dips 0.12 s *before* a phrase and recovers 0.35 s
  after; gaps under 0.8 s stay ducked so the bed doesn't pump.
  `script.music.cue` is not followed (noted in the package).
- **Transition sounds.** A template transition's `sound` plays at the start
  of the scene it brings in, with the transition, `sfx_db` (−8 dB) under the
  voice's peak; that scene's voice starts after it (the build puts that much
  silence before it), so the sound never covers a word. None in serious
  mode. `nes-desk`'s
  `pixel-wipe` blip is synthesized in code (`scripts/generate_sounds.py`)
  and its license note sits next to it (`<file>.license.txt`, required by
  `studio template validate`).
- **Loudness.** One gain to −14 LUFS (`constants.LOUDNESS_LUFS`), then a
  true-peak limiter: ffmpeg
  `alimiter` run at 4× the sample rate (its sample-peak ceiling then also
  holds between the original samples), latency compensated so nothing
  shifts against the picture. The limiter takes a little loudness off
  peaks, so the gain is raised by what is missing and the pair re-run until
  the result is within 0.2 LU. `loudnorm` isn't used: in linear mode it
  refuses a gain that a peaky voice needs and silently falls back to
  dynamic mode, under target. AAC encoding raises the true peak a little,
  so it is measured on the encoded file; above −1.2 dBTP the ceiling comes
  down by the overshoot and the soundtrack is redone.
- **The YouTube cut.** A video with music longer than 60 s also gets
  `video_no_music.mp4`: the same encoded picture (stream copy) with voice and
  sound effects only, mastered the same way (format.md «Музыка и длина»).
- **Stems.** `stems/voice.flac` is the voice as synthesized and
  `stems/music.flac` the music bed as mixed in (looped, faded, ducked), both
  before the master gain, so nothing clips. They are what `studio validate`
  looks for in the shipped soundtracks; it never takes their levels on
  trust.

`studio music test-track --out <wav>` writes the synthesized 8-bit loop
`studio-build-sample`, `studio-demo` (without `STUDIO_MUSIC_DIR`) and the
tests use as music.

**The demo.** `make studio-demo` builds `tests/fixtures/scripts/demo.json`
(newsroom/trials/2026-10-24-ca-ballots cut to 187 words, S3–S6 with real
people and the pronunciation hints kept) with Kokoro into
`out/studio-demo/` and runs `studio validate`. `make studio-demo
STUDIO_MUSIC_DIR=<folder holding music/tracks/...>` takes the music from
the catalog instead of the test loop. The reel runs about 80 s; on an
Apple-silicon Mac under OrbStack the build takes about 5.5 minutes, nearly
all of it drawing frames (Kokoro reads the 187 words in well under a
minute). A sandbox with fewer or slower cores takes proportionally longer.
`make studio-test` takes about 8 minutes on the same Mac.

## The series episode: 16:9 (owner, 01.12.2026)

The history series («Gaza, historia de un conflicto») is horizontal: episodes
of 6–8 minutes for YouTube, not Shorts. A channel whose `channel.yaml` says
`format.aspect: "16:9"` gets a 16:9 video; `"9:16"` (both news channels) gets
exactly the video it always did — `tests/test_vertical_unchanged.py` holds
the frames and the shipped files of a 9:16 build to fingerprints taken before
this change.

**The frame** (`studio/frame.py`) is chosen by `format.aspect` and nothing
else: 9:16 is 270×480 logical px, 1080×1920 out; 16:9 is 480×270, 1920×1080
out, ×4 nearest-neighbour like 9:16. Any other aspect stops the build before
anything is made: `aspect '4:3' is not a frame the studio draws: it knows 9:16
and 16:9`. The frame travels with the template (`TemplatePackage.frame`:
template.json `aspect`, 9:16 when absent) into drawing, encoding
(`video.encode_video_only`), the cover and the keyframes; a template drawn for
the other frame stops the build before TTS. `studio validate` takes the frame
from the channel's profile: `format` expects 1920x1080 30fps H.264+AAC,
`keyframes_grid` the 480×270 grid (the cover too), `template_valid` a template
of the channel's frame.

**The template** `templates/nes-desk-wide` (480×270, `aspect: "16:9"`) is
nes-desk's studio in the wide frame: the same plain wall and desk
(`scripts/generate_assets.py nes-desk-wide` draws them; license in
`assets/LICENSE.txt`, CC0-1.0 like the transition sounds), the anchor on the
left behind the desk (any anchor: they share the 120×160 canvas, `studio.anchor`
x 24, y 38; the desk's top edge, y 184, hides the sprite from its row 146, where
the arms part from the body), a 16:9 screen on the right (288×162, x 166–454,
y 14–176: a scene picture fits it uncropped), equal margins of about 20 px
between the safe zone's edges, the anchor and the screen. Owner, 02.12.2026,
after episode 1: the layout was not symmetric, the desk caption was too much
text with too much empty room around it, the plates covered the screen, and the
AI line took too much room. So: on a scene shot the source and title plates are
centered across the top (x 73–407, down to y 106 at most); on an anchor shot
they go on the desk under the anchor and the screen (`studio.anchor_plates`,
below); the AI line is in the bottom right corner at 8 px (`plates.ai_label`
`right: 456`, `text_scale: 1`). No
transition sounds (the series has no 8-bit sounds). The last anchor shot's
screen shows the logo without the sources address (`studio.screen.sources_address:
false`): an episode is built outside hub, its sources are listed in its
description, not on the channel's sources page.

**Text twice as large.** A 16:9 frame is 480 logical pixels across a phone
held upright, 9:16 is 270: to read at least as large, text is drawn at twice
the 9:16 size. `text_scale: 2` draws the plates and the sources
address in the 16-px font (padding, line pitch and gaps double too), the
subtitles are
`font_scale` 4 (32 px, 12 characters a line, 2 lines, like 9:16's 12 at 16
px), the cover title `font_scale` 3 (24 px, 17 characters, 3 lines). `studio
template validate` holds a 16:9 template to at least `text_scale` 2 and
subtitle `font_scale` 4 (`FrameFormat.min_text_scale`, `min_subtitle_scale`).
A cue with a word longer than its line now drops one scale at a time, the line
as wide (16:9: 3, 16 characters; then 2, 24; then 1), not straight to the
8-px font; at 9:16's scale 2 that is scale 1, 24 characters, as before.
The AI line is the exception: `plates.ai_label.text_scale` 1, the 9:16 size,
in the corner (owner, 02.12.2026: «Voz IA много места занимает и отвлекает»);
`min_text_scale` holds only the plates.

**Plate text in nes-desk-wide: 20 characters a line, the title (`on_screen_text`)
2 lines, the source (`source_plate`) 2 lines** — not 9:16's 23 and 3 lines
(format.md): at the 16-px font 23 characters need 380 px, wider than the desk's
plate rect (334 px) and the plates' rects. The series' rules take this limit; text that
doesn't fit stops the build before TTS (`build.check_plate_text`), as in 9:16.

**Subtitles off the anchor.** `studio template validate` now also refuses a
`subtitles.rect` over any pixel of any active anchor that the layers in front
(the desk) leave in view (`validate._visible_anchor`), not only over the face.
Both 9:16 templates pass it. nes-desk-wide has no room for subtitles in frame
at all (its desk holds the anchor shot's plates) and says so with
`subtitles.drawn: false`: validate leaves out the rules on drawn subtitles for
it, and `studio build` refuses it for a channel that burns them in, before
anything is made; its `subtitles.style` still cuts the cues of subtitles.srt. Every PNG layer of `studio.layers` must also fit the
template's frame at its place: a 270×480 layer in a 16:9 template is an error.

**Safe zones and the picture style are the frame's own files**:
`channels/<id>/safe_zones.16x9.json` (SMPTE ST 2046-1 safe title area, 90%
of width and height: logical x 24–456, y 14–256; YouTube publishes no safe
zone for an organic horizontal video) and `channels/8bitnews-es/images.16x9.json`
(the channel's style, people and prohibitions word for word; "{frame}" is
"horizontal 16:9", the titles take the top two fifths of the frame, above all its
right two thirds). `FrameFormat.channel_file`
names them; a channel without them fails with the file's path.

**Pictures in 16:9.** With `--images openrouter` a 16:9 template asks for
every scene picture (and a custom cover) in 16:9 and for the screen behind
the anchor in the screen's shape (288×162 is 16:9 too); the vision check is
the same. A reply turned the other way (a 9:16 picture for 16:9) is
unusable and drawn again (`scene_images._near_aspect`); only a 16:9 request
does that: a 9:16 scene takes any picture and center-crops it, as before. Gemini
Flash Image answers 16:9 with 1376×768 (test, 01.12.2026); the engine fits it
to the 480×270 grid like any scene asset.

**Subtitles only as a file** (owner, 01.12.2026): the series channel's
`format.subtitles` is `srt_only`. The studio then draws no subtitle in the
frame and writes `subtitles.srt` as always, cut into cues by the template's
`subtitles.style` like the burned-in ones, for YouTube's caption upload; the
`subtitles_cover_words` check still holds it to the words, `package.notes`
says so, and `template validate` (the `template_valid` check) leaves out its
rules on where and how large subtitles are drawn. `burned_in` (both news
channels; also a profile without the field) is unchanged; any other value
stops the build before anything is made (`frame.burns_subtitles`).

**The anchor shot's plates on the desk** (owner, 02.12.2026). A template
with `studio.anchor_plates` puts an anchor shot's source and title plates in
that rect instead of their own: the same stack (the source above the title),
each plate centered across the rect and the stack centered down it
(`engine.content_plate_boxes`). In nes-desk-wide that is the desk under the
anchor and the screen, x 73–407, y 192–244: a 2-line title, or a line of source
and a line of title. Text still wraps by the plates' own rects (20 characters
a line), so a scene's text reads the same on either shot. An anchor shot whose
plates stack taller than the rect stops the build before TTS
(`build.check_plate_text`); `template validate` keeps the rect in the safe zone,
off the AI line, off the screen and its border, off every anchor pixel in view,
at least as wide as each plate's rect and tall enough for each plate alone at
its `max_lines`. With the rect, the plates' own rects hold only on scene shots,
where there is no anchor, so they are not checked against the anchor's face.
The desk carries nothing else: the series' title and the episode it used to
show (the desk caption, 01.12.2026) were too much text (owner, 02.12.2026).

**Serious mode keeps its colors** where the channel says `format.serious_look:
false` (the series: every epoch has its own visual set, in each scene's
`visual` from `series/<id>/episodes.yaml`, and a whole grey-blue episode reads
as mass-produced). Serious mode then still reads at the serious pace and has
no music and no transition sounds, but the pictures are asked for as in normal
mode (no `serious` line of images.json), snapped to the template's own scene
colors (none in nes-desk-wide: the generator's), and the studio is drawn in
its normal colors; `package.notes` says so. Without the field (both news
channels) serious mode mutes all three, as before (`frame.serious_look`).
nes-desk-wide has no `image_style` of its own for the same reason: the epoch's
look is in the scene.

**The cover** is 1920×1080 PNG, the frame's own ×4 grid: YouTube takes 16:9
thumbnails at least 640 px across, JPG or PNG, up to 50 MB (help page 72431
and `thumbnails.set`, checked 01.12.2026; it recommends 3840×2160, which ×8
would also give).

**Building an episode.** Newsroom passes the series' own channel profile in a
directory of its own, never under the repo's `channels/` (hub would pick it
up): `series/gaza/channels/8bitnews-es/channel.yaml` with `format.aspect:
"16:9"`, `templates: [nes-desk-wide]`, `default_template: nes-desk-wide`,
`subtitles: srt_only`, `serious_look: false` and the episode's `duration_s`
(300–600). The directory under it is named after the channel id, so the studio
side of the channel (`studio/channels/8bitnews-es/`: anchors, font, labels,
the 16:9 safe zones and style) is found:

```sh
STUDIO_IMAGE_BUDGET_USD=6 STUDIO_OPENROUTER_API_KEY=... \
python -m studio build --script episode-1.json --channel 8bitnews-es \
  --channels-dir "$STUDIO_REPO_ROOT/series/gaza/channels" --anchor m1 --images openrouter \
  --out out/episode-1
```

(in Docker: the `make studio-demo` line with these arguments and `-e
STUDIO_IMAGE_BUDGET_USD=6 -e STUDIO_OPENROUTER_API_KEY`).

- **One voice for the whole series:** pass the same `--anchor` to every
  episode (`m1`, voice `em_santa`; `w1` is `ef_dora`, `m7` `em_alex`). Without
  it, `studio build` picks the anchor by a hash of the script
  (`channel_assets.pick_anchor`), so episodes would change voice; with it,
  `package.anchor` is `{"id": "m1", "chosen_by": "argument"}` and the voice
  is that anchor's (`tests/test_frame_wide.py`). No code change was needed.
- **The picture budget:** `STUDIO_IMAGE_BUDGET_USD` (default 2) is read by
  `OpenRouterClient` when the build starts; once that much is spent the next
  paid request fails the build ("image budget exhausted"), cached pictures
  still come free. An episode has 30–40 pictures at about $0.068 each with its
  check (a 16:9 picture and its check cost the same as a 9:16 one), plus
  redraws: set it to 6. `newsroom/tools/video_build.py` hands its container
  the value of its own environment (2 when unset).
- **The script contract** is newsroom's (`newsroom/contracts/script.schema.json`):
  an episode's script names its series (`series: {id, episode}`) and gets up to
  600 s and 48 scenes; without it a script keeps the news limits, 180 s and 14
  scenes, and `studio build` refuses a longer one at its first step.
- **Music:** a video over 60 s with music also gets `video_no_music.mp4`; the
  pilot has none (`music.enabled: false`).

**Time and memory** (measured 01.12.2026: Apple M4 Pro, Docker under OrbStack
with 8 CPUs and 9.8 GB, the studio image, Kokoro voice `em_santa`, pictures
from `--assets`): a 7-minute episode (422 s, 42 scenes, 1,014 words, 12,668
frames) builds in 8 min 40 s; its largest process takes 2.0 GB and the whole
build 2.2 GB at its peak; frames/ holds about 290 MB of PNGs until the build
ends, and the package is 32 MB (video.mp4 19 MB). A 100-s test episode took
about 2.5 min and 1.7 GB. Drawing pictures with `--images` adds the
provider's time. A sandbox with fewer or slower cores takes proportionally
longer: a 7-minute episode can outrun `STUDIO_COMMAND_TIMEOUT_S` (1800 s) of
`newsroom/tools/video_build.py`, so the pilot builds on the Mac.

## Known gaps

- `script.music.cue` is not followed beyond fades and ducking.
- Kokoro reads at most 510 phonemes per pass: a scene is split at sentence
  ends, and one sentence longer than that fails the build.
- The scene-title plate's rect height is fixed by the template (not shrunk
  when the wrapped title only needs one line), so a single-line title can
  leave an empty band under it. Cosmetic; not fixed in this pass.

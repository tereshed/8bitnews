"""series/gaza: the studio profile of an episode, the episode plan, and the rule texts that point at them.
Nothing here is read by hub or by the news schedules: they look only at channels/ (test_nothing_reads_series)."""
import json
import re
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")

ROOT = Path(__file__).resolve().parents[2]
SERIES = ROOT / "series" / "gaza"
PROFILE_PATH = SERIES / "channels" / "8bitnews-es" / "channel.yaml"
PROFILE = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
NEWS = yaml.safe_load((ROOT / "channels" / "8bitnews-es" / "channel.yaml").read_text(encoding="utf-8"))
PLAN = yaml.safe_load((SERIES / "episodes.yaml").read_text(encoding="utf-8"))
EPISODES = {e["n"]: e for e in PLAN["episodes"]}
# Owner, 01.12.2026: comments off under the episodes on 1947–1949 and the Nakba, the Gaza wars of 2007–2023,
# 7 October and the war, the courts, truces and now — and under their Shorts.
COMMENTS_OFF = {4, 12, 13, 14, 15}


def test_profile_is_a_valid_channel_profile():
    schema = json.loads((ROOT / "channels" / "channel.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(PROFILE)
    assert PROFILE["id"] == PROFILE_PATH.parent.name == "8bitnews-es"  # studio loads it by --channel


def test_profile_is_the_wide_episode_format_studio_expects():
    fmt = PROFILE["format"]
    assert fmt["aspect"] == "16:9"
    assert fmt["templates"] == ["nes-desk-wide"] and fmt["default_template"] == "nes-desk-wide"
    assert fmt["duration_s"] == {"min": 300, "max": 600}
    assert (PROFILE_PATH.parent / fmt["description"]).resolve() == (SERIES / "rules.md").resolve()
    assert PROFILE["schedule"] == {"runs": [], "publish_slots": []}
    assert PROFILE["moderation"]["approval_required"] is True
    assert PROFILE["experiments"]["enabled"] is False


def test_profile_keeps_the_news_channel_language_voice_and_serious_pace():
    for key in ("country", "language", "timezone", "sources", "policy"):
        assert PROFILE[key] == NEWS[key], key
    assert PROFILE["format"]["voice"] == NEWS["format"]["voice"]
    words = PROFILE["format"]["words"]
    assert words["rate"] == words["serious_rate"] == NEWS["format"]["words"]["serious_rate"]
    assert words["serious_seconds_per_word"] == NEWS["format"]["words"]["serious_seconds_per_word"]
    # Episodes are about 6–8 minutes (duration_s 370–480): the minimum fits the shortest budget.
    assert words["serious_min"] <= 370 * words["serious_rate"]
    assert 480 <= PROFILE["format"]["duration_s"]["max"]


def test_nothing_reads_series():
    sys.path.insert(0, str(ROOT / "newsroom"))
    import automation  # noqa: E402

    assert isinstance(automation.schedules(ROOT), list)  # the news schedules still load (all channels currently paused)
    for path in [ROOT / "newsroom" / "automation.py", ROOT / "internal" / "profilesync" / "sync.go",
                 ROOT / "internal" / "profile" / "profile.go"]:
        assert "series" not in path.read_text(encoding="utf-8"), path


def test_plan_has_15_episodes_in_order():
    assert [e["n"] for e in PLAN["episodes"]] == list(range(1, 16))
    assert PLAN["pilot"] == [1, 2]
    for e in PLAN["episodes"]:
        assert e["title"] and e["visual_set"] and e["background"], e["n"]
        assert 2 <= len(e["contested"]) <= 3, e["n"]
        assert e["epoch"]["to"] is None or str(e["epoch"]["from"]) < str(e["epoch"]["to"]), e["n"]


def test_comments_follow_the_owners_rule():
    assert all(e["comments"] in ("on", "off") for e in EPISODES.values())  # quoted: bare on/off are YAML booleans
    assert {n for n, e in EPISODES.items() if e["comments"] == "off"} == COMMENTS_OFF


def test_sides_take_turns_going_first():
    sides = [EPISODES[n]["first_side"] for n in sorted(EPISODES)]
    assert set(sides) == {"israeli", "palestinian"}
    assert all(a != b for a, b in zip(sides, sides[1:]))


@pytest.mark.parametrize("n", [1, 2])
def test_pilot_briefs_have_checked_sources_from_both_sides(n):
    brief = EPISODES[n]["brief"]
    assert 2 <= len(brief["chapters"]) <= 3
    sources = brief["sources"]
    sides = {s["side"] for s in sources}
    assert {"israeli", "palestinian"} <= sides
    for s in sources:
        assert re.match(r"^https?://", s["url"]) and "wikipedia.org" not in s["url"], s["url"]
        assert s["check"] == "ok" or s["check"].startswith("archived https://web.archive.org/"), s["url"]
        assert s["confirmed_by"].strip(), s["url"]
        assert set(s["claims"]) <= set(brief["claims"]), s["url"]


@pytest.mark.parametrize("n", [1, 2])
def test_every_chapter_has_a_source_from_each_side(n):
    """rules.md, «Источники»: each chapter rests on at least one Israeli-view and one Palestinian-view source."""
    brief = EPISODES[n]["brief"]
    for chapter in brief["chapters"]:
        sides = {s["side"] for s in brief["sources"] if set(s["claims"]) & set(chapter["claims"])}
        assert {"israeli", "palestinian"} <= sides, chapter["title"]


@pytest.mark.parametrize("n", [1, 2])
def test_the_palestinian_side_is_not_one_publisher(n):
    """palquest.org and palestine-studies.org are both the Institute for Palestine Studies."""
    ips = ("palquest.org", "palestine-studies.org")
    others = [s["url"] for s in EPISODES[n]["brief"]["sources"]
              if s["side"] == "palestinian" and not any(d in s["url"] for d in ips)]
    assert others, n


def test_the_ceirpp_study_is_not_neutral():
    for e in PLAN["episodes"]:
        for s in (e.get("brief") or {}).get("sources", []):
            if "CEIRPP" in s["outlet"] or "origins-and-evolution" in s["url"]:
                assert s["side"] == "palestinian", s["url"]


def test_rule_texts_point_at_the_series_files():
    rules = (SERIES / "rules.md").read_text(encoding="utf-8")
    for path in ("series/gaza/episodes.yaml", "series/gaza/channels/8bitnews-es/channel.yaml",
                 "series/gaza/upload-checklist.md"):
        assert path in rules and (ROOT / path).exists(), path
    policy = (ROOT / "countries" / "es" / "policy.md").read_text(encoding="utf-8")
    assert "## Исторические серии" in policy and "series/gaza/rules.md" in policy
    for channel_file in ("format.md", "metadata.md"):
        assert "series/gaza/rules.md" in (ROOT / "channels" / "8bitnews-es" / channel_file).read_text(encoding="utf-8")


def test_metadata_pointer_leaves_hubs_youtube_template_alone():
    """hub takes the YouTube template from the first code block after a `## ` heading naming the platform
    (internal/publish/templates.go). The series pointer sits before the first heading and has no code block."""
    md = (ROOT / "channels" / "8bitnews-es" / "metadata.md").read_text(encoding="utf-8")
    head, _, rest = md.partition("\n## ")
    assert "series/gaza" in head and "```" not in head
    headings = re.findall(r"^## (.*)$", "## " + rest, re.M)
    assert not any("series" in h.lower() or "serie" in h.lower() for h in headings)
    youtube = rest[rest.index("YouTube Shorts"):]
    block = youtube.split("```")[1]
    assert block.lstrip().startswith("{summary}") and "{sources_block}" in block and "{sources_page_url}" in block

"""The script contract after the history-series change: news scripts keep their limits, an episode gets 600 s and
48 scenes, and the committed contracts are exactly what newsroom/gen_contracts.py writes."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "newsroom" / "contracts"
SCHEMA = json.loads((CONTRACTS / "script.schema.json").read_text(encoding="utf-8"))
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)
DEMO = json.loads((ROOT / "studio" / "tests" / "fixtures" / "scripts" / "demo.json").read_text(encoding="utf-8"))
# Scripts written to the current contract. newsroom/trials/2026-10-24-ca-ballots/script.json predates it.
NEWS_SCRIPTS = [
    "newsroom/trials/2026-10-24-ca-ballots/script_team.json",
    "newsroom/trials/2026-10-26-ninth-circuit/script.json",
    "newsroom/trials/2026-10-29-hutchinson-no-bill/script.json",
    "studio/tests/fixtures/scripts/demo.json",
    "studio/tests/fixtures/scripts/short.json",
]


def generator():
    spec = importlib.util.spec_from_file_location("gen_contracts", ROOT / "newsroom" / "gen_contracts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # builds the schemas; writes files only when run as a script
    return module


def errors(script: dict) -> list[str]:
    return [e.message for e in VALIDATOR.iter_errors(script)]


def scene_limit(script: dict) -> list[int]:
    """The maxItems limits on `scenes` that the script breaks (the top one, or the one for news lengths)."""
    return sorted({e.validator_value for e in VALIDATOR.iter_errors(script)
                   if e.validator == "maxItems" and list(e.path) == ["scenes"]})


def script_with(scenes: int, duration_s: int) -> dict:
    """The demo news script stretched to `scenes` scenes: the first keeps the hook, the rest repeat a story scene."""
    script = copy.deepcopy(DEMO)
    body = [s for s in DEMO["scenes"] if "hook" not in s["blocks"]]
    out = [copy.deepcopy(DEMO["scenes"][0])]
    while len(out) < scenes:
        out.append(copy.deepcopy(body[(len(out) - 1) % len(body)]))
    for i, scene in enumerate(out, 1):
        scene["id"] = f"S{i}"
        scene["duration_s"] = duration_s / scenes
    script["scenes"], script["duration_s"] = out, duration_s
    script["word_count"] = sum(s["word_count"] for s in out)
    script["cover"]["frame"] = "S2"
    return script


def test_committed_contracts_are_what_the_generator_writes():
    gen = generator()
    for name, schema in gen.schemas.items():
        assert (CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8") == gen.render(schema), name


def test_research_can_own_a_fix():
    """Legal sends dossier fixes to Research (PR #65); the generator must not drop it again."""
    for name in ("law_report", "platform_report", "legal_review"):
        schema = json.loads((CONTRACTS / f"{name}.schema.json").read_text(encoding="utf-8"))
        assert "research" in schema["$defs"]["risk_issue"]["properties"]["fix_owner"]["enum"], name
    stage = json.loads((CONTRACTS / "stage_report.schema.json").read_text(encoding="utf-8"))
    assert "research" in stage["properties"]["fix_owners"]["propertyNames"]["enum"]


@pytest.mark.parametrize("path", NEWS_SCRIPTS)
def test_news_scripts_still_pass(path):
    assert errors(json.loads((ROOT / path).read_text(encoding="utf-8"))) == []


def test_an_episode_of_600_s_and_48_scenes_passes():
    assert errors(script_with(48, 600)) == []


def test_49_scenes_fail():
    assert scene_limit(script_with(49, 600)) == [48]


def test_over_600_s_fails():
    assert errors(script_with(40, 601))


@pytest.mark.parametrize("duration_s", [60, 180])
def test_a_news_length_script_keeps_the_14_scene_limit(duration_s):
    assert errors(script_with(14, duration_s)) == []
    assert scene_limit(script_with(15, duration_s)) == [14]


def test_past_180_s_more_than_14_scenes_pass():
    assert errors(script_with(15, 181)) == []


def test_news_channels_keep_their_length():
    """The contract allows 600 s, but studio and Script hold each channel to its channel.yaml range."""
    yaml = pytest.importorskip("yaml")
    for channel in ("8bitnews-es", "8bitnews-us"):
        profile = yaml.safe_load((ROOT / "channels" / channel / "channel.yaml").read_text(encoding="utf-8"))
        assert profile["format"]["duration_s"]["max"] <= 180, channel

"""newsroom/tools/series_brief.py: story_brief of a series episode built from series/<id>/episodes.yaml."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
pytest.importorskip("jsonschema")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "newsroom" / "tools"))
import series_brief  # noqa: E402

SERIES = ROOT / "series" / "gaza"
PLAN = yaml.safe_load((SERIES / "episodes.yaml").read_text(encoding="utf-8"))
PILOT = PLAN["pilot"]


@pytest.mark.parametrize("n", PILOT)
def test_pilot_briefs_pass_the_schema(n):
    doc = series_brief.build(SERIES, n)
    assert series_brief.validate(doc) == []
    assert doc["development"]["hub_development_id"] is None
    assert doc["story"]["hub_story_id"] is None
    ep = next(e for e in PLAN["episodes"] if e["n"] == n)
    assert doc["development"]["reported_at"] == f"{ep['epoch']['from']}T00:00:00Z"
    assert doc["why_now"] == f"Episodio {n} de la serie Gaza, historia de un conflicto"
    urls = [s["url"] for s in ep["brief"]["sources"]]
    assert [s["url"] for s in doc["seed_sources"]] == list(dict.fromkeys(urls))


def test_prior_coverage_lists_earlier_episodes_only():
    assert series_brief.build(SERIES, 1)["prior_coverage"] == []
    prior = series_brief.build(SERIES, 2)["prior_coverage"]
    assert len(prior) == 1 and prior[0]["covered"].startswith("Episode 1 ")


def test_primary_sources_keep_their_kind():
    doc = series_brief.build(SERIES, 2)
    kinds = {s["url"]: s["kind"] for s in doc["seed_sources"]}
    ep = next(e for e in PLAN["episodes"] if e["n"] == 2)
    for s in ep["brief"]["sources"]:
        assert kinds[s["url"]] == ("primary" if s["kind"] == "primary" else "other")


def test_episode_without_full_brief_is_refused():
    no_brief = next(e["n"] for e in PLAN["episodes"] if not (e.get("brief") or {}).get("sources"))
    with pytest.raises(series_brief.PlanError, match="no full brief"):
        series_brief.build(SERIES, no_brief)


def test_unknown_episode_is_refused():
    with pytest.raises(series_brief.PlanError, match="not in the plan"):
        series_brief.build(SERIES, 999)


def test_broken_plan_is_refused(tmp_path):
    (tmp_path / "episodes.yaml").write_text("series: x\n", encoding="utf-8")
    with pytest.raises(series_brief.PlanError, match="no `episodes` list"):
        series_brief.build(tmp_path, 1)


def test_missing_plan_exits_2(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "newsroom/tools/series_brief.py"), str(tmp_path), "1"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "can't read" in r.stderr


def test_schema_failure_exits_3(monkeypatch, capsys):
    good = series_brief.build(SERIES, 1)
    monkeypatch.setattr(series_brief, "build", lambda *_: {**good, "seed_sources": []})
    assert series_brief.main([str(SERIES), "1", "--check"]) == 3
    assert "seed_sources" in capsys.readouterr().err


def test_committed_briefs_match_the_plan():
    """The pilot tasks read series/gaza/briefs/epNN.story_brief.json; it must be what the tool makes today."""
    for n in PILOT:
        committed = json.loads((SERIES / "briefs" / f"ep{n:02d}.story_brief.json").read_text(encoding="utf-8"))
        assert committed == series_brief.build(SERIES, n), f"regenerate ep{n:02d}: series_brief.py series/gaza {n}"

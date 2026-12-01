import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "newsroom" / "tools"))
import sources_block as sb  # noqa: E402

ES = (ROOT / "countries" / "es" / "sources.yaml").read_text(encoding="utf-8")


def src(url, outlet, title="", published_at="unknown", kind="press"):
    return {"url": url, "outlet": outlet, "title": title, "published_at": published_at, "kind": kind}


DOSSIER = {
    "channel_id": "8bitnews-es",
    "facts": [
        {"id": "F1", "claim": "x" * 10, "status": "confirmed",
         "primary_source": src("https://avalon.law.yale.edu/20th_century/balfour.asp", "Avalon Project, Yale",
                               "Balfour Declaration 1917", "1917-11-02"),
         "sources": [src("https://elpais.com/a.html?utm_source=x&id=7", "El País", "Un siglo", "2017-11-02T08:00:00Z")]},
        {"id": "F2", "claim": "x" * 10, "status": "confirmed",
         "sources": [src("https://elpais.com/a.html?utm_source=x&id=7", "El País", "Un siglo", "2017-11-02T08:00:00Z"),
                     src("https://www.efe.com/b", "EFE", "Cien años", "2017-11-01")]},
        {"id": "F3", "claim": "x" * 10, "status": "confirmed",
         "sources": [src("https://not-in-the-script.example/c", "Nobody")]},
    ],
    "local_groups": [
        {"id": "L1", "representatives": [{"outlet": "Jewish Virtual Library", "url": "https://jvl.example/p",
                                          "published_at": "unknown"}]},
        {"id": "L2", "representatives": [{"outlet": "Palquest", "url": "https://gone.example/q"}]},
    ],
    "world_clusters": [],
}
SCRIPT = {"scenes": [{"id": "S1", "fact_ids": ["F1", "F2"], "group_ids": ["L1", "L2"]}]}


def test_lines_follow_hub_order_marks_and_dates():
    lines = sb.build(DOSSIER, SCRIPT, ES)
    assert lines == [
        "• Avalon Project, Yale: Balfour Declaration 1917 (2 nov 1917) https://avalon.law.yale.edu/20th_century/balfour.asp",
        "• El País (de pago): Un siglo (2 nov 2017) https://elpais.com/a.html?id=7",
        "• EFE (medio estatal): Cien años (1 nov 2017) https://www.efe.com/b",
        "• Palquest https://gone.example/q",  # no facts, no date: by URL, as hub
        "• Jewish Virtual Library https://jvl.example/p",
    ]


def test_only_what_the_script_refers_to_unless_it_refers_to_nothing():
    assert not any("not-in-the-script" in line for line in sb.build(DOSSIER, SCRIPT, ES))
    assert any("not-in-the-script" in line for line in sb.build(DOSSIER, {"scenes": []}, ES))


def test_a_gone_page_is_linked_by_its_archived_copy_a_blocked_one_is_not():
    copy = "https://web.archive.org/web/20261201000000/https://gone.example/q"
    checked = {"https://gone.example/q": f"archived {copy} (live: dead)",
               "https://jvl.example/p": "archived https://web.archive.org/web/1/https://jvl.example/p (live: bot_protected)"}
    lines = sb.build(DOSSIER, SCRIPT, ES, checked)
    assert f"• Palquest {copy}" in lines
    assert "• Jewish Virtual Library https://jvl.example/p" in lines


def test_a_name_that_already_says_it_gets_no_second_mark():
    dossier = {"facts": [{"id": "F1", "sources": [src("https://www.rtve.es/n", "RTVE (medio estatal)", "T", "2024-05-28")]}]}
    assert sb.build(dossier, None, ES) == ["• RTVE (medio estatal): T (28 may 2024) https://www.rtve.es/n"]


def test_primary_domains_come_from_sources_yaml():
    assert {"boe.es", "lamoncloa.gob.es", "europa.eu"} <= sb.primary_domains(ES)


def run(tmp_path, dossier, script=SCRIPT, *args):
    (tmp_path / "d.json").write_text(dossier if isinstance(dossier, str) else json.dumps(dossier), encoding="utf-8")
    (tmp_path / "s.json").write_text(json.dumps(script), encoding="utf-8")
    return sb.main([str(tmp_path / "d.json"), "--script", str(tmp_path / "s.json"), *args])


def test_unreadable_and_malformed_input_have_their_own_codes(tmp_path):
    assert run(tmp_path, "{not json") == sb.UNREADABLE
    assert run(tmp_path, {"channel_id": "8bitnews-es", "facts": "F1"}) == sb.NOT_A_DOSSIER
    assert run(tmp_path, {"channel_id": "8bitnews-es", "facts": [], "local_groups": [{"representatives": {}}]}) \
        == sb.NOT_A_DOSSIER
    assert run(tmp_path, {"facts": []}) == sb.NOT_A_DOSSIER  # no channel_id and no --country
    assert run(tmp_path, DOSSIER, ["S1"]) == sb.NOT_A_DOSSIER


def test_a_bad_link_stops_the_list(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sb.source_check, "check",
                        lambda url: (False, "bad dead, no archive copy") if "efe.com" in url else (True, "ok"))
    assert run(tmp_path, DOSSIER, SCRIPT, "--check") == sb.BAD_LINK
    out, err = capsys.readouterr()
    assert out == "" and "https://www.efe.com/b" in err


def test_over_budget_falls_back_to_the_short_form_then_stops(tmp_path, capsys):
    full = "\n".join(sb.build(DOSSIER, SCRIPT, ES))
    short = "\n".join(sb.build(DOSSIER, SCRIPT, ES, short=True))
    assert len(short.encode()) < len(full.encode())
    assert run(tmp_path, DOSSIER, SCRIPT, "--budget", str(len(full.encode()))) == sb.OK
    assert capsys.readouterr().out.strip() == full
    assert run(tmp_path, DOSSIER, SCRIPT, "--budget", str(len(full.encode()) - 1)) == sb.OK
    assert capsys.readouterr().out.strip() == short
    assert "Un siglo" not in short and "• El País (de pago) (2 nov 2017) https://elpais.com/a.html?id=7" in short
    assert run(tmp_path, DOSSIER, SCRIPT, "--budget", str(len(short.encode()) - 1)) == sb.OVER_BUDGET
    assert capsys.readouterr().out == ""


def test_angle_brackets_are_replaced_as_hub_does():
    dossier = {"facts": [{"id": "F1", "sources": [src("https://a.example/x", "A <b>", "Title <i>", "2020-01-01")]}]}
    assert sb.build(dossier, None, ES) == ["• A ‹b›: Title ‹i› (1 ene 2020) https://a.example/x"]


def test_links_that_differ_only_by_tracking_are_one_line():
    dossier = {"facts": [
        {"id": "F1", "sources": [src("https://a.example/x?utm_source=t", "A", "T", "2020-01-01")]},
        {"id": "F2", "sources": [src("https://a.example/x", "A", "T", "2020-01-01")]},
    ]}
    assert sb.build(dossier, None, ES) == ["• A: T (1 ene 2020) https://a.example/x"]


def test_newest_first_by_the_instant_not_the_written_hour():
    # 23:00 in New York is 04:00 UTC the next day: later than 02:00 UTC that day.
    dossier = {"facts": [{"id": "F1", "sources": [
        src("https://a.example/utc", "A", "", "2020-01-02T02:00:00Z"),
        src("https://a.example/ny", "B", "", "2020-01-01T23:00:00-05:00"),
        src("https://a.example/old", "C", "", "1917-11-02"),
    ]}]}
    assert [line.split()[-1] for line in sb.build(dossier, None, ES)] == [
        "https://a.example/ny", "https://a.example/utc", "https://a.example/old"]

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

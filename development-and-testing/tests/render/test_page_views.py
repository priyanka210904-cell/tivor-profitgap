"""AT-7.5's other dashboard views (plan 2026-11-27 gap 3.8): besides the opening view, the page is drawn with every
module expanded ("Show the numbers" opened) and with a figure's drawer open, at 1440 and 390, light and dark. Each view
must be drawn, applied, pass the page's own self-test, and show no console error, failed load, sideways scroll, empty
chart or colour pixel; every planted fault fails O5. No browser here: the probe results are made up."""

from __future__ import annotations

from pathlib import Path

from pg.render import pageshot as S


def good(name):
    found = 3 if name == "expanded" else 1
    return {"probe": {"done": True, "errors": [], "failed": [], "scroll_width": 390, "inner_width": 390,
                      "empty_charts": 0, "view": {"name": name, "found": found, "applied": found, "entry": name == "drawer"}},
            "self_test": {"passed": True, "failures": []}, "shot": Path("x.png"), "colour": 0}


def drawn():
    d = S.Drawn()
    d.views_asked = [(w, t, v) for v in S.EXTRA_VIEWS for w in S.WIDTHS for t in S.THEMES]
    for key in d.views_asked:
        d.views[key] = good(key[2])
    return d


def plant(d, key, **kw):
    v = d.views[key]
    for k, val in kw.items():
        if k in v["probe"]:
            v["probe"][k] = val
        else:
            v[k] = val
    return d


KEY = (390, "dark", "expanded")
DRAWER = (1440, "light", "drawer")


def test_every_view_drawn_well_passes() -> None:
    assert S.views_problems(drawn()) == []
    assert set(S.EXTRA_VIEWS) == {"expanded", "drawer"}


def test_a_view_asked_but_not_drawn_fails() -> None:
    d = drawn()
    del d.views[KEY]
    assert S.views_problems(d) == ["390 wide, dark, every module expanded: the page did not finish drawing"]


def test_planted_faults_on_a_view_fail() -> None:
    cases = [
        (dict(errors=["boom"]), "console error: boom"),
        (dict(failed=["/assets/x.js"]), "failed load: /assets/x.js"),
        (dict(scroll_width=430), "sideways scroll (430 wide in 390)"),
        (dict(empty_charts=1), "1 chart(s) drew nothing"),
        (dict(view={"name": "expanded", "found": 3, "applied": 2}), "2 of 3 opened"),
        (dict(view={"name": "open", "found": 0, "applied": 0}), "the view was not applied"),
        (dict(self_test={"passed": False, "failures": [{"rule": "DATA-02"}]}), "self-test failed: DATA-02"),
        (dict(self_test=None), "self-test did not run"),
        (dict(shot=None), "no screenshot was made"),
        (dict(colour=12), "12 colour pixel(s)"),
    ]
    for kw, words in cases:
        fails = S.views_problems(plant(drawn(), KEY, **kw))
        assert len(fails) == 1 and fails[0].startswith("390 wide, dark, every module expanded: ") and words in fails[0], \
            (kw, fails)


def test_a_drawer_that_did_not_open_fails() -> None:
    d = plant(drawn(), DRAWER, view={"name": "drawer", "found": 0, "applied": 0})
    assert S.views_problems(d) == ["1440 wide, light, a figure's drawer open: 0 of 0 opened"]


def test_a_drawer_that_shows_no_provenance_fails() -> None:
    d = plant(drawn(), DRAWER, view={"name": "drawer", "found": 1, "applied": 1, "entry": False})
    assert S.views_problems(d) == ["1440 wide, light, a figure's drawer open: the drawer shows nothing of where the "
                                   "number came from"]


def test_o5_includes_the_other_views() -> None:
    d = plant(drawn(), KEY, colour=5)
    assert any("every module expanded: 5 colour pixel(s)" in f for f in S.o5_problems(d))


def test_nothing_drawn_reports_nothing_here() -> None:
    d = S.Drawn(not_run="no browser")
    d.views_asked = [KEY]
    assert S.views_problems(d) == []


def test_the_probe_applies_the_view_from_the_frame_address() -> None:
    assert "periods();proofs();view();measure();" in S.PROBE and "P.view.entry=" in S.PROBE
    assert "button[aria-expanded=\"false\"]" in S.PROBE and ".pgd-figbtn[data-figure=\"1\"]" in S.PROBE
    assert 'src="/j/%(code)s%(q)s"' in S.FRAME
    assert (S.FRAME % {"code": "J", "w": "390", "h": "900", "q": "?view=drawer"}).count('src="/j/J?view=drawer"') == 1


def test_only_the_named_views_reach_the_page_address() -> None:
    files = {"data.json": b'{"efm_sha256": "x"}', "provenance.json": b"{}", "spec.json": b"{}"}
    import tempfile
    import urllib.request

    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "index.html").write_text('<html><head></head><body><script src="/assets/a.js"></script></body></html>')
        with S._Server(Path(tmp), files) as srv:
            ok = urllib.request.urlopen(f"{srv.base}/frame?w=390&v=drawer&h=900").read().decode()
            other = urllib.request.urlopen(f"{srv.base}/frame?w=390&v=evil&h=900").read().decode()
    assert f'src="/j/{S.CODE}?view=drawer"' in ok
    assert f'src="/j/{S.CODE}"' in other and "evil" not in other

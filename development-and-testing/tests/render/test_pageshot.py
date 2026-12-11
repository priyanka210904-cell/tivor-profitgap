"""pg.render.pageshot without a browser (04 §15 O5, O7; 06 §0.1 colour test): the checks on a drawn page, the colour
count, the local server that answers only the page's own paths, and the honest "not run" when no browser or bundle is
here. The page drawn in a real browser is tested in tests/orchestrator/test_rehearsal_10_to_13.py. Synthetic only."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from pg.render import pageshot as P

KEYS = [(w, t) for w in P.WIDTHS for t in P.THEMES]


def _good(tmp_path) -> P.Drawn:
    d = P.Drawn()
    for k in KEYS:
        d.probe[k] = {"done": True, "errors": [], "failed": [], "scroll_width": k[0], "inner_width": k[0],
                      "charts": 2, "empty_charts": 0, "periods": [{"id": "FY2023", "shown": "FY2023", "errors": 0,
                                                             "self_test": {"passed": True, "rules": []}}]}
        d.self_test[k] = {"passed": True, "failures": []}
        d.shots[k] = tmp_path / f"{k[0]}-{k[1]}.png"
        d.colour_pixels[k] = 0
    return d


def test_a_clean_drawn_page_has_no_o5_or_o7_problem(tmp_path):
    d = _good(tmp_path)
    assert P.o5_problems(d) == [] and P.o7_problems(d) == []


@pytest.mark.parametrize("plant, expect", [
    (lambda p: p.update(scroll_width=481, too_wide=["code.pgd-fp 481"]), "sideways scroll (481 wide in 390): code.pgd-fp"),
    (lambda p: p.update(errors=["TypeError: x is undefined"]), "console error: TypeError"),
    (lambda p: p.update(failed=["http://127.0.0.1/assets/a.js"]), "failed load"),
    (lambda p: p.update(empty_charts=1), "1 chart(s) drew nothing"),
    (lambda p: p.update(periods=[{"id": "FY2022", "shown": "FY2023", "errors": 0}]), "year switch to FY2022"),
    (lambda p: p.update(done=False), "did not finish drawing"),
])
def test_o5_names_each_failure_it_exists_to_catch(tmp_path, plant, expect):
    d = _good(tmp_path)
    plant(d.probe[(390, "dark")])
    fails = P.o5_problems(d)
    assert len(fails) == 1 and fails[0].startswith("390 wide, dark") and expect in fails[0], fails


def test_o5_fails_on_colour_pixels_a_missing_screenshot_and_a_failed_load(tmp_path):
    d = _good(tmp_path)
    d.colour_pixels[(1440, "light")] = 7
    del d.shots[(390, "light")]
    d.failed_loads = ["/v1/other"]
    fails = P.o5_problems(d)
    assert "failed load: /v1/other" in fails
    assert "1440 wide, light: 7 colour pixel(s)" in fails
    assert "390 wide, light: no screenshot was made" in fails


def test_o7_fails_when_the_self_test_failed_or_did_not_run(tmp_path):
    d = _good(tmp_path)
    d.self_test[(1440, "dark")] = {"passed": False, "failures": [{"rule": "DATA-02"}, {"rule": "SELF-12"}]}
    d.self_test[(390, "light")] = None
    fails = P.o7_problems(d)
    assert "1440 wide, dark: the page's self-test failed: DATA-02, SELF-12" in fails
    assert "390 wide, light: the page's self-test did not run" in fails and len(fails) == 2


def test_ui_d04_o7_fails_a_view_of_the_year_switch_that_fails_its_self_test(tmp_path):
    """06 UI-D04 (R-091): every view of the year switch renders and passes the self-test, not only the first one."""
    d = _good(tmp_path)
    d.probe[(390, "dark")]["periods"] = [
        {"id": "FY2023", "shown": "FY2023", "errors": 0, "self_test": {"passed": True, "rules": []}},
        {"id": "FY2022", "shown": "FY2022", "errors": 0, "self_test": {"passed": False, "rules": ["SELF-12", "DATA-02"]}},
        {"id": "ALL", "shown": "ALL", "errors": 0, "self_test": None},
        {"id": "FY2021", "shown": "FY2021", "errors": 0}]
    fails = P.o7_problems(d)
    assert "390 wide, dark: the view of FY2022 failed the page's self-test: DATA-02, SELF-12" in fails
    assert "390 wide, dark: the page's self-test did not run on the view of ALL" in fails
    assert "390 wide, dark: the page's self-test did not run on the view of FY2021" in fails and len(fails) == 3


def test_ui_d04_the_probe_runs_the_self_test_after_each_switch():
    assert "PG.checkView()" in P.PROBE and "self_test:" in P.PROBE


def test_chromium_running_over_its_time_is_recorded_and_fails_o5(tmp_path, monkeypatch):
    """A hung page or browser never raises out of draw(): that view did not finish drawing, and O5 says why."""
    import subprocess

    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "index.html").write_text('<html><head></head><script src="/assets/a.js"></script></html>',
                                              encoding="utf-8")
    monkeypatch.setattr(P, "why_not", lambda: None)
    monkeypatch.setattr(P, "chromium", lambda: "chromium")
    monkeypatch.setattr(P, "bundle_dir", lambda: tmp_path / "b")
    monkeypatch.setenv("PG_CHROMIUM_TIMEOUT_S", "15")

    def hung(*a, **k):
        raise subprocess.TimeoutExpired(a[0], k.get("timeout"))

    monkeypatch.setattr(P.subprocess, "run", hung)
    files = {"data.json": b'{"efm_sha256": "ab"}', "provenance.json": b"{}", "spec.json": b"{}"}
    d = P.draw(files, tmp_path / "out", views=[(390, "light")])
    assert d.not_run is None and d.probe[(390, "light")]["late"] == "Chromium ran over 15 s"
    fails = P.o5_problems(d)
    assert "390 wide, light: the page did not finish drawing (Chromium ran over 15 s)" in fails


def test_no_browser_draws_nothing_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setenv("PG_CHROMIUM", str(tmp_path / "no-such-browser"))
    d = P.draw({}, tmp_path / "out")
    assert d.not_run and "headless browser" in d.not_run and not d.shots
    assert P.o5_problems(d) == [] and P.o7_problems(d) == []              # not run is never a pass: the caller waits


def test_sources_are_not_a_bundle(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text('<script type="module" src="/src/main.ts"></script>', encoding="utf-8")
    monkeypatch.setenv("DASHBOARD_BUNDLE_DIR", str(tmp_path))
    assert P.bundle_dir() is None
    (tmp_path / "index.html").write_text('<script type="module" src="/assets/index-a.js"></script>', encoding="utf-8")
    assert P.bundle_dir() == tmp_path


def test_colour_pixels_counts_only_pixels_above_the_chroma_limit(tmp_path):
    from PIL import Image

    im = Image.new("RGB", (10, 10), (128, 128, 128))
    im.putpixel((1, 1), (130, 128, 128))                                  # chroma 2: grey enough (06 §0.1)
    im.putpixel((2, 2), (131, 128, 128))                                  # chroma 3: a colour pixel
    im.putpixel((3, 3), (200, 0, 0))
    im.save(tmp_path / "a.png")
    assert P.colour_pixels(tmp_path / "a.png") == 2


def test_the_server_answers_only_the_pages_own_paths_and_records_the_rest(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a.js").write_text("1", encoding="utf-8")
    (tmp_path / "index.html").write_text('<html><head></head><body><script src="/assets/a.js"></script></body></html>',
                                         encoding="utf-8")
    (tmp_path.parent / "secret.txt").write_text("no", encoding="utf-8")
    files = {"data.json": b'{"efm_sha256": "ab"}', "provenance.json": b"{}", "spec.json": b"{}"}
    with P._Server(tmp_path, files) as srv:
        def get(path):
            try:
                with urllib.request.urlopen(srv.base + path, timeout=5) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, b""
        status, page = get(f"/j/{P.CODE}")
        assert status == 200 and b"tivorProbe" in page                     # the probe is in the served copy only
        assert b"tivorProbe" not in (tmp_path / "index.html").read_bytes()
        assert get(f"/v1/dashboards/{P.CODE}/data.json") == (200, files["data.json"])
        manifest = json.loads(get(f"/v1/dashboards/{P.CODE}")[1])
        assert manifest["job_code"] == P.CODE and set(manifest["files"]) == set(P.FILES)
        assert get("/assets/a.js") == (200, b"1")
        assert get("/assets/../../secret.txt")[0] == 404
        assert get("/v1/dashboards/OTHER/data.json")[0] == 404
        assert get(f"/frame?w=390&h=900")[0] == 200
    assert "/v1/dashboards/OTHER/data.json" in srv.failed


# --- DTP-35: packs look different (09 §11; perceptual hash of the hero card) ----------------------------------------

def _shot(tmp_path, name: str, stripes: int, w: int = 400, h: int = 300):
    """A made-up screenshot: the header band (top 100 px) and the hero card (below) striped `stripes` ways (vertical
    stripes: a difference hash reads left-to-right changes)."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    for i in range(stripes):
        x = (i * w) // stripes
        d.rectangle([x, 0, x + w // (2 * stripes), 99], fill="black")
        d.rectangle([x, 100, x + w // (3 * stripes), h - 1], fill="black")
    path = tmp_path / f"{name}.png"
    im.save(path)
    return path


RECTS = {"hero": [0, 100, 400, 200]}


def test_dtp35_the_probe_records_where_the_hero_is():
    assert "P.rects={hero:box('.pgd-mod--hero')}" in P.PROBE


def test_dtp35_hashes_of_two_different_looks_are_far_apart(tmp_path):
    a = P.card_hashes(_shot(tmp_path, "a", 2), RECTS)
    b = P.card_hashes(_shot(tmp_path, "b", 7), RECTS)
    assert set(a) == {"hero"} and all(isinstance(v, int) for v in a.values())
    assert P.dtp35_problems({"pack_a": a, "pack_b": b}) == []


def test_dtp35_two_packs_that_look_alike_fail(tmp_path):
    a = P.card_hashes(_shot(tmp_path, "a", 3), RECTS)
    b = P.card_hashes(_shot(tmp_path, "b", 3), RECTS)
    fails = P.dtp35_problems({"pack_a": a, "pack_b": b})
    assert fails == [f"pack_a and pack_b: the hero card differs by 0 of 64 bits (at least {P.DTP35_MIN_BITS})"]


def test_dtp35_a_card_not_found_or_outside_the_screenshot_fails(tmp_path):
    shot = _shot(tmp_path, "a", 2)
    got = P.card_hashes(shot, {"hero": None})
    assert got["hero"] is None
    assert P.card_hashes(shot, {"hero": [0, 0, 0, 0]}) == {"hero": None}
    assert P.card_hashes(shot, {"hero": [0, 250, 400, 100]}) == {"hero": None}          # outside the screenshot
    fails = P.dtp35_problems({"pack_a": got, "pack_b": P.card_hashes(_shot(tmp_path, "b", 7), RECTS)})
    assert fails == ["pack_a: the hero card was not found on the drawn page, so DTP-35 cannot be checked"]


def test_the_probe_is_valid_javascript(tmp_path):
    """A probe that does not parse never runs, and every view then reads as "self-test did not run" (a quoting slip in
    the probe's selectors did exactly that). Checked here with Node's parser, without a browser."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is not on this machine: runs in CI or Codespaces")
    body = P.PROBE.strip()
    assert body.startswith("<script>") and body.endswith("</script>")
    js = tmp_path / "probe.js"
    js.write_text(body.removeprefix("<script>").removesuffix("</script>"), encoding="utf-8")
    run = subprocess.run([node, "--check", str(js)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr

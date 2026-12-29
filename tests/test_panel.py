"""Röktest av panelen: laddar dashboard/index.html med en data.json från testkedjan i alla åtta teman (ett per bot).
Failar på JavaScript-fel och på att något av det viktigaste saknas. Skärmdumpar hamnar i tests/screenshots/.
Kräver Playwright och Chrome (finns på GitHub Actions ubuntu-latest). Hoppas annars över."""
import functools
import http.server
import json
import threading
from datetime import datetime
from pathlib import Path

import pytest

import report
import tick
from bot import bots as B, config as C, ledger as L

sync_api = pytest.importorskip("playwright.sync_api")
SHOTS = Path(__file__).parent / "screenshots"
SKINS = ["terminal", "pixel", "skarp", "klot", "rose", "valv", "puls", "skugga"]
BOT_OF = {"terminal": "Termy", "pixel": "Nettan", "skarp": "Monty", "klot": "Tessa", "rose": "Trendy", "valv": "Indy", "puls": "Momo", "skugga": "Skuggan"}
REAL = {"skarp", "puls"}                           # botarna med riktigt konto: egen sektion, aldrig i den publika panelen


@pytest.fixture
def site(offline, tmp_path, monkeypatch):
    offline["BOL.ST"] = 480.0
    L.add_order("BOL.ST", "KÖP", 5, "test")
    with B.use("fri"):                            # Nettan äger något annat och har egna repliker och tankar
        L.add_order("ABB.ST", "KÖP", 3, "[övrigt] fri")
        (C.bot_dir() / "bot.json").write_text(json.dumps({"written": "2099-01-01T09:00:00+01:00", "next_check": "2099-01-01T12:45:00+01:00",
                                                          "lines": [{"text": "Nettan egen replik."}]}), encoding="utf-8")
        (C.bot_dir() / "talk.json").write_text(json.dumps({"thoughts": {"written": datetime.now().astimezone().isoformat(),
            "considered": "Nettan övervägde AVGO", "rejected": "inget", "wish": "SPYM"}, "questions": []}), encoding="utf-8")
    tick.main(force=True)
    (C.DATA / "bot.json").write_text(json.dumps({
        "written": "2099-01-01T09:00:00+01:00", "next_check": "2099-01-01T12:45:00+01:00",
        "lines": [{"text": "Värde 10 000 kr, månaden +0 kr."}, {"text": "Plan: behåller BOL."},
                  {"text": "Krabbmarknad i kassan.|crab"}]}), encoding="utf-8")
    (C.DATA / "tips.json").write_text(json.dumps({"written": datetime.now().astimezone().isoformat(), "tips": [
        {"title": f"Tips {i}", "why": "Därför är det här värt att läsa, med en lite längre förklaring.", "url": f"https://example.com/{i}",
         "site": "example.com"} for i in range(5)] + [
        {"title": "Farlig länk", "why": "ska aldrig ritas", "url": "javascript:alert(1)", "site": "x"}]}), encoding="utf-8")
    now = datetime.now().astimezone().isoformat()
    (C.DATA / "talk.json").write_text(json.dumps({
        "thoughts": {"written": now, "considered": "NVDA på ryktet om statlig ägarandel", "rejected": "SKF: insynsköp utan kursstöd",
                     "wish": "Optionsflöde i USA <b>fet</b>"},
        "questions": [{"id": 1, "asked": now, "q": "Varför behöll du BOL?", "a": "Kopparn håller och stoppet ligger kvar.", "answered": now},
                      {"id": 2, "asked": now, "q": "Vilken funktion vill du ha härnäst?"}]}), encoding="utf-8")
    report.main()
    from conftest import allow_local_network
    allow_local_network(monkeypatch)              # servern och webbläsaren, efter att all data byggts offline
    root = tmp_path / "site"
    root.mkdir()
    # artefaktplattformen lägger till charset, så det gör vi också
    (root / "index.html").write_text('<meta charset="utf-8">' + (C.ROOT / "dashboard/index.html").read_text(encoding="utf-8"),
                                     encoding="utf-8")
    d = json.loads((C.DASHBOARD / "data-live.json").read_text(encoding="utf-8"))     # hela bilden, som i den privata panelen
    d["calendar"] = [{"ts": "2099-01-07 20:00", "label": "Fed räntebesked", "tier": 1, "last": 3.88},
                     {"ts": "2099-01-08 14:30", "label": "USA <i>KPI</i>", "tier": 2, "last": None}]
    d["macro"] = {f"M{i}": {"name": f"Makro nummer {i}", "last": 100.0 + i, "chg": 0.01 * (i - 5)} for i in range(11)}
    for i, bot in enumerate(d["bots"]):           # några dagar per bot, så att jämförelsegrafen ritas
        bot["series"] = [{"d": f"2099-01-0{k + 1}", "eq": bot["start_cash"] * (1 + (i - 2) * 0.008 * k)} for k in range(4)]
    d["bots"][1]["lines"] = ["Nettan <b>fet</b> replik", "Plan: ingen affär."]
    (root / "data.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    (root / "favicon.ico").write_bytes(b"")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except Exception:
            try:
                b = p.chromium.launch()
            except Exception as ex:
                pytest.skip(f"ingen Chrome för Playwright: {ex}")
        yield b
        b.close()


@pytest.mark.parametrize("skin", SKINS)
def test_panelen_laddar_utan_fel(site, browser, skin):
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and "fonts.g" not in m.text and errors.append(m.text))
    page.add_init_script(f"localStorage.setItem('yolobot-skin', '{skin}')")
    page.goto(site)
    page.wait_for_function("document.querySelector('#stats .stat') !== null", timeout=10_000)
    page.wait_for_timeout(500)
    assert page.evaluate("document.documentElement.dataset.skin") == skin
    assert " kr" in page.inner_text("#stats .stat .v")                 # portföljvärdet syns
    pos = page.inner_text("#f-stats #positions")
    if skin != "terminal":                                           # de andra temana visar sin egen bot
        assert f"Visar {BOT_OF[skin]}" in page.inner_text("#chips") and "BOL" not in pos
        assert page.locator(f'#league-cards .show[aria-pressed="true"]').inner_text().endswith(f"{BOT_OF[skin]}s portfölj och tankar")
    if skin == "pixel":
        assert "ABB" in pos
        assert ["Nettan egen replik.", None] in page.evaluate("ai.lines.map(l => [l.text, l.fx || null])")
        assert "Nettan övervägde AVGO" in page.inner_text("#talk") and "NVDA" not in page.inner_text("#talk")
    if skin == "terminal":
        assert "BOL" in page.inner_text("#f-stats #positions")           # innehav och väntande order ligger i Läget
        assert page.locator("#f-stats #pending").is_visible() and page.locator("#f-positions, #f-pending").count() == 0
        texts = page.evaluate("ai.lines.map(l => [l.text, l.fx])")
        assert ["Krabbmarknad i kassan. 🦀", "crab"] in texts               # effekten tolkas, syns inte som text
        assert page.inner_text("#moodtag").strip()
        tips = page.locator("#tips-list a")
        assert tips.count() == 5 and "Farlig" not in page.inner_text("#tips")     # bara http(s)-länkar ritas
        assert tips.first.get_attribute("href") == "https://example.com/0" and "noopener" in tips.first.get_attribute("rel")
        assert page.evaluate("(e => e.scrollHeight > e.clientHeight)(document.getElementById('tips-list'))")   # listan rullar
        cal = page.inner_text("#earnings")
        assert "Fed räntebesked" in cal and "20:00" in cal and "tungt besked" in cal and "USA <i>KPI</i>" in cal
        rev = page.text_content("#review")                                # BOL köptes i fixturen: en öppen aktieposition
        assert "Alla" in rev and "Verktyg: aktie" in rev and "Skäl: övrigt" in rev
        talk = page.inner_text("#talk")
        assert "NVDA på ryktet" in talk and "Optionsflöde i USA <b>fet</b>" in talk      # text, aldrig HTML
        qa = page.locator("#talk .qa")
        assert qa.count() == 2 and "väntar på nästa runda" in qa.nth(0).inner_text()     # nyaste frågan först, obesvarad
        assert "Kopparn håller" in qa.nth(1).inner_text() and page.locator("#talk .qa.open").count() == 1
    if skin in REAL:
        assert "riktigt konto" in page.inner_text("#chips")
    if skin == "puls":
        assert "regel med LLM-veto" in page.inner_text("#chips")
    lg = page.inner_text("#league")
    assert all(n in lg for n in BOT_OF.values())
    # två sektioner: papperportföljerna först, sedan botarna med riktigt konto
    assert page.locator("#league h3.lg-h").all_inner_texts() == page.locator("#league-cards h3.lg-h").all_inner_texts()
    assert [t.upper() for t in page.locator("#league h3.lg-h").all_inner_texts()] == ["PAPPERSTRADING", "RIKTIG HANDEL"]
    cards = lambda n: page.locator("#league-cards .league-cards").nth(n).locator(".lg-card header b").all_inner_texts()
    assert cards(0) == ["Termy", "Nettan", "Tessa", "Skuggan", "Trendy", "Indy"] and cards(1) == ["Monty", "Momo"]
    assert "REGEL + LLM" in page.locator("#league-cards .league-cards").nth(1).inner_text().upper()
    groups = page.evaluate("[...document.querySelectorAll('#pick .pickgrp')].map(g => [g.querySelector('.pick-h').textContent, [...g.querySelectorAll('button')].map(b => b.textContent)])")
    assert groups == [["Papperstrading", ["Termy", "Nettan", "Tessa", "Skuggan", "Trendy", "Indy"]], ["Riktig handel", ["Monty", "Momo"]]]
    assert page.locator("#league-chart svg path").count() == 8
    assert "%" in page.inner_text("#league-chart") and "10 000" not in page.inner_text("#league-chart")   # procent: startkapitalet skiljer
    assert "Nettan <b>fet</b> replik" in page.inner_text("#league-cards")              # text, aldrig HTML
    SHOTS.mkdir(exist_ok=True)
    page.locator("#f-league").screenshot(path=str(SHOTS / f"botligan-{skin}.png"))
    assert page.locator("#pfmini").count() == 0                      # portföljraderna i pratbubblan är borttagna
    page.locator("#f-bot").screenshot(path=str(SHOTS / f"bot-{skin}.png"))
    page.locator("#f-stats").screenshot(path=str(SHOTS / f"laget-{skin}.png"))
    page.screenshot(path=str(SHOTS / f"panel-{skin}.png"), full_page=True)
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("gen_min_ago, stuck", [(0, False), (90, True)])
def test_boten_fastnar_inte_i_kollar_marknaden(site, browser, gen_min_ago, stuck):
    """Passerad "nästa koll": boten väntar bara om datan är äldre än kollen. Byggdes datan efteråt kom inga nya repliker."""
    from datetime import timedelta
    now = datetime.now().astimezone()
    iso = lambda m: (now - timedelta(minutes=m)).isoformat()

    def patch(route):
        d = route.fetch().json()
        d["generated_at"] = iso(gen_min_ago)
        d["views"]["fri"]["bot"] = {"written": iso(120), "next_check": iso(60), "lines": [{"text": "Nettan gamla replik."}]}
        route.fulfill(json=d)
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.route("**/data.json", patch)
    page.add_init_script("localStorage.setItem('yolobot-skin', 'pixel')")
    page.goto(site)
    page.wait_for_function("document.querySelector('#stats .stat') !== null", timeout=10_000)
    page.wait_for_timeout(1500)
    assert page.evaluate("thinking") is stuck
    assert ("Kollar marknaden" in page.inner_text("#meme")) is stuck
    assert ("Skrivet av boten" in page.inner_text("#next")) is not stuck
    assert page.evaluate("ai.lines[0].text") == "Nettan gamla replik."
    page.close()


@pytest.mark.parametrize("width, runs", [(700, True), (2400, False)])
def test_makroraden_ar_en_rad_och_rullar_nar_den_inte_far_plats(site, browser, width, runs):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(site)
    page.wait_for_function("document.querySelector('#macro .m') !== null", timeout=10_000)
    page.wait_for_timeout(300)
    assert page.evaluate("document.getElementById('macro').classList.contains('run')") is runs
    assert page.evaluate("document.querySelectorAll('#macro .track').length") == (2 if runs else 1)
    assert page.evaluate("document.getElementById('macro').offsetHeight") < 70         # aldrig mer än en rad
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")         # sidan får ingen sidscroll
    page.locator("#f-macro").screenshot(path=str(SHOTS / f"makro-{width}.png"))
    page.close()


def test_heta_tips_och_vyer_falls_ihop_till_rubrikrutan(site, browser):
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.goto(site)
    page.wait_for_function("document.querySelector('#tips-list a') !== null", timeout=10_000)
    assert page.locator("#tips-list").is_visible()
    page.click("#tips > summary h3")
    assert not page.locator("#tips-list").is_visible() and page.locator("#tips > summary").is_visible()
    assert "HETA TIPS" in page.inner_text("#tips > summary").upper()
    page.click("#f-macro > summary h2")
    assert not page.locator("#macro").is_visible()
    assert page.evaluate("document.getElementById('f-macro').offsetHeight") < 45          # bara rubrikrutan syns
    page.wait_for_timeout(200)                                                             # toggle-händelsen sparar valet
    page.reload()                                                                          # valet sparas i webbläsaren
    page.wait_for_function("document.querySelector('#tips-list a') !== null", timeout=10_000)
    assert not page.locator("#tips-list").is_visible() and not page.locator("#macro").is_visible()
    page.close()


FEATURES_MD = """# Feature requests

Intro.

## Klart
- **Maskot**: finns.

## Idéer
**Flöden (gratis)**
- **[H lätt] Optionsflöde:** put/call-kvot.
- **[H svår] Riktiga kurser** för certifikat.
- **[M lätt] Kluster:** flera köper.
- **[L svår] Flygdata** kostar.
- **[M] Gammal punkt** utan insats.

## Vision
Text om framtiden.
"""


def test_onskelistan_sorteras_i_fyra_rutor_med_klart_under(site, browser):
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.goto(site)
    page.wait_for_function("document.querySelector('#features .pq') !== null", timeout=10_000)
    assert page.locator("#features .prio-grid .pq").count() == 4                           # riktiga önskelistan ritas som rutnät
    page.evaluate("src => { document.getElementById('features').innerHTML = features(src); }", FEATURES_MD)
    boxes = [page.inner_text(f"#features .prio-grid .pq:nth-child({i})") for i in range(1, 5)]
    assert "Optionsflöde" in boxes[0] and "Flöden" in boxes[0] and "Riktiga kurser" in boxes[1]
    assert "Kluster" in boxes[2] and "Flygdata" in boxes[3]
    page.click("#tab-reflection")                                                          # veckoreflektionen har en egen flik
    assert page.locator("#reflection").is_visible() and "veckoreflektion" in page.inner_text("#reflection").lower()
    assert "Gammal punkt" in page.inner_text("#features .pq.loose")                        # utan insats: egen ruta, inget tappas
    rest = page.inner_text("#features .prio-rest")
    assert rest.index("Maskot") < rest.index("Text om framtiden")                          # klart först under rutnätet
    page.close()


def test_gammal_data_json_och_trasiga_installningar_slacker_inte_panelen(site, browser):
    """En data.json utan några av nycklarna (äldre eller nyare version) och ett trasigt sparat val ska ge en panel som
    fungerar så långt det går, inte ett tomt blad med "Kunde inte läsa data.json"."""
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    d = json.loads(page.request.get(site + "data.json").text())
    for k in ["positions", "trades", "triggers", "movers", "rules", "strategy_md", "journal_md", "scripts", "equity_series"]:
        d.pop(k, None)
    d["pending"] = [{"side": None, "ticker": "BOL.ST", "qty": "<img src=x onerror=window.hacked=1>", "created": "", "reason": ""}]
    page.route("**/data.json", lambda r: r.fulfill(content_type="application/json", body=json.dumps(d)))
    page.add_init_script("localStorage.setItem('yolobot-folds', 'null')")
    page.goto(site)
    page.wait_for_function("document.querySelector('#stats .stat') !== null", timeout=10_000)
    page.wait_for_timeout(500)
    assert "Kunde inte läsa" not in page.inner_text("#stats") and "MÅNADSMÅL" in page.inner_text("#stats").upper()
    assert page.evaluate("window.hacked") is None
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("width", [800, 1000])
def test_breda_tabeller_rullar_i_widgeten(site, browser, width):
    """Affärstabellen är bredare än widgeten mellan ca 520 och 1 100 px. Den ska rulla i sidled, inte klippas av sidan."""
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(site)
    page.wait_for_function("document.querySelector('#stats .stat') !== null", timeout=10_000)
    page.evaluate("document.querySelectorAll('details.fold').forEach(e => e.open = true)")
    page.wait_for_timeout(200)
    right = page.evaluate("Math.max(...[...document.querySelectorAll('.tbl')].map(t => t.getBoundingClientRect().right))")
    assert right <= width + 1                                         # ingen tabellruta sticker ut utanför sidan (de rullar)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_knappen_i_botligan_byter_bot_och_tema(site, browser):
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("localStorage.setItem('yolobot-skin', 'terminal')")
    page.goto(site)
    page.wait_for_function("document.querySelector('#f-stats #positions') && document.querySelector('#league-cards .show')", timeout=10_000)
    assert "BOL" in page.inner_text("#f-stats #positions")
    page.locator('#league-cards .show[data-bot="fri"]').click()
    page.wait_for_timeout(300)
    assert page.evaluate("document.documentElement.dataset.skin") == "pixel"
    assert "ABB" in page.inner_text("#f-stats #positions") and "BOL" not in page.inner_text("#f-stats #positions")
    page.locator('#league-cards .show[data-bot="main"]').click()
    page.wait_for_timeout(300)
    assert "BOL" in page.inner_text("#f-stats #positions") and "Visar" not in page.inner_text("#chips")
    page.close()
    assert not errors, errors


def test_publika_panelen_visar_inte_boten_med_riktigt_konto(site, browser):
    """Den publika panelen får data.json utan Monty: hon går inte att välja, syns inte i botligan, och ett sparat
    val av hennes tema faller tillbaka på Termy."""
    public = json.loads((C.DASHBOARD / "data.json").read_text(encoding="utf-8"))
    assert "mon" not in public["views"]
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.route("**/data.json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(public, ensure_ascii=False)))
    page.add_init_script("localStorage.setItem('yolobot-skin', 'skarp')")
    page.goto(site)
    page.wait_for_function("document.querySelector('#stats .stat') !== null", timeout=10_000)
    page.wait_for_timeout(300)
    assert page.evaluate("document.querySelector('#pick button[data-pick=skarp]').hidden") is True
    assert page.evaluate("[...document.querySelectorAll('#pick button')].filter(b => !b.hidden).map(b => b.textContent)") == ["Termy", "Nettan", "Tessa", "Trendy", "Indy"]
    assert page.evaluate("[...document.querySelectorAll('#pick .pickgrp')].map(g => g.hidden)") == [False, True]      # ingen sektion för riktig handel
    lg = page.inner_text("#league") + page.inner_text("#league-cards")
    assert not any(n in lg for n in ("Monty", "Momo", "Skuggan", "Riktig handel", "RIKTIG HANDEL")) and "Nettan" in lg and "Trendy" in lg
    assert page.locator("h3.lg-h").count() == 0                       # bara en sektion: inga rubriker
    assert "BOL" in page.inner_text("#f-stats #positions") and page.evaluate("document.getElementById('live-foot').hidden") is True
    page.close()

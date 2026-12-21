"""SEC EDGAR: nya 8-K och Form 4 för USA-bolagen på listan, med falska svar."""
import json
from datetime import datetime

import pytest

import q
import tick
from bot import config as C, edge, sec as SEC

NOW = datetime(2026, 12, 21, 16, 0, tzinfo=C.TZ)
FORM4 = """<ownershipDocument>
 <reportingOwner><reportingOwnerId><rptOwnerName>HUANG JEN HSUN</rptOwnerName></reportingOwnerId>
  <reportingOwnerRelationship><isDirector>1</isDirector><officerTitle>President and CEO</officerTitle></reportingOwnerRelationship></reportingOwner>
 <nonDerivativeTable>
  <nonDerivativeTransaction><transactionDate><value>2026-12-18</value></transactionDate>
   <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>1000</value></transactionShares><transactionPricePerShare><value>150</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>
  <nonDerivativeTransaction><transactionDate><value>2026-12-18</value></transactionDate>
   <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>1000</value></transactionShares><transactionPricePerShare><value>152</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>
  <nonDerivativeTransaction><transactionDate><value>2026-12-18</value></transactionDate>
   <transactionCoding><transactionCode>F</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>50</value></transactionShares><transactionPricePerShare><value>151</value></transactionPricePerShare></transactionAmounts></nonDerivativeTransaction>
 </nonDerivativeTable>
 <derivativeTable><derivativeTransaction><transactionCoding><transactionCode>M</transactionCode></transactionCoding></derivativeTransaction></derivativeTable>
</ownershipDocument>"""


def sub(*rows):
    """Ett submissions-svar: rader (acc, form, datum, punkter)."""
    return {"filings": {"recent": {"accessionNumber": [r[0] for r in rows], "form": [r[1] for r in rows],
                                   "filingDate": [r[2] for r in rows], "acceptanceDateTime": [r[2] + "T16:05:00.000Z" for r in rows],
                                   "primaryDocument": ["xslF345X05/form4.xml" if r[1] == "4" else "nvda-8k.htm" for r in rows],
                                   "items": [r[3] for r in rows]}}}


class Resp:
    def __init__(self, content=b"", data=None):
        self.content, self._data = content, data

    def json(self):
        return self._data


@pytest.fixture
def edgar(monkeypatch):
    state = {"NVDA": sub(), "docs": []}
    monkeypatch.setattr(SEC, "agent", lambda: "Testare test@example.com")
    monkeypatch.setattr(SEC, "_ciks", lambda ua: {"NVDA": 1045810, "AAPL": 320193})
    monkeypatch.setattr(SEC, "_submissions", lambda cik, ua: state["NVDA"] if cik == 1045810 else sub())

    def doc(cik, acc, name, ua):
        state["docs"].append(name)
        if name == "form4.xml":
            return Resp(FORM4.encode())
        if name == "index.json":
            return Resp(data={"directory": {"item": [{"name": "nvda-8k.htm"}, {"name": "q3ex991.htm"}, {"name": "ex99.jpg"}]}})
        return Resp(b"<html><style>p{}</style><body><p>NVIDIA Announces  Record Revenue</p><p>EPS $1.30</p></body></html>")
    monkeypatch.setattr(SEC, "_doc", doc)
    return state


def test_form4_summerar_kop_per_person_och_hoppar_over_derivat():
    tx = {x["code"]: x for x in SEC.parse_form4(FORM4)}
    assert set(tx) == {"P", "F"}
    assert tx["P"] == {"name": "Huang Jen Hsun", "role": "President and CEO", "code": "P", "shares": 2000.0, "value": 302000,
                       "date": "2026-12-18", "price": 151.0}
    assert SEC.tx_text({**tx["F"], "role": "EVP, General Counsel"}).startswith("Huang Jen Hsun (EVP, General Counsel) skatteavdrag 50 st")
    assert SEC.tx_text(tx["P"]) == "Huang Jen Hsun (President and CEO) köp 2 000 st à 151 USD, 302 kUSD"


def test_utan_kontaktuppgift_gors_inga_anrop(monkeypatch):
    monkeypatch.delenv("STOCKBOT_SEC_UA", raising=False)
    monkeypatch.setattr(SEC, "UAFILE", C.DATA / "finns-inte")
    monkeypatch.setattr(SEC, "_get", lambda *a: pytest.fail("anrop utan kontaktuppgift"))
    assert SEC.run(force=True, now=NOW) == {"ts": None, "new": []}


def test_forsta_korningen_larmar_inte_om_gammalt_men_nasta_gor_det(edgar):
    edgar["NVDA"] = sub(("0001-26-000001", "8-K", "2026-12-18", "5.07"), ("0001-26-000000", "8-K", "2026-11-01", "2.02"))
    assert SEC.run(force=True, now=NOW)["new"] == []
    assert [r["acc"] for r in SEC.recent("NVDA", now=NOW)] == ["0001-26-000001"]        # sparad, och den gamla är för gammal
    edgar["NVDA"] = sub(("0001-26-000003", "4", "2026-12-21", ""), ("0001-26-000002", "8-K", "2026-12-21", "2.02,9.01"),
                        ("0001-26-000004", "10-Q", "2026-12-21", ""), ("0001-26-000001", "8-K", "2026-12-18", "5.07"))
    res = SEC.run(force=True, now=NOW)
    assert [(r["form"], r["ticker"]) for r in res["new"]] == [("4", "NVDA"), ("8-K", "NVDA")]
    trig = SEC.triggers(res, held={"NVDA"})
    assert trig[0]["why"] == "insynsköp (SEC Form 4): Huang Jen Hsun (President and CEO) köp 2 000 st à 151 USD, 302 kUSD, och vi har en position"
    assert trig[1]["why"] == "sec 8-K 2026-12-21: resultat, och vi har en position" and trig[1]["strong"]
    assert [edge.event_type(t["why"]) for t in trig] == ["insyn", "sec"]
    assert not SEC.triggers(res)[1]["strong"]                                           # inte stark utan innehav
    assert SEC.run(force=True, now=NOW)["new"] == []                                    # samma inlämning larmar inte igen
    assert "Testare" not in SEC.FILE.read_text(encoding="utf-8")                        # kontaktuppgiften sparas aldrig i data/


def test_sma_kop_och_forsaljningar_ger_ingen_trigger():
    res = {"new": [{"ticker": "NVDA", "form": "4", "date": "2026-12-21", "items": [],
                    "tx": [{"name": "A", "role": "", "code": "P", "shares": 10, "price": 150, "value": 1500},
                           {"name": "B", "role": "CFO", "code": "S", "shares": 1e5, "price": 150, "value": 15e6}]}]}
    assert SEC.triggers(res) == []


def test_q_visar_inlamningar_och_laser_pressmeddelandet(offline, edgar, capsys):
    from datetime import timedelta
    real = datetime.now(C.TZ)
    SEC.run(force=True, now=real - timedelta(hours=2))                                  # förra timmens körning
    edgar["NVDA"] = sub(("0001-26-000002", "8-K", real.strftime("%Y-%m-%d"), "2.02,9.01"))
    tick.main(force=True)
    d = json.loads((C.DATA / "latest.json").read_text(encoding="utf-8"))
    assert any(t["why"].startswith("sec 8-K") for t in d["triggers"])
    capsys.readouterr()
    q.sec_cmd("NVDA")
    assert "8-K: resultat" in capsys.readouterr().out
    q.sec_cmd("NVDA", 1)
    out = capsys.readouterr().out
    assert "NVIDIA Announces Record Revenue\nEPS $1.30" in out and "p{}" not in out
    assert edgar["docs"][-1] == "q3ex991.htm"                                           # bilaga 99.1, inte omslaget


# --- granskningen 2026-12-19 ---------------------------------------------------------------------------

def test_nytt_bolag_pa_listan_larmar_inte_om_det_som_redan_ligger_hos_sec(edgar, monkeypatch):
    monkeypatch.setattr(C, "WATCHLIST_US", {"NVDA": ["nvidia"]})
    SEC.run(force=True, now=NOW)
    monkeypatch.setattr(C, "WATCHLIST_US", {"NVDA": ["nvidia"], "AAPL": ["apple"]})
    aapl = sub(("0002-26-000001", "8-K", "2026-12-20", "2.02"), ("0002-26-000002", "4", "2026-12-20", ""))
    monkeypatch.setattr(SEC, "_submissions", lambda cik, ua: aapl if cik == 320193 else sub())
    assert SEC.run(force=True, now=NOW)["new"] == [] and "form4.xml" not in edgar["docs"]
    assert [r["form"] for r in SEC.recent("AAPL", now=NOW)] == ["8-K", "4"]             # sparade, så q.py sec visar dem
    aapl = sub(("0002-26-000003", "8-K", "2026-12-21", "5.02"), *[(a, f, d, i) for a, f, d, i in
               (("0002-26-000001", "8-K", "2026-12-20", "2.02"), ("0002-26-000002", "4", "2026-12-20", ""))])
    assert [r["acc"] for r in SEC.run(force=True, now=NOW)["new"]] == ["0002-26-000003"]   # först nästa nya larmar


def test_langsam_sec_haller_sig_inom_tidsbudgeten_och_syns_i_loggen(edgar, monkeypatch, capsys):
    monkeypatch.setattr(C, "WATCHLIST_US", {"NVDA": ["nvidia"], "AAPL": ["apple"]})
    clock = iter(range(0, 10_000, 60))                                                 # varje tidsavläsning är en minut senare
    monkeypatch.setattr(SEC.time, "monotonic", lambda: next(clock))
    res = SEC.run(force=True, now=NOW)
    assert res["missed"] == ["AAPL"] and "SEC: 1 bolag hämtades inte" in capsys.readouterr().out
    assert SEC.load()["ts"] and SEC.load()["known"] == ["NVDA"]                         # tidsstämpeln sparas: inget omförsök varje tick

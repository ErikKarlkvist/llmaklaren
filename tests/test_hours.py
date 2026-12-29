"""Öppettider och helgdagar för Stockholm och New York, i svensk tid."""
from datetime import datetime

from bot import hours
from bot.config import TZ


def at(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)


def test_vanlig_mandag():
    assert hours.is_open("SE", at("2026-11-30 10:00"))
    assert not hours.is_open("US", at("2026-11-30 10:00"))
    assert hours.is_open("US", at("2026-11-30 16:00"))
    assert not hours.is_open("SE", at("2026-11-30 17:26"))
    assert hours.status("US", at("2026-11-30 10:00")) == "före öppning"


def test_helg():
    assert not hours.any_open(at("2026-11-28 12:00"))
    assert hours.status("SE", at("2026-11-28 12:00")).startswith("stängd")


def test_julafton():
    assert not hours.is_open("SE", at("2026-12-24 10:00"))
    assert hours.is_open("US", at("2026-12-24 18:30"))      # halvdag, stänger 13:00 i New York
    assert not hours.is_open("US", at("2026-12-24 19:30"))


def test_mellandagarna_ar_hela_dagar_for_aktier():
    """Nasdaqs halvdagar 23 och 30 december gäller bara räntemarknaden."""
    assert hours.is_open("SE", at("2026-12-23 16:00")) and hours.is_open("SE", at("2026-12-30 16:00"))
    assert not hours.is_open("SE", at("2026-12-31 10:00"))


def test_thanksgiving():
    assert not hours.is_open("US", at("2026-11-26 17:00"))
    assert hours.is_open("SE", at("2026-11-26 10:00"))


def test_oppettider_i_svensk_tid():
    assert hours.hours_today("SE", at("2026-11-30 10:00")) == "09:00–17:25"
    assert hours.hours_today("US", at("2026-11-30 10:00")) == "15:30–22:00"


def test_nasta_runda_hoppar_over_helgen():
    assert hours.next_round(at("2026-11-27 21:00")) == at("2026-11-30 09:45")
    assert hours.next_round(at("2026-11-30 10:00")) == at("2026-11-30 12:45")


def test_nasta_koll_for_en_bot_med_eget_schema():
    """Varje bots runda publicerar panelen själv: nästa koll är botens egen nästa runda, inte Termys."""
    fri, tes = ["10:00", "13:00", "16:00", "17:00", "19:00", "21:00"], ["17:45"]
    assert hours.next_round(at("2026-11-30 10:02"), fri) == at("2026-11-30 13:00")
    assert hours.next_publish(at("2026-11-30 10:02")) == at("2026-11-30 12:45")           # Termy: som förut
    assert hours.next_publish(at("2026-11-30 10:02"), fri) == at("2026-11-30 13:00")      # hennes egen nästa runda
    assert hours.next_publish(at("2026-11-30 17:48"), tes) == at("2026-12-01 17:45")      # en runda om dagen
    assert hours.next_publish(at("2026-11-27 21:02"), fri) == at("2026-11-30 10:00")      # över helgen

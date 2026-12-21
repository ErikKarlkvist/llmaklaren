-- Insynsposter: vem som gjort affären när det inte är personen själv (FI:s kolumner Närstående och Anmälningsskyldig),
-- t.ex. Investor för en styrelseledamot i EQT. Tom när personen handlat själv. Koden klarar sig utan kolumnen
-- (bot/store.py), så ordningen mellan push och migration spelar ingen roll.
alter table insider add column if not exists reporter text;

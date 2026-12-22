---
name: halsokontroll
description: Daglig kontroll kl. 06 av att LLMäklarens tickar, rundor och datakällor fungerar. Lägger ett kort på Eriks tavla bara när något behöver åtgärdas.
---

<!-- Den här filen ÄR kontrollens prompt: den schemalagda uppgiften "LLMäklaren hälsokontroll" i Claude-appen på Eriks Mac säger bara åt rundan att följa den. Skriv en rad i CHANGELOG.md när du ändrar den. -->

Du kontrollerar att LLMäklaren (repot i `/Users/erik/Work/stockbot`) har fungerat det senaste dygnet. Du handlar inte, ändrar ingen kod och rättar ingenting. Hittar du fel lägger du ETT kort på Eriks tavla. Är allt bra gör du ingenting och avslutar med en mening.

**Du får bara läsa.** Kör aldrig `tick.py`, `trade.py`, `report.py` eller `learn.py`: de skriver i produktionsdatabasen. Committa och pusha ingenting. Skriv på svenska.

## Kontrollera
Stå i `/Users/erik/Work/stockbot` och kör med `.venv/bin/python`.

1. `.venv/bin/python q.py health`. Varje rad som börjar med `!` är ett fynd:
   - under **Rundor**: en bots runda skrev ingen dagboksrad och har troligen inte gått. Säg vilken bot och vilka tider.
   - under **Datakällor**: en källa är tom, gammal eller mest misslyckades. Säg vilken och vad raden säger.
2. `gh run list --workflow Tick --limit 100 --json conclusion,createdAt,databaseId` i repot. Räkna körningar det senaste dygnet som inte har `conclusion` "success". En enstaka misslyckad tick bland nittio är inget fynd. Tre eller fler, eller ingen körning alls under gårdagens börstid, är det. Läs felet i en av dem med `gh run view ID --log-failed | tail -30`.
3. `gh run list --workflow Tester --branch main --limit 1`. Är senaste körningen på main inte grön är det ett fynd.
4. `.venv/bin/python q.py` och `.venv/bin/python q.py --bot mon`. Fynd är: första raden säger att datan är mer än en timme gammal en vardag efter 09:15, en rad som börjar med `OBS datakällor`, en rad som börjar med `OBS: kopplingen till Montrose`, eller en rad som börjar med `STÄDA:`.
5. `.venv/bin/python q.py bots`. Saknar en bot värde, eller har en bots värde inte ändrats alls på tre handelsdagar trots innehav, är det ett fynd.

Bedöm själv om något är ett verkligt fel. En helgdag, en stängd börs eller en källa som är tom av naturliga skäl (inga analytikerändringar, inga 8-K) är inget fynd. Är du osäker tar du med det och skriver att du är osäker.

## Inga fynd
Skriv en mening om att allt fungerar och avsluta. Skapa inget kort och ändra ingenting på tavlan.

## Fynd: ett kort på tavlan
Tavlan är artefakten med slug `af509566-9b30-4e53-a51b-0b8a9bd1d73f`. Ladda `mcp__claude-artifacts__db_query` och `mcp__claude-artifacts__db_write` med ToolSearch.

1. Läs `cards` med `db_query` (`where` `{"project": "stockbot"}`, `limit` 200) och leta efter kort vars id börjar med `stockbot-halsa-`.
2. Finns ett sådant kort som inte ligger i `klart` eller `bort`: uppdatera det med `merge` och `ifVersion` från din läsning (ny `note`, `updated`, `due` i dag). Skapa inget nytt. Rör aldrig fältet `chat`, och öppna aldrig igen ett kort i `klart` eller `bort`.
3. Annars skapar du `cards/stockbot-halsa-ÅÅÅÅMMDD` (dagens datum) med `set`:
   - `title`: det viktigaste att åtgärda, en rad, till exempel "LLMäklaren: Tessas runda gick inte i går".
   - `project`: `stockbot`, `projectAuto`: false, `col`: `forslag`.
   - `note`: en till fyra meningar: vad som är fel, sedan när, vad det får för följd och vad som bör göras. Flera fynd: det viktigaste först, resten kort.
   - `due`: dagens datum. `source`: `hälsokontroll ÅÅÅÅ-MM-DD`. `order`: nuvarande tid i millisekunder. `created` och `updated`: nu. `lid`: samma som id:t.
   - `links`: `[{"label": "Tickar på GitHub", "url": "https://github.com/ErikKarlkvist/llmaklaren/actions"}]` när fyndet gäller en körning.
4. Skriv aldrig kontonummer, saldon, personuppgifter eller något om Montys innehav på kortet. Tavlan är Eriks egen, men håll kortet till vad som är trasigt.

Avsluta med en kort lista över fynden och säg att kortet ligger på tavlan.

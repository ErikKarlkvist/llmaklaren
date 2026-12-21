# Uppsättning (instruktioner till Claude)

Den här filen är skriven för Claude Code. Följ stegen i ordning och gör allt själv. Fråga användaren bara där det står **Fråga**. Allt i Yolobot är papperstrading: inga riktiga order läggs någonsin.

Kör i Claude-appen på en Mac (fliken Code). Det behövs för panelen (Artifact-verktyget) och de schemalagda rundorna. På Linux fungerar allt utom de schemalagda rundorna i appen.

## 1. Hämta koden och installera

1. Välj mapp: användarens nuvarande arbetsmapp om den är tom, annars `~/yolobot`. Om mappen redan är en klon av `ErikKarlkvist/llmaklaren`, hoppa över kloningen.
   ```bash
   git clone https://github.com/ErikKarlkvist/llmaklaren.git <MAPP>
   ```
   Flytta sessionen till mappen och läs `CLAUDE.md`.
2. Kontrollera att Python 3.12 eller senare finns (`python3 --version`). Saknas den på en Mac med Homebrew: `brew install python@3.12`. Saknas Homebrew: **Fråga** användaren om hen vill installera det, eller be hen installera Python från python.org.
3. Skapa miljön:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

4. Slå på testerna före varje commit: `git config core.hooksPath .githooks`. Kör `.venv/bin/pip install -r requirements-dev.txt` och `.venv/bin/python -m pytest`, som ska gå igenom.

## 2. Första körningen

```bash
.venv/bin/python tick.py --force     # hämtar data oavsett börstid och skapar data/
.venv/bin/python q.py                # ska visa portfölj 10 000 kr och börsernas status
.venv/bin/python report.py           # bygger dashboard/data.json
```
Om något fallerar: läs felet och laga det. Ändra inte riskreglerna i `bot/config.py`.

## 3. Gör projektet till ditt

Repot innehåller sökvägar och en panellänk från originalinstallationen. Ersätt `/Users/erik/Work/stockbot` med den absoluta sökvägen till mappen i:
`CLAUDE.md`, `docs/beslutsrunda.md`, `bot/wake.py`, `report.py` och kommentaren överst i `dashboard/index.html`.
Panellänken (`https://claude.ai/artifact/2i1goWpqmkhTj1TmJvifd7`) byts i steg 5.

Kör `grep -rn "/Users/erik" --exclude-dir=.venv --exclude-dir=data .` efteråt. Det ska inte ge några träffar utom i `README.md`.

## 4. Schemalägg datan (launchd)

```bash
.venv/bin/python schedule.py install     # tre jobb i ~/Library/LaunchAgents: tick, sync (före öppning och helg), learn
.venv/bin/python schedule.py status
```
Använd inte cron på macOS: ett cron-jobb når inte Claude-inloggningen i nyckelringen, så extra rundor (steg 7) startar aldrig. Finns gamla cron-rader för projektet ska de tas bort (`crontab -l`), annars körs allt dubbelt. Berätta att datorn måste vara vaken under börstid: `caffeinate -s` håller en Mac vaken så länge laddaren sitter i. launchd kör ett missat jobb en gång när datorn vaknar. På Linux: lägg motsvarande tider i cron (se `JOBS` i `schedule.py`).

## 5. Publicera panelen

1. Kör `report.py` igen så att `dashboard/data.json` är färsk.
2. Publicera en **ny** artefakt med Artifact-verktyget: `file_path` = `<MAPP>/dashboard/index.html`, `files` = `{"data.json": "dashboard/data.json"}`, ikon `chart`. Skicka inte med `url`, det skulle skriva över originalpanelen.
3. Ersätt den gamla panellänken med den nya i `CLAUDE.md`, `docs/beslutsrunda.md` och `report.py`.
4. Berätta för användaren att panelen är privat tills hen delar den via Share på sidan.

## 6. Schemalägg beslutsrundorna

Skapa en schemalagd uppgift i appen med verktyget för schemalagda uppgifter:
- id `yolobot-beslutsrunda`, titel "Yolobot beslutsrunda"
- prompt: allt i `docs/beslutsrunda.md` efter frontmatter-blocket (sökvägar och panellänk redan utbytta)
- cron `45 9,12,15,16,18,20 * * 1-5` (lokal tid, Stockholm)

Uppdatera raden om schemalagd uppgift i `CLAUDE.md` med det nya id:t. Utan verktyget för schemalagda uppgifter (till exempel på Linux): hoppa över steget och säg att rundorna då körs för hand med "Vad vill du göra nu?".

## 7. Extra rundor (valfritt)

`bot/wake.py` startar `claude -p` från ticken vid starka triggers. Det kräver att ticken körs av launchd (steg 4) och att användaren är inloggad i Claude Code (`claude auth status`). **Fråga** användaren om hen vill ha extra rundor. Kontrollera att `CLAUDE_BIN` i `bot/config.py` pekar på `which claude`. Startar en runda inte syns det som en varningsrad i `q.py` och som "VÄCKNING MISSLYCKADES" i `data/tick.log`.

## 8. Klart

Kör `.venv/bin/python q.py` och svara kort:
- var projektet ligger och länken till panelen
- vilka launchd-jobb och vilken schemalagd uppgift som lades in, och vad som hoppades över
- att portföljen startar på 10 000 låtsaskronor och att första rundan körs vid nästa schemalagda tid när en börs är öppen
- att användaren kan skriva "Vad vill du göra nu?" när som helst

Committa inte och pusha inte något till originalrepot.

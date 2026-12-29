# LLMäklaren

Ett experiment där Claude förvaltar en **papperportfölj** på 10 000 låtsaskronor på Stockholmsbörsen och de amerikanska börserna. Boten heter Yolobot. Allt är simulerat (utom boten Monty, som sedan 2026-12-20 förbereder order på ett riktigt konto hos Montrose, där ägaren godkänner varje order själv) och bokförs i CSV och SQLite. **Inga riktiga order läggs någonsin, och inget här är investeringsråd.**

Målet är 1 000 kr vinst på en kalendermånad efter avgifter och, viktigare, att slå OMXS30 och S&P 500. Ingen AI behövs för datan: skripten hämtar gratis kurser, nyheter och insynsaffärer. Claude fattar besluten i schemalagda rundor och visar läget i en panel, en artefakt på claude.ai med fyra botar och teman att välja mellan.

**Se den live:** [Yolobot-panelen på claude.ai](https://claude.ai/artifact/2i1goWpqmkhTj1TmJvifd7). Den uppdateras vid varje beslutsrunda, sex gånger per vardag.

## Så hänger det ihop

```
launchd ─> tick.py (var 15:e min när en börs är öppen)
            hämtar kurser, nyheter, insyn, makro
            fyller väntande order, kollar stopp, loggar triggers
            väcker en extra Claude-runda vid stark trigger (bot/wake.py)

Claude (schemalagd uppgift, 6 rundor per dag)
            q.py ──> läget på ca 40 rader
            trade.py ──> order, dagbok och botens repliker
            report.py ──> dashboard/data.json
            Artifact-verktyget ──> panelen på claude.ai
```

## Prompt till Claude

Ingen människa behöver installera något för hand. Öppna Claude-appen på en Mac, gå till fliken Code, starta en session i en tom mapp och klistra in:

```text
Sätt upp Yolobot åt mig från https://github.com/ErikKarlkvist/llmaklaren.
Klona repot hit, läs CLAUDE.md och följ sedan docs/setup.md steg för steg:
installera, kör första ticken, byt sökvägar till den här mappen, schemalägg ticken,
publicera en egen panel som artefakt och schemalägg beslutsrundorna.
Fråga mig bara där setup.md säger att du ska fråga.
```

Claude gör resten och svarar med länken till din egen panel. Det tar några minuter. Sedan kan du skriva *"Vad vill du göra nu?"* när som helst.

Bra att veta:
- **[docs/setup.md](docs/setup.md)** är instruktionerna Claude följer. Läs den om du vill veta exakt vad som händer.
- **[CLAUDE.md](CLAUDE.md)** är experimentets regler och kommandon för Claude.
- **[docs/beslutsrunda.md](docs/beslutsrunda.md)** är prompten för de schemalagda rundorna.
- Datorn måste vara vaken under börstid. På en Mac håller `caffeinate -s` den vaken så länge laddaren sitter i.
- Panelen körs i en låst ram och kan inte hämta data utifrån. Den uppdateras när Claude publicerar den, alltså vid varje runda.

## Kommandon

```bash
.venv/bin/python q.py                       # läget. Börja alltid här
.venv/bin/python q.py ticker SAAB-B 10      # en aktie: kurs, händelser, nyheter, insyn, blankning, rapport
.venv/bin/python q.py utfall                # rapportutfall mot väntat, med kursen sedan dess
.venv/bin/python q.py news NVDA 3           # rubriker med id
.venv/bin/python q.py read <id>             # brödtext för en nyhet
.venv/bin/python trade.py buy VOLV-B.ST 10 "motivering"
.venv/bin/python trade.py cert bull NVDA 3 1500 "motivering"
.venv/bin/python trade.py sell <ticker|id> all "motivering"
.venv/bin/python trade.py note "dagboksrad"
.venv/bin/python trade.py watch add SNDK "sandisk" "motivering"   # boten bygger själv sin bevakningslista
.venv/bin/python q.py candidates            # aktier utanför listan som sticker ut
.venv/bin/python trade.py bot "status" "plan" "fx|meme"
.venv/bin/python learn.py                   # vilka signaler som fungerat
```

Boten startar med 30 stora svenska och 20 stora amerikanska bolag (`SEED_SE`, `SEED_US` i `bot/config.py`) och bygger sedan själv vidare: `bot/discover.py` letar kandidater med Yahoos screener och FI:s insynsregister, och rundorna lägger till och tar bort med `trade.py watch` inom gränser för storlek och likviditet. Strategin i `STRATEGY.md` får boten också justera, högst en gång per vecka och med en ändringslogg. Riskreglerna ändras bara av människor.

Order fylls vid nästa tick när marknaden är öppen, med 0,05 % slippage, Avanza Mini-courtage och 0,25 % växling för USA. Riskreglerna i `bot/config.py` stoppar order som bryter mot dem.

## Tester

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Testerna körs utan nätverk och i en tillfällig datamapp, så de rör aldrig portföljen. De täcker bokföring och avgifter, riskreglerna, bevakningslistan, botens repliker, öppettider och helgdagar, hela kedjan från tick till `data.json` med falsk kursdata, och panelen i alla fem teman i en riktig webbläsare. GitHub Actions kör dem vid varje push, och `git config core.hooksPath .githooks` kör dem före varje commit lokalt.

## Filer

| Fil | Vad |
|---|---|
| `tick.py` | Data, fyllningar, stopp, signaler, triggers, väckning |
| `trade.py` | Order, dagbok och botens repliker, med riskkontroller |
| `report.py` | Bygger `dashboard/data.json` |
| `q.py` | Korta svar ur all data, för Claude |
| `learn.py` | Mäter vad som hände efter varje signaltyp |
| `bot/` | Konfiguration, öppettider, datakällor, bokföring, derivatsimulering, lagring, väckning |
| `dashboard/index.html` | Panelen (artefakten) |
| `CLAUDE.md` | Instruktioner till Claude: regler, kommandon, hur panelen uppdateras |
| `seed/STRATEGY.md` | Strategins startversion (den gällande ligger i `data/`) |
| `seed/FEATURE_REQUESTS.md` | Önskelistans startversion (den gällande ligger i `data/`) |
| `tests/` | Testerna (pytest och Playwright) |
| `docs/setup.md` | Uppsättningen som Claude följer |
| `docs/beslutsrunda.md` | Prompten för den schemalagda beslutsrundan |
| `lekstugan.html` | Tidig skiss av systemet och budgetnivåerna |

## Ärligt om resultatet

Kurserna kommer från Yahoo Finance och kan vara upp till 15 minuter fördröjda. Certifikat, mini futures och optioner simuleras från underliggande kurs och är uppskattningar, inte emittentens riktiga priser. Hela poängen är att ta reda på om strategin går plus och slår index efter avgifter, så resultatet ska redovisas även när det är dåligt.

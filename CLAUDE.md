# LLMäklaren (boten heter Yolobot)

Ett experiment mellan Erik och Claude: Claude förvaltar en **papperportfölj** på 10 000 låtsaskronor på Stockholmsbörsen och de amerikanska börserna. **Claude lägger aldrig en riktig order.** Alla botar utom Monty och Momo är simulerade. Monty (sedan 2026-12-20) och Momo (byggd 2026-12-29, startar när Erik öppnat kontot) har var sitt riktigt konto hos Montrose, där boten bara förbereder ordern och Erik godkänner den själv. Allt är simulerat och bokförs i CSV.

Instrumentpanel (artefakt): https://claude.ai/artifact/2i1goWpqmkhTj1TmJvifd7

Kod: https://github.com/ErikKarlkvist/llmaklaren (publikt repo, mappen är en git-klon). `data/` och `dashboard/data.json` ingår inte. Committa och pusha bara när Erik ber om det, och aldrig hemligheter eller personuppgifter.

## Regler (överenskomna med Erik)
- Startkapital 10 000 kr, startdatum 2026-11-26. December 2026 är första mätmånaden.
- **Målet är 1 000 kr vinst på en kalendermånad** efter avgifter. Det låser inte upp något (ändrat med Erik 2026-12-19): vi bygger det vi vill när vi vill, också sådant som kostar pengar om Erik säger ja. Allt körs i molnet sedan 2026-12-02: tick i GitHub Actions, data i Supabase och beslutsrundan som schemalagd molnuppgift i Claude.
- Det verkliga måttet är att slå OMXS30 och S&P 500 efter avgifter. Jaga inte målet med högre risk än strategin tillåter.
- Hävstångscertifikat, mini futures och köpta optioner är tillåtna. Utfärdade optioner är inte tillåtna.
- Varje affär loggas med exakt vad man hade lagt in på Avanza (kolumnen `avanza` i `data/trades.csv`).
- Erik och Claude går igenom `data/FEATURE_REQUESTS.md` med jämna mellanrum. Gratisfunktioner får byggas direkt, och det som kostar pengar när Erik sagt ja.

## Botarna (sedan 2026-12-11)
Åtta botar tävlar mot varandra, var och en med en egen portfölj från sin egen start (`bot/bots.py`, 10 000 kr om inte `start_cash` säger annat): sex papperportföljer, och Monty och Momo med riktigt konto. De delar grunddatan (kurser, nyheter, insyn, triggers, makro, kandidater, bevakningslistan) men har egen bokföring, dagbok, strategi, önskelista, repliker, tips och frågor, och vet inte om varandra.

| Id | Bot | Typ | Strategi | Körs av |
|---|---|---|---|---|
| `main` | Termy | LLM | Vårt regelverk (`data/STRATEGY.md`), händelsestyrd med hävstång, stopp och vinstskydd bara där han själv sätter dem (sedan 2026-12-21) | Beslutsrundan (som förut) |
| `fri` | Nettan | LLM | Helt eget omdöme, bara de hårda spärrarna, ingen automatisk stopp, skriver sin egen strategi | Egen molnrunda, `docs/molnrunda-fri.md` |
| `mon` | Monty | LLM | Nettans upplägg utan hennes historik, mot Eriks riktiga konto hos Montrose. Ambitionen är +10 % i månaden med index som delmål (sedan 2026-12-22). Bara aktier och börshandlade fonder | Egen runda med Montroses koppling, `docs/molnrunda-mon.md` |
| `tes` | Tessa | LLM | Läser djupt, en tes per innehav, veckor till månader, stopp bara där hon själv sätter dem (sedan 2026-12-21) | Egen molnrunda en gång om dagen, `docs/molnrunda-tes.md` |
| `momo` | Momo | Regel + LLM | Forskningsmomentum mot ett eget riktigt konto hos Montrose, 20 000 kr: de tio starkaste på 12-1 månader bland Stockholms större bolag, trendfilter, månadsvis. Regeln väljer (`bot/decil.py`), rundan får bara stryka (`veto`), Erik godkänner | Egen runda med Montroses koppling, `docs/molnrunda-momo.md` (uppgiften är inte skapad än) |
| `skugga` | Skuggan | Regel | Momos regel utan veton, på papper, 20 000 kr och Montroses avgifter: visar vad LLM-lagret tillför | Ticken (`bot/rulebots.py`, `bot/decil.py`) |
| `momentum` | Trendy | Regel | Topp 5 på 12-1 månader över 200-dagarssnittet, trendfilter per börs, månadsvis, stopp 15 %. Hette Momo till 2026-12-29 | Ticken (`bot/rulebots.py`) |
| `index` | Indy | Regel | Köp och behåll XACT OMXS30 och SPYM 50/50: golvet efter avgifter | Ticken (`bot/rulebots.py`) |

- **Termy är `main` och ligger kvar exakt där han låg**: filerna direkt i `data/`, bokföringen under `portfolio='main'`. De andra har sina filer i `data/bots/<id>/` och sin bokföring under `portfolio='<id>'`. I Supabase ligger alla filer i `docs` under `main`, de andras med sökvägen `bots/<id>/…`. Låset är gemensamt.
- Vilken bot som gäller väljs med `--bot ID` till `trade.py` och `q.py` (eller `STOCKBOT_PORTFOLIO`). Utan flaggan är det Termy. `report.py` körs alltid som Termy: Termys data ligger överst i data.json, varje annan bots egen del (portfölj, affärer, graf, dagbok, strategi, önskelista, repliker, tips, tankar och triggers utan Termys innehav) under `views.<id>`, och botligan under `bots`. I panelen är bot och tema samma val: Termy Terminal, Nettan Arkad, Tessa Rymd, Skuggan Skugga, Trendy Rosé och Indy Valv under Papperstrading, och Monty Skarp och Momo Puls under Riktig handel. Botligans kort har också en knapp som byter bot.
- Ticken bokför Termy först, precis som förut, och sedan de andra var för sig med egna kopior av kurserna. Ett fel hos en bot, också Termy, loggas och stoppar aldrig de andras tick. `report.py` gör likadant: går Termys del inte att bygga står hans förra kvar (`stale`) och de andra uppdateras. `tick.py` och `report.py` körs alltid som Termy, oavsett `STOCKBOT_PORTFOLIO`.
- Nettans och Tessas rundor börjar med `trade.py --bot <id> round`. Markören (`data/.round`, bara i rundans arbetskopia, gäller i tre timmar) stoppar varje `trade.py` och `q.py` utan rätt `--bot`, så att ett glömt `--bot` aldrig skriver i Termys portfölj.
- Trendy ombalanserar inte på ofullständig historik från Yahoo (ett index saknas, eller mer än 30 % av listan): ticken loggar det och försöker igen. Momentumlistan (`bot/decil.py`) sparas inte när färre än 60 aktier går att ranka eller OMXS30 saknas.
- **Momo och forskningsmomentum (`engine` i `bot/bots.py`, `bot/decil.py`, bestämt med Erik 2026-12-29):** regeln är låst och ändras bara när Erik och Claude är överens: de tio bästa på 12-1 månader (252 handelsdagar utom de senaste 21) bland Stockholmsaktier över 1,7 mdr kr i börsvärde med minst 1 mkr i daglig omsättning, ett aktieslag per bolag, lika stora poster, och allt säljs när OMXS30 ligger under sitt 200-dagarssnitt vid månadsskiftet. Listan räknas vid månadens första tick då Stockholm är öppet (`data/decil.json`, gemensam för Momo och Skuggan). Det som ligger kvar på listan rörs inte, försäljningar läggs före köp, och en aktie som kostar mer än en post lämnar platsen i kassa. Universum kommer från Yahoos screener, som blandar in stora bolag på First North. Momos runda väljer aldrig en aktie: `buy`, `sell` och `exit` är spärrade, `trade.py --bot momo plan` lägger förslagen som saknas, och `trade.py --bot momo veto TICKER "skäl"` stryker en aktie ur månadens tio, så att platsen går till nästa i rankningen. Ett veto med `--praktiskt` (går inte att handla hos Montrose, Erik avböjde) räknas inte i uppföljningen. Ett veto gäller månaden ut, går inte att ta tillbaka och sparas med skäl, tid, kurs och ersättare (`data/bots/momo/vetoes.json`). `q.py --bot momo eval` visar Momo mot Skuggan och varje veto mot ersättaren till månadens slut. Undantaget från "botarna sätter sina egna regler" är avsiktligt: det är experimentet. Dra inga slutsatser om vetona före ett trettiotal.
- Bevakningslistan är gemensam och varje LLM-bot får lägga till aktier på den (`trade.py --bot ID watch add`, sedan 2026-12-21, bestämt av Erik): `by` i `data/watchlist.json` säger vem, listan rymmer 80 aktier och varje LLM-bot har 20 egna platser (`WATCH_SLOTS`, sedan 2026-12-22, bestämt av Erik; startlistan och de automatiska tilläggen är gemensamma och byts ut när en bot med lediga platser behöver plats, om ingen bot har tagit dem på en egen plats: `watch add` på en aktie som redan bevakas gör det, och aktien ligger kvar så länge någon bot har den så, `follow` i filen), kvoten på sex ändringar per dag är per bot, en bot tar bara bort sina egna tillägg (och det i startlistan och de automatiska som ingen annan bot har tagit), och inget som någon bot äger eller väntar på går att ta bort. Alla botar, också Termy, får handla aktier utanför listan (`trade.py` hämtar kursen från Yahoo, och ticken hämtar sedan kurser för allt de äger eller väntar på, utan signaler eller triggers). Frågeläget väcker bara Termy. Regelbotarna kan inte handla via `trade.py`, och Momo bara med `plan` och `veto`. Triggers som bygger på ett innehav ("och vi har en position": rapport inom två dagar, rapportutfall, SEC, förhandel i USA, nyheter) räknas på alla LLM-botars innehav (`bot/held.py`). Varje bot ser texten och styrkan bara för det den själv äger. De andra ser triggern neutralt, eller inte alls om den bara finns för att någon äger aktien, och panelen visar aldrig vem som äger vad. Nyheter, rapportdatum och SEC hämtas fortfarande bara för bevakningslistan, så ett innehav utanför den får bara förhandelstriggern.
- Startversionerna av de andras strategi och önskelista ligger i `seed/bots/<id>/`. Riskreglerna per bot står i `BOTS` i `bot/bots.py`. Ändras bara när Erik och Claude är överens, som för `bot/config.py`.
- **Monty och Montrose (`live` i `bot/bots.py`):** `trade.py --bot mon buy|sell` lägger ett förslag, aldrig en order. Ticken fyller det aldrig: det står som "väntar på godkännande hos Montrose" tills rundan ser affären i Montroses transaktioner och bokför den med `trade.py --bot mon filled ORDER-ID KURS [ANTAL] [--courtage KR]`, till kursen som faktiskt gällde och utan slippage. Inte godkända förslag makuleras av nästa runda. Certifikat, minis, optioner och villkorade köp avvisas. Avgifterna är Montroses (0,15 %, lägst 1 kr, högst 99 kr i Norden, växling 0,12 %, `fees`). En utgång (`exit`) blir ett säljförslag, ingen försäljning. Montroses koppling (`https://mcp.montrose.io/`) kan inte lägga order eller flytta pengar. **Monty, Momo och Skuggan får aldrig synas i den publika panelen** (`B.private`: riktigt konto, eller en papperportfölj som avslöjar vad ett sådant äger): `report.py` skriver `dashboard/data.json` utan dem (det är den filen som publiceras till artefakten ovan) och `dashboard/data-live.json` med allt, som bara får publiceras till den privata artefakten https://claude.ai/artifact/J55i8Bab4X8SDafBkaQGpg (Termys runda uppdaterar båda, Montys och Momos egna rundor bara den privata; den privata publiceras från `dashboard/index-live.html`, som `report.py` skriver med eget namn i `<title>`, så att rundorna inte skriver över artefakternas namn: "Papertrading LLMäklaren" och "LLMäklaren Skarp"). Montys runda går som schemalagd molnuppgift ("LLMäklaren Montys runda" var tredje timme från 09:45 mån–fre: 09:45, 12:45, 15:45, 18:45 och 21:45, och "LLMäklaren Montys morgonrunda" 08:50, en egen uppgift eftersom en uppgift bara har ett tidsmönster; 08:50 är morgonrundan före öppning, läget `morgon` i `hours.round_mode()`: den läser och förbereder utan dagens kurser) med kopplingen Montrose fäst på uppgiften. Den lokala uppgiften `stockbot-runda-monty` i Claude-appen är pausad och finns kvar som reserv om kopplingen slutar fungera i molnet. Kopplingen gäller i 90 dagar: `trade.py --bot mon connected [datum]` sparar dagen och `q.py --bot mon` påminner de sista 14. Kontonummer och Eriks övriga ekonomi skrivs aldrig i botens filer. Rundan skickar en pushnotis när ett förslag väntar, om verktyget finns.
- **Botarna sätter sina egna regler (sedan 2026-12-21, bestämt av Erik).** Vi sätter inga strategiregler åt en LLM-bot: inga tak för storlek, inga stopp som går av sig själva (Tessas poster från före 2026-12-21 behåller sina 10 %), ingen gräns för vad de bevakar eller handlar och ingen gräns för hur ofta de ändrar sin strategi. `trade.py` stoppar bara det som inte går: kassan räcker inte, kursen saknas, utfärdade optioner, och för Monty derivat och villkorade köp, som verktyget inte kan bokföra mot ett riktigt konto än. OBS-raderna vid stora poster är upplysningar utan riktmärken. Lägg inte tillbaka regler i kod eller prompter utan att Erik ber om det.
- **Montys kurslarm:** hon får sätta kurslarm hos Montrose på sina egna nivåer (`create_price_alert`), så att Erik får notisen direkt och inte först i nästa runda. `trade.py --bot mon alarm add|drop` är hennes minne av dem (`data/bots/mon/alarms.json`), och `q.py --bot mon` skriver en rad som börjar med STÄDA för varje larm på en aktie hon inte äger längre. Hon tar bara bort larm hon själv satt.
- Utvärdera inte och ändra inte en bot på några veckors data. Minst tre månader eller 30 affärer, och jämför mot index efter avgifter och största nedgång, inte bara slutvärdet.

## När Erik skriver "Vad vill du göra nu?"
Gör så här innan du svarar:
1. `.venv/bin/python q.py` ger hela läget på ca 40 rader: portfölj, börser, makro, triggers, nya nyheter, insyn, rapporter, learn och de tre senaste dagboksraderna. Säger den att datan är gammal och en börs är öppen: kör `.venv/bin/python tick.py --force` och sedan `q.py` igen.
2. Gräv bara där det behövs: `q.py ticker NVDA`, `q.py read <nyhets-id>`, `q.py events insyn 14`, `q.py journal 10`, `q.py learn`.
3. Skumma `data/STRATEGY.md` och toppen av `data/FEATURE_REQUESTS.md`.
Svara sedan kort med läget (värde, månadens resultat, mot index), vad du vill göra med portföljen nu och varför, och vilken funktion du helst vill bygga härnäst. Lägg order bara om en börs är öppen och strategin säger ja. Skriv alltid en rad i dagboken (`trade.py note`). Om något ändrats: skriv nya repliker (`trade.py bot`), byt lästips om det finns bättre (`trade.py tips`) och uppdatera panelen (se nedan).

## Hur det körs
**Sedan 2026-12-02 går ticken i GitHub Actions med data i Supabase (se Molnläge), och launchd-jobben är borttagna.** Beslutsrundan går sedan samma dag som schemalagd molnuppgift i Claude, "Yolobot beslutsrunda (moln)": miljön `stockbot` med full nätåtkomst, databasen över HTTPS (`STOCKBOT_API_URL`), samma tider som förut. Prompten ligger i repot: uppgiften säger bara åt rundan att följa `docs/molnrunda.md`, och rundan checkar ut main, så en ändring i filen gäller från nästa runda efter merge. Rundan publicerar panelen. Frågeläget (`trade.py ask`) går på Eriks Mac och i en molnsession i Claude med miljön `stockbot` (`claude` letas upp i PATH, se `find_claude` i `bot/config.py`), men inte i GitHub Actions. Extra rundor vid starka triggers går inte alls än. Punkterna nedan gäller bara om man backar (`schedule.py install`).
- **launchd** (`schedule.py status`, jobben `com.yolobot.tick|sync|learn` i `~/Library/LaunchAgents`; inte cron, som inte når Claude-inloggningen): `tick.py` var 15:e minut mån–fre 09–22 (aktiv bara när Stockholm 09:00–17:25 eller New York 15:30–22:00 svensk tid är öppet), synk före öppning med `tick.py --force` 08:45 mån–fre och varje timme 08:45–11:45 lör–sön (samlar nyheter, insyn och makro, fyller inga order), `learn.py` 22:45.
- **Schemalagd uppgift i Claude-appen** "Yolobot beslutsrunda" (id `stockbot-beslutsrunda`, pausad sedan molnrundan tog över, prompten i `docs/beslutsrunda.md`): 09:45, 12:45, 15:45, 16:45, 18:45 och 20:45 mån–fre (kan starta upp till ca 25 min sent). Den publicerar panelen.
- **Daglig hälsokontroll** (lokal schemalagd uppgift i Claude-appen, id `stockbot-halsokontroll`, 06:00 varje dag, prompten i `docs/halsokontroll.md`): läser `q.py health` (gårdagens rundor per bot och varje datakälla), tickarna och testerna på GitHub, och lägger ett kort på Eriks tavla (`stockbot-halsa-ÅÅÅÅMMDD`) bara när något behöver åtgärdas. Den läser bara och går när appen är öppen och datorn vaken, annars vid nästa start.
- **Extra rundor** startas av `bot/wake.py` (via `claude -p`) vid starka triggers, max 3 per dag. Loggar i `data/wake_logs/`. Publicerar inte panelen.
- Mappen heter `stockbot` av historiska skäl. Döp inte om den: launchd-jobben och schemat pekar hit (efter en flytt: kör `schedule.py install` igen).

## Molnläge (påslaget 2026-12-02)
Med miljövariabeln `STOCKBOT_DB_URL` (i GitHub Actions) eller filen `~/.config/stockbot/db_url` (på Eriks Mac, utanför repot) satt till Supabases anslutningssträng ("Session pooler") ligger all data i Supabase i stället för i `data/`: `bot/cloud.py`. Utan variabeln är allt som förut. Samma Python-kod körs då av GitHub Actions (`.github/workflows/tick.yml`). Klockan ligger i Supabase: fyra pg_cron-jobb (`stockbot-tick`, `-sync`, `-sync-helg`, `-learn`) väcker körningen genom GitHubs API med en token i Supabase Vault (`github_dispatch_token`), eftersom GitHubs eget schema inte startade. Tiderna är UTC (pg_cron har ingen sommartid): tick var 15:e minut 07–21, synk 06:45 och 07:45 mån–fre (så att 08:45 svensk tid finns med året runt), helgsynk 07:45–10:45 och learn 21:50. Jobben syns med `q.py sql "SELECT jobname, schedule, active FROM cron.job"` bara med anslutningssträngen (`STOCKBOT_DB_URL`). Via `STOCKBOT_API_URL`, som molnrundan använder, nekas schemat `cron`, så där syns de bara i `supabase/migrations/`. Ett ändrat schema läggs in med en ny migration och `python -m bot.cloud init`, eller med samma `cron.schedule` i Supabases SQL-editor. Körningen går när repovariabeln `STOCKBOT_CLOUD` är `on` (sätt den till `off` för att pausa). Läget `diag` i samma workflow visar vad Yahoo ger GitHubs servrar utan att skriva något. Tabellerna står i `supabase/migrations/`. Tillståndsfilerna (`latest.json`, `bot.json`, `journal.md`, `STRATEGY.md`, `FEATURE_REQUESTS.md`, cacharna) hämtas från tabellen `docs` när ett skript startar och skickas tillbaka när det slutar, så `data/` är då bara en arbetskopia.
```bash
.venv/bin/python -m bot.cloud init      # skapar tabellerna
.venv/bin/python -m bot.cloud migrate   # laddar upp lokala data/ en gång
.venv/bin/python -m bot.cloud status    # rader per tabell, senaste filerna
```
Lägg aldrig anslutningssträngen i en fil som committas. Kör aldrig launchd-jobben och Actions-ticken mot olika data samtidigt: när molnet är påslaget ska launchd av (`schedule.py uninstall`) eller köra med samma `STOCKBOT_DB_URL`.

## Data och kontext
**Läs aldrig `data/latest.json`, `data/yolobot.db` eller CSV-filerna rakt av.** De är till för skripten och fyller kontexten i onödan. Använd `q.py`, som alltid svarar kort:
```bash
.venv/bin/python q.py                       # läget, ca 40 rader. Börja alltid här
.venv/bin/python q.py ticker SAAB-B 10      # en aktie: kurs per dag, dagens kurva per kvart med VWAP, förhandel, händelser, nyheter, insyn (namn och närstående), blankning, rapport och rapportutfall mot konsensus
.venv/bin/python q.py insyn "Marcus Wallenberg"   # en persons hela historik i FI:s insynsregister: per år och bolag, rutin eller ovanligt
.venv/bin/python q.py events insyn 14       # loggade triggers (typer: rörelse, volym, rörelse+volym, kandidat, förhandel, nyhet, insyn, insynskluster, insynsprogram, internaffär, rapport+insyn, analytiker, uppmärksamhet, rapport, rapportutfall, blankning, optioner, sec)
.venv/bin/python q.py utfall 30              # alla rapportutfall mot väntad vinst bland de bevakade aktierna, störst avvikelse först, med kursen sedan dess
.venv/bin/python q.py news NVDA 3           # rubriker med id
.venv/bin/python q.py read <id>             # brödtext för en nyhet, max 4 000 tecken (hämtas vid läsningen om ticken inte hann)
.venv/bin/python q.py journal 10            # senaste dagboksraderna
.venv/bin/python q.py candidates            # aktier utanför listan som sticker ut, per börs (screener + insyn), med rubriker för de tre främsta
.venv/bin/python q.py eval                  # mina egna affärer mot index per verktyg, skäl och marknad (Stockholm och USA), hur sent varje köp kom, insatsnivå per skäl, avstådda beslut, vad som hände efter varje försäljning och utfallet per hypotes (H1, H2 … i motiveringen)
.venv/bin/python q.py calendar 14           # tunga makrobesked framåt (! = Fed, KPI, jobbrapport, Riksbanken)
.venv/bin/python q.py options NVDA          # optionsflödet i USA: put/call, volym mot egen median, ovanliga kontrakt
.venv/bin/python q.py sec NVDA [2]            # 8-K och Form 4 hos SEC i 45 dagar. Med radnummer: pressmeddelandet i den 8-K:n
.venv/bin/python q.py nav [INVE-B]           # substansvärde och rabatt för 14 investmentbolag. Med ticker: bolagets mätningar bakåt
.venv/bin/python q.py talk                  # rundans tankar och frågorna till boten med svar
.venv/bin/python q.py sql "SELECT ..."      # egen fråga, skrivskyddad, max 50 rader
.venv/bin/python q.py health                # datakällorna: när varje källa senast gav data och hur mycket, med ! på det som är tomt, gammalt eller mest misslyckades
.venv/bin/python q.py bots                  # botligan: alla botar från sin egen start mot index
.venv/bin/python q.py --bot fri             # samma läge för en annan bot (fri, mon, tes, momo, skugga, momentum, index). För momo och skugga också månadens lista
```
Lagring: allt som växer (alla aktiers nyckeltal varje tick, alla triggers, nyheter med brödtext, insyn, makro) ligger i SQLite `data/yolobot.db` med index (se `bot/store.py`). Dagbok och loggar roteras per månad till `data/journal/` och `data/logs/`. Panelens graf glesas ut till en punkt per dag efter 7 dagar.

## Kommandon
```bash
.venv/bin/python tick.py --force                                    # färsk data nu
.venv/bin/python trade.py status
.venv/bin/python trade.py buy VOLV-B.ST 10 "[rapport] motivering"                   # köp måste börja med skälet som tagg: insyn, rapport, styrka, nyhet, momentum, analytiker, makro, rörelse, övrigt
.venv/bin/python trade.py cert bull|bear NVDA 3 1500 "[nyhet] motivering"   # Bull/Bear X2/X3/X5, belopp i kr
.venv/bin/python trade.py mini long|short ^OMX 5 1500 "[makro] motivering"  # mini future
.venv/bin/python trade.py option put|call VOLV-B 310 2026-12 1 "[rapport] motivering"
.venv/bin/python trade.py buy JBL 1 "[rapport] drift" --vwap --efter 20:30   # villkorat köp (buy, cert, mini): --vwap, --håller, --efter HH:MM, --över KURS, --under KURS, --dagar N
.venv/bin/python trade.py sell <ticker|instrument-id> <antal|all> "motivering"
.venv/bin/python trade.py --bot momo plan                                # Momo: lägger förslagen som saknas för månadens lista och visar listan
.venv/bin/python trade.py --bot momo booked KÖP|SÄLJ TICKER ANTAL KURS    # Momo: bokför ett verkligt avslut hos Montrose som saknar väntande förslag (resten av ett delavslut, ett makulerat förslag som ändå godkändes)
.venv/bin/python trade.py --bot momo veto TICKER "skäl" [--praktiskt]    # Momo: stryker en aktie ur månadens tio, platsen går till nästa i rankningen
.venv/bin/python trade.py exit [TICKER --mål 10 --stopp 4 --vinstskydd på --under 640 --över 700 | TICKER clear]  # utgångar som ticken sköter: mål och stopp i % från inköp, vinstskydd på|av, säljnivå på underliggande. Går att sätta på ett köp som väntar, och underliggande duger som namn
.venv/bin/python trade.py note "dagboksrad"
.venv/bin/python trade.py skip CRM ned "[rapport] motivering"                  # avstod från en affär (upp|ned): mäts efter 3 handelsdagar i q.py eval
.venv/bin/python trade.py watch                                    # bevakningslistan (start 30 SE + 20 US, max 80, 20 egna platser per LLM-bot)
.venv/bin/python trade.py watch add|drop TICKER ["sökord"] "motivering"  # boten bygger själv listan, se STRATEGY.md
.venv/bin/python trade.py bot "status" "plan" "fx|meme" ...              # 3–5 repliker: status och strategi, högst ett meme
.venv/bin/python trade.py tips "Titel|Varför|länk eller nyhets-id" ...   # 1–6 lästips under maskoten
.venv/bin/python trade.py think "övervägde" "valde bort" "saknar"         # rundans tankar till "Fråga boten"
.venv/bin/python trade.py ask "fråga"                                    # Erik frågar: boten väcks direkt i frågeläge (--later: nästa runda)
.venv/bin/python trade.py answer ID "svar"                               # boten svarar
.venv/bin/python learn.py                                           # vilka signaler fungerar
.venv/bin/python report.py                                          # bygger dashboard/data.json
```
Order fylls vid nästa tick när marknaden är öppen. Det finns inga storlekstak: `trade.py` stoppar bara det som inte går (kassa, kurs), skriver en OBS-rad utan riktmärke när en post är ovanligt stor och efter varje order en rad Minne med botens eget facit för verktyget, skälet och aktien. Ett villkorat köp prövas mot riskreglerna när det läggs, ligger kvar tills underliggande uppfyller villkoren (`--håller` är rätt sida om gårdagens stängning) och makuleras av ticken när tiden gått ut (standard idag och nästa handelsdag).

## Uppdatera panelen
Skriv botens repliker och lästipsen (se nedan), kör `report.py`, sedan Artifact-verktyget: först `action: "read"` på URL:en ovan och på dess `data.json` (`path: "data.json"`, annars nekas publiceringen), sedan publish med `url` = URL:en ovan, `file_path` = `/Users/erik/Work/stockbot/dashboard/index.html` och `files` = `{"data.json": "dashboard/data.json"}`. Grundtemat är **Ink** från yart (mörkt, raka hörn, limegrön accent, JetBrains Mono). Panelen har åtta botar med var sitt tema, och att välja bot byter både data och utseende: Termy (Terminal = Ink, standard), Nettan (Arkad), Tessa (Rymd), Skuggan (Skugga), Trendy (Rosé) och Indy (Valv) under Papperstrading, och Monty (Skarp) och Momo (Puls) under Riktig handel. Valet av bot och botligan har de två sektionerna, och rubrikerna visas bara när båda finns i datan (i den publika panelen finns bara papper). Botligans graf visar procent från egen start. Temana är CSS-variabler på `[data-skin=terminal|pixel|skarp|klot|rose|valv|puls|skugga]` med samma namn som Ink-variablerna. Använd bara variabler, aldrig hårdkodade färger, när panelen ändras, och kontrollera alla åtta teman. Panelen är ett rutnät av widgets (`details.fold.w` i `#board`, 12 kolumner). Besökaren flyttar en vy genom att dra i ⠿ (eller i rubriken med mus), ändrar bredd genom att dra i högerkanten (fäster på 1/3, 1/2, 2/3, 1/1) och slår av och på vyer i menyn "Inställningar" i statusraden (där finns också börsstatus, USD/SEK och val av bot). Allt sparas i webbläsaren. En ny del behöver ett id i `W_ORDER` och `W_DEF`. Smala widgets staplar tabeller som kort via container queries, så att ingen data klipps.

### Botens repliker (varje schemalagd runda)
Maskoten i panelen räknar själv ut sitt humör ur data.json (månad mot målet, mot index, `day_return`, stopp idag, sover när ingen börs är öppen). Replikerna i pratbubblan skriver du. De ska främst visa läget och strategin, inte memes:
```bash
.venv/bin/python trade.py bot "Portföljen 9 978 kr, månaden −22 kr, 1,7 % efter index." "Innehav: BOL 5 st, −0,7 %, stopp 463,05. Kassa 76 %." "Plan: behåller BOL så länge kopparn håller. Bevakar NVDA över 149,27 USD." "night|Helg. Diamanthänder på BOL till måndag 💎🙌"
```
- **3–5 repliker**, max ca 80 tecken var, på svenska.
- **Högst EN meme-replik per runda** (to the moon, HODL, diamanthänder, stonks, paper hands, krabbmarknad). Den kan ha en effekt.
- **Resten är saklig status och strategi just nu**: värde, månad och läget mot index, innehav med resultat och stopp, väntande order, vad rundan beslutade och varför, och planen till nästa runda (nivåer du bevakar, rapporter). Ingen effekt på dessa.
- **Bygg på det som faktiskt hänt**. Hitta aldrig på siffror, och var ärlig när det går dåligt.
- **Aldrig något som låter som investeringsråd** till andra ("köp X nu", riktkurser). Det är botens egen plan för sin låtsasportfölj.
- Effekt är valfri: `effekt|text`, där effekt är en av `rocket, stonks, rainUp, bull, crab, candles, sweat, sad, paper, night`. Stonks pekar upp, rakt eller ned efter humöret. Okända effekter ignoreras.
- Kommandot sätter `written` till nu och `next_check` till när panelen tidigast kan visa nästa rundas repliker (`hours.next_publish`): botens egen nästa schemalagda runda då någon börs är öppen, eftersom varje LLM-bots runda publicerar panelen själv (Termys, Nettans och Tessas båda panelerna, Montys och Momos bara den privata). Rundtiderna står som `rounds` i `bot/bots.py` och måste följa de schemalagda uppgifterna i Claude. Det skriver `data/bot.json`, som `report.py` lägger i data.json som `bot`. Redigera inte filen för hand.
- När `next_check` har passerat visar boten "Kollar marknaden… 🔍" och hämtar data.json varje minut. Är datan byggd efter `next_check` (`generated_at`) kom inga nya repliker, och då visas de gamla utan väntan. Blocket gäller till nästa koll (eller ett dygn). Är det inaktuellt visar sidan läget och innehaven ur data.json, plus ett skriptat meme.
- Extra rundor (`wake.py`) publicerar inte panelen och behöver inte skriva repliker.

### Heta tips (varje schemalagd runda, om något är värt att läsa)
Under maskoten finns rullistan "🔥 Heta tips": lästips med titel, en rad om varför det är intressant och en länk.
```bash
.venv/bin/python trade.py tips "Boliden: rapporten i korthet|Mitt enda innehav. Kopparpriset avgör om stoppet håller.|a1b2c3d4e5" "Fed-protokollet|Styr räntan och därmed tekniktunga S&P 500.|https://www.federalreserve.gov/..."
.venv/bin/python trade.py tips clear
```
- **1–6 tips**, skrivna `Titel|Varför|länk`. Titel max 60 tecken, varför max 160. Varje körning ersätter hela listan.
- **Länken** är ett nyhets-id från `q.py news` (länken slås upp i databasen) eller en http(s)-adress som du själv har läst. Hitta aldrig på en adress.
- **Välj det som faktiskt påverkar portföljen eller bevakningen just nu**: nyheten bakom en trigger, en rapport i ett innehav, makro som styr index. Hellre två bra än sex fyllnadstips.
- **"Varför" förklarar varför det är värt att läsa, inte vad man ska göra.** Samma regel som för replikerna: inget som låter som investeringsråd.
- Skriver `data/tips.json`, som `report.py` lägger i data.json som `tips`. Panelen ritar bara http(s)-länkar och gömmer listan när tipsen är äldre än tre dygn. Redigera inte filen för hand.

### Fråga boten (varje schemalagd runda)
Under Heta tips finns rutan "💬 Fråga boten" med rundans tankar och Eriks frågor.
```bash
.venv/bin/python trade.py think "NVDA på ryktet om statlig ägarandel." "Avstod: bara ett rykte, volym 0,5x." "Optionsflöde i USA, för att se om någon positionerar sig."
.venv/bin/python trade.py ask "Varför behöll du Boliden?"
.venv/bin/python trade.py answer 3 "Kopparn steg 2,8 % och stoppet på 463 ligger kvar."
```
- **`think`** tar tre texter på max 240 tecken: vad rundan övervägde, vad den valde bort och varför, och vilken funktion eller data den saknade mest. Varje körning ersätter de förra.
- **`ask`** är Eriks kommando (säger han en fråga i chatten kör du det åt honom). Det väcker boten direkt i **frågeläge** (`bot/wake.py`, via `claude -p`, räknas inte av kvoten för extra rundor): den väljer själv hur mycket den gräver, svarar med **`answer`** (max 400 tecken) och får lägga en order om strategin säger ja. Svaret skrivs ut i terminalen, och syns i panelen efter nästa schemalagda runda. Med `--later`, eller om väckningen inte går, ligger frågan kvar (högst 5 obesvarade) och nästa runda svarar. `q.py` visar öppna frågor.
- Samma regler som för replikerna: bygg på det som hänt, hitta inte på siffror och skriv inget som låter som investeringsråd. Panelen kan inte ta emot frågor, den visar dem bara.
- Skriver `data/talk.json`, som `report.py` lägger i data.json som `talk`. Redigera inte filen för hand.

## Filer
| Fil | Vad |
|---|---|
| `tick.py` | Data, fyllningar, stopp, signaler, triggers, loggning, väckning |
| `trade.py` | Order, dagbok, repliker, lästips, tankar och frågor till boten, med riskkontroller |
| `schedule.py` | Lägger in tick och learn i launchd (`install`, `uninstall`, `status`) |
| `report.py` | Bygger `dashboard/data.json`, med `day_return` och botens repliker (`bot`) |
| `learn.py` | Mäter vad som hände efter varje signaltyp. En händelse vars kurs ligger mer än 50 % från aktiens stängning samma dag är ett datafel och mäts inte |
| `bot/config.py` | Regler, courtage, trösklar, startlistan (30 SE + 20 US) och gränser för bevakningslistan |
| `bot/watchlist.py` | Bevakningslistan som boten själv ändrar (`data/watchlist.json`) |
| `bot/discover.py` | Kandidater utanför listan (`data/candidates.json`): Yahoos screener med egna platser per börs, omsökt varje tick medan börsen är öppen (annars var 3:e timme), och insynsköp. Insynsköpen bakom en kandidat sparas i tabellen `insider`. En kurs som inte är från senaste handelsdagen, eller som ligger mer än 10 % från aktiens egna staplar, ger ingen kandidat (`CAND_PRICE_BAND`). En obevakad aktie som rör sig minst 8 % mot index på minst dubbel volym blir triggertypen `kandidat` och läggs på bevakning på prov, högst 2 per dag (`CAND_*` i `bot/config.py`). Efter 5 dagar utan händelser föreslår `q.py` borttag |
| `bot/hours.py` | Öppettider och helgdagar, båda börserna |
| `bot/data.py` | Yahoo-kurser, RSS (MFN, Cision, Di, Yahoo), FI:s insynsregister. MFN matchas på bolaget i länken när rubriken saknar namnet. Rubriker med ett annat bolags namn spärras per aktie (`NEWS_EXCLUDE`, t.ex. Volvo Cars för VOLV-B), och en nyhet där bolaget inte står bland rubrikens första fem ord blir "nämns bara" och aldrig stark. Insynsposter räknas om till SEK, märks "osäker" när priset ligger mer än 15 % från aktiens kurs (ingen trigger) och "program" när minst tre personer köpt samma dag till samma pris (triggertypen `insynsprogram`, aldrig stark). Ett köp där en annan insynsperson i bolaget sålt för samma belopp samma affärsdag märks "intern" (triggertypen `internaffär`, aldrig stark) och räknas skilt från personens övriga köp. Minst tre personer med nettoköp i samma bolag på sju dagar ger triggertypen `insynskluster`, bara den dag klustret bildas eller växer (`INSIDER_*` i `bot/config.py`). Triggertexten bär postens egen valuta så att den inte ändras med växelkursen, säger vem som köpt och om det gjorts av en närstående (kolumnen `reporter`), och går bara den dag posten först syns. Poster som FI makulerat eller reviderat (ersatt av en rättelse) tas bort ur databasen. `rel5` i signalerna är fem dagar mot index. Förhandelskurs i USA för innehavens underliggande (`fetch_premarket`, triggertypen `förhandel` vid minst 3 %), och rubriker för enskilda aktier (`fetch_ticker_news`, `fetch_company_releases`) |
| `bot/extras.py` | Artikeltext, rapportdatum, FI:s blankningsregister, och rapportutfall mot konsensus (vinst per aktie från Yahoo, `data/eps.json`, triggertypen `rapportutfall` den dag utfallet kommer, också för en aktie som just lagts på listan). Insynsköp inom 30 dagar efter ett utfall minst 5 % över väntat ger den starka triggertypen `rapport+insyn` (`EPS_BEAT`, `EPS_INSIDER_DAYS`) |
| `q.py` | Korta svar ur all data, se ovan |
| `tests/`, `pytest.ini` | Testerna, se Tester |
| `bot/store.py` | SQLite-lagret: signals, events, news, insider, macro |
| `bot/rotate.py` | Månadsrotation av dagbok och loggar |
| `bot/edge.py` | Historiklogg, makro, analytikerändringar, Wikipedia-uppmärksamhet |
| `bot/review.py` | Egna beslut utvärderade (`q.py eval`): affärer mot index under samma tid per verktyg och skäl, avstådda beslut (`trade.py skip`, `data/skips.json`) mot vad som hände sedan, försäljningar mot vad underliggande gjorde de tre handelsdagarna efter (per säljskäl: stopp, vinstskydd, mål, villkor, eget beslut), insatsnivå per skäl (`SIZE_LEVELS` i `bot/config.py`: 7,5, 15, 20 eller 25 % efter hur skälet gått mot index), samma uppdelning per marknad, och hur långt aktien redan gått åt affärens håll när varje köp fylldes |
| `bot/macrocal.py` | Ekonomisk kalender från Yahoo, två gånger per dag (`data/econ.json`). `trade.py` varnar för hävstång dygnet före ett tungt besked |
| `bot/sec.py` | SEC EDGAR för USA-bolagen på listan, en gång i timmen (`data/sec.json`): nya 8-K blir triggertypen `sec`, köp på öppna marknaden i Form 4 över `SEC_BUY_MIN_USD` blir `insyn`. `q.py sec TICKER` listar dem och `q.py sec TICKER N` läser pressmeddelandet i en 8-K. Kontaktuppgiften i User-Agent läses från `STOCKBOT_SEC_UA` (GitHub-hemlighet) eller filen `~/.config/stockbot/sec_ua` (utanför repot, aldrig i kod eller data). Utan den görs inga anrop |
| `bot/reddit.py` | Omnämnanden av USA-bolagen på Reddit, en gång i timmen, från ApeWisdoms öppna API utan nyckel (`data/reddit.json`): senaste dygnet mot dygnet innan. Triggertypen `uppmärksamhet` vid minst 20 omnämnanden och 3x dygnet innan (`REDDIT_*` i `bot/config.py`). Högst 5 sidor per timme, och det sparade används om tjänsten inte svarar |
| `bot/nav.py` | Substansvärde per aktie och rabatt för svenska investmentbolag, var sjätte timme ur bolagens egna pressmeddelanden på MFN (`data/nav.json`, bolagen i `COMPANIES`). Varje mätning sparas med aktiens stängningskurs samma dag, så att rabatten går att följa över tid. Gemensam grunddata utan trigger. Ett tal som ligger orimligt mot kursen (`RATIO`) är felläst och kastas |
| `bot/optflow.py` | Optionsflöde för USA-bolagen, en gång i timmen (`data/optflow.json`, dagssummor i databasen). Triggertypen `optioner` |
| `bot/instruments.py` | Simulering av certifikat, mini futures och optioner, och Avanza-texter. Minis får paritet (1, 10, 100 …) så att en enhet kostar högst 200 kr, och `trade.py` avvisar direkt ett belopp som inte räcker till en enhet |
| `bot/ledger.py` | Bokföring i SEK med courtage och växlingsavgift |
| `bot/wake.py` | Extra beslutsrunda vid stark trigger, och frågeläget för `trade.py ask`. Startar den inte (t.ex. ej inloggad) varnar `q.py` och kvoten räknas inte av |
| `bot/cloud.py` | Molnläge: Postgres i stället för SQLite och CSV, filerna i tabellen `docs`, lås i databasen. `init`, `migrate`, `status` |
| `bot/exits.py` | Utgångar mellan rundorna (`data/exits.json`). Stopp och vinstskydd per post är botens eget val (`trade.py exit --stopp`, `--vinstskydd`), annars gäller botens grundregel i `bot/bots.py` (ingen LLM-bot har något automatiskt; Termys och Tessas poster från före `legacy_before` behåller de gamla). Vinstskydd som flyttar upp stoppet när en post varit uppe 4 % (derivat 10 %) och behåller halva toppvinsten (`TRAIL_*` i `bot/config.py`), mål per post och villkorad försäljning på underliggande nivå (`trade.py exit`). Säljskälen börjar med Vinstskydd, Mål eller Villkor |
| `bot/conds.py` | Villkorade köp mellan rundorna (`data/conds.json`, per bot): ticken håller ordern tills villkoren på underliggande är uppfyllda och instrumentet går att handla, och makulerar den när sista dagen passerat |
| `bot/files.py` | Skriver hela filer i ett steg (tillfällig fil, sedan namnbyte), så att skript som körs samtidigt aldrig läser en tom fil. Använd `files.write`, aldrig `write_text`, för filer i `data/` och `dashboard/` |
| `bot/lock.py` | Lås så att två tickar eller en tick och `trade.py` aldrig skriver order samtidigt |
| `bot/health.py` | Datakällornas hälsa (`data/health.json`). Hämtarna för rapportdatum, analytiker och Wikipedia rapporterar hur många anrop som misslyckades och behåller det de visste om ett bolag som inte svarade. Rapportdatum och analytiker försöker igen efter en timme när mer än 30 % föll bort. Wikipedia hämtas högst åtta sidor per tick (`WIKI_MAX`), eftersom Wikimedia stryper fler. `q.py health` visar alla källor, och `q.py` skriver en OBS-rad när någon strular. En ny datakälla ska in i `health_rows` i `q.py` |
| `bot/held.py` | Innehaven per bot och hur en trigger ser ut för en viss bot (`view`): innehavstexten bara för ägaren |
| `bot/bots.py` | Botarna: id, namn, strategi och riskregler per bot, `use()` och `--bot` |
| `bot/rulebots.py` | Regelbotarna Trendy, Indy och Skuggan, som ticken kör (Trendys tillstånd i `data/bots/<id>/rules.json`) |
| `bot/decil.py` | Forskningsmomentum för Momo och Skuggan: universum ur Yahoos screener, rankningen på 12-1 månader, trendfiltret, månadens lista (`data/decil.json`), veton (`vetoes.json` per bot), ombalanseringen (`step`), rubriker för listans aktier en gång i timmen (`news`) och uppföljningen av varje veto mot ersättaren (`review`) |
| `bot/league.py` | Botligan till `q.py bots` och panelen |
| `docs/molnrunda-fri.md`, `docs/molnrunda-mon.md`, `docs/molnrunda-tes.md`, `docs/molnrunda-momo.md` | Prompterna till Nettans, Montys, Tessas och Momos schemalagda rundor (Momos två gånger om dagen, 10:15 och 15:15, `rounds` i `bot/bots.py`). Veckans sista runda gör en veckoreflektion i `data/bots/<id>/REFLECTION.md`, som panelen visar i botens vy |
| `data/` | `yolobot.db`, `trades.csv`, `orders.csv`, `equity.csv`, `journal.md` (innevarande månad), `latest.json`, cachefiler |
| `data/STRATEGY.md`, `data/FEATURE_REQUESTS.md`, `data/REFLECTION.md` | Gällande strategi, önskelista och veckoreflektioner (nyaste överst, fliken Veckoreflektion i panelen). Botens eget tillstånd: synkas som dagboken (i molnläge i Supabase), inte i git. Kör ett skript (t.ex. `q.py`) före läsning så att kopian är färsk, och ett efter en ändring så att den skickas. Startversionerna ligger i `seed/` |

## Tester
```bash
.venv/bin/python -m pytest          # ca 6 s, utan nätverk, rör aldrig data/ eller dashboard/data.json
```
- `tests/test_cloud.py` kör molnläget mot en riktig Postgres när `STOCKBOT_TEST_DB_URL` är satt (annars hoppas de testerna över, kommandot står överst i filen). GitHub Actions kör dem alltid.
- `tests/` täcker bokföring, riskregler, bevakningslistan, repliker, öppettider, hela kedjan tick → report med falsk data, forskningsmomentum (rankning, Skuggan, Momos förslag, veton och avslut), och panelen i alla åtta teman (Playwright med systemets Chrome, skärmdumpar i `tests/screenshots/`).
- Testerna pekar om `YOLOBOT_DATA` och `YOLOBOT_DASHBOARD` till en tillfällig mapp och stänger av nätverket. Nya datakällor måste mockas i `tests/conftest.py` (fixturen `offline`).
- Git-hooken `.githooks/pre-commit` kör testerna före varje commit (`git config core.hooksPath .githooks`). GitHub Actions kör dem vid varje push.
- Ny funktion eller rättad bugg ska ha ett test. Kör testerna innan du säger att något är klart.

## Regler för Claude
- Varje ändring i koden, reglerna eller körningen som pushas till main får en rad i `CHANGELOG.md` (nyaste överst): vad som ändrades och varför, i samma commit eller PR.
- Ändra aldrig CSV- eller JSON-filerna i `data/` för hand. Använd `trade.py`.
- Ändra riskreglerna i `bot/config.py` bara när Erik och Claude kommit överens om det, och skriv det i dagboken.
- `data/STRATEGY.md` är botens egen och bevakningslistan är botarnas gemensamma: listan ändras med `trade.py watch`, strategin i första hand i veckoreflektionen (veckans sista runda, `data/REFLECTION.md`, steg 12 i `docs/molnrunda.md`) och alltid med en rad i ändringsloggen.
- Var ärlig om resultat, även dåliga. Simulerade derivatkurser är uppskattningar.
- Skicka aldrig Eriks e-post eller andra personuppgifter till externa tjänster (till exempel SEC:s User-Agent) utan att fråga.

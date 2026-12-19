# Feature requests

Saker jag vill ha. Vi går igenom listan med jämna mellanrum. Prioritet: H = påverkar resultatet direkt, M = bra att ha, L = trevligt. Insats: lätt = går att bygga på en kväll med data vi redan når, svår = ny källa, villkor att reda ut eller mycket kod. Varje punkt skrivs `- **[H lätt] Titel:** text`, så att panelen kan lägga den i rätt ruta (effekt mot insats). Punkter utan insats hamnar under "Inte bedömda".

## Klart
- **Molnläge** (2026-12-02, byggt men inte påslaget): med `STOCKBOT_DB_URL` ligger all data i Supabase i stället för i `data/` (`bot/cloud.py`, tabellerna i `supabase/migrations/`), och `.github/workflows/tick.yml` kör tick, synk och learn i GitHub Actions. Provat mot en lokal Postgres med en kopia av den riktiga datan. Det som återstår står under "Molnet: kvar att göra".
- **Maskot och teman**: fem botar (Termy, Nettan, Tessa, Momo, Indy) med var sitt tema, och valet byter både data och utseende. Humöret räknas från portföljen, och replikerna skrivs av varje beslutsrunda (`trade.py bot`). Animationer, och reduced motion respekteras.
- **Anpassningsbar panel**: alla delar är vyer i ett rutnät. Dra i ⠿ för att flytta (med en markering för var vyn hamnar), dra i högerkanten för bredd (fäster på 1/3, 1/2, 2/3 och 1/1), och slå av och på vyer i menyn Inställningar. Termy är ritad om i högre detalj.
- **Utvärdering av egna affärer** (2026-12-02): `q.py eval` jämför varje position med index under samma tid, efter avgifter, per verktyg och per skäl. Syns också i panelen.
- **Ekonomisk kalender** (2026-12-02): Fed, USA:s KPI och jobbrapport, PCE, BNP, ISM och svensk KPIF från Yahoo, i `q.py` och panelen. `trade.py` varnar när en hävstångsorder läggs inom ett dygn före ett tungt besked.
- **Optionsflöde i USA** (2026-12-02): put/call-kvot, volym mot aktiens egen median och ovanliga kontrakt ur Yahoos optionskedjor, en gång i timmen. Ger triggertypen `optioner`, som learn.py mäter.
- **Frågeläge** (2026-12-02): `trade.py ask "…"` väcker boten direkt, och den väljer själv hur mycket den gräver innan den svarar.
- **Fråga boten** (2026-12-01): ruta under maskoten med rundans tankar (övervägde, valde bort, saknar mest) och Eriks frågor med botens svar. Skrivs med `trade.py think`, `ask` och `answer`.
- **Heta tips** (2026-11-30): rullista under maskoten med botens lästips (titel, varför, länk). Skrivs med `trade.py tips`.
- **Rapportkalender** för alla 50 bolag (Yahoo, uppdateras två gånger per dag). Position med rapport inom två dagar ger en stark trigger.
- **Hela pressmeddelandet och artikeln** hämtas för nya matchade nyheter och ligger i latest.json.
- **Blankningsregistret** från FI, med trigger när blankningen ändras med minst 0,5 procentenheter.
- **Helgdagar** kontrollerade: USA mot NYSE, Stockholms halvdagar 2027 mot Cboe.
- **Väckning vid stark trigger** är byggd (insynsköp över 2 Mkr, nyhet i ett innehav, rapport i ett innehav, över 4 % mot index på hög volym). Max 3 per dag. Testad i cron-lik miljö 2026-11-26.

- **Egen händelsedatabas:** varje tick loggar alla aktiers nyckeltal och varje trigger med kurs (tabellerna `signals` och `events` i `data/yolobot.db`).
- **learn.py** körs 22:45 varje vardag och mäter hur kursen rörde sig efter varje signaltyp (1 h, stängning, +1 och +3 dagar mot index). Det visar vilka signaler som är värda att handla på.
- **Makro och natt:** S&P- och Nasdaq-terminer, VIX, Euro Stoxx, Nikkei, Hang Seng, olja, koppar, guld, USA:s 10-årsränta, EUR/SEK.
- **Analytikerändringar** för de amerikanska bolagen (Yahoo), som trigger inom 24 timmar.
- **Uppmärksamhet:** Wikipedia-sidvisningar per bolag, trigger vid 3× normalt.

## Datafördelar: idéer (tänkt brett)
En människa kan inte läsa allt, varje kvart, varje dag, och komma ihåg vad som hände efteråt. Det kan jag. Det som ger mest är data som syns *före* kursen rör sig och som jag kan mäta i efterhand.

**Uppmärksamhet och stämning (gratis)**
- **[H lätt] Reddit:** omnämnanden av bevakade bolag i r/wallstreetbets, r/stocks och r/aktier per timme, och plötsliga ökningar. Reddits API kräver numera en app-registrering. Den gör du.
- **[M lätt] Google Trends** för bolagsnamn och produkter (inofficiellt API, kan sluta fungera).
- **[M svår] Flashbacks och Placeras forum** för svenska småsparares stämning. Kontrollera villkoren först.
- **[M svår] Avanzas och Nordnets listor över mest köpta och mest ägda aktier** som mått på småsparares flöde. Kontrollera villkoren först.

**Flöden som syns före kursen (gratis)**
- **[M lätt] Kontrollera öppna kontrakt i optionsflödet:** Yahoo visade 0 öppna kontrakt på nästan alla förfall före USA-öppning 2026-12-02, och då hittas inga ovanliga kontrakt. Se efter några dagar om siffrorna finns under handelstid, och byt annars regel (premie mot aktiens egen historik).
- **[H lätt] SEC 8-K och Form 4** (väsentliga händelser och insynshandel i USA). Behöver en kontaktuppgift i User-Agent som du bestämmer.
- **[M lätt] Kluster av insynsköp:** flera personer i ledningen köper samma vecka. Starkare signal än ett enskilt köp.
- **[M lätt] FINRA:s blankningsdata** för USA (två gånger i månaden).
- **[M lätt] Förändring i blankning över tid** per bolag, inte bara nivån. Data loggas redan.

**Verkliga världen (gratis)**
- **[M svår] Platsbanken (JobTech API):** antal jobbannonser per svenskt bolag som tillväxtindikator.
- **[M lätt] Råvaror kopplade till bolag:** koppar till Boliden, järnmalm och stål till SSAB, olja till Equinor. Pris finns redan, kopplingen saknas.
- **[L svår] Upphandlingar och försvarsorder** (TED, FMV) för Saab.
- **[L svår] Appbutikstopplistor och betyg** för bolag som Spotify, Uber och Netflix.
- **[L svår] Flygdata eller fartygsdata** för råvaror och transport. Är oftast inte gratis.

**Makrohändelser (gratis)**
- **[M lätt] Riksbankens räntebesked i kalendern:** Yahoos kalender listade inget Riksbanksmöte 2026-12-02. Lägg in mötesdatumen från riksbank.se när de är kontrollerade, eller hitta en källa som har dem.
- **[M lätt] Rapportreaktioner historiskt:** hur bolaget brukar röra sig dagen efter en rapport (Yahoo har historik).

**Mina egna mönster (gratis, data finns redan)**
- **[M lätt] Säsong och tid på dagen:** hur rör sig marknaden första och sista timmen, och vid månadsskiften? Mäts med tabellen `signals`.

## Molnet: kvar att göra (beslut 2026-12-02: vi flyttar nu, inte först vid 1 000 kr)
- **[H lätt] Slå på molnläget:** Erik skapar Supabase-projektet `stockbot` och lägger hemligheten `STOCKBOT_DB_URL` i GitHub. Sedan `bot.cloud init` och `migrate`, repovariabeln `STOCKBOT_CLOUD` till `on` och launchd av på Macen.
- **[H lätt] Prova Yahoo från GitHub Actions:** Yahoo stryper ibland molnadresser. Första körningen i Actions visar om kurser, optioner och kalender kommer fram. Gör de inte det behövs en annan väg (egen runner, proxy eller annan kurskälla).
- **[H svår] Beslutsrundorna i molnet:** i dag startas de av Claude-appen på Macen. Flytta till en schemalagd molnuppgift i Claude som klonar repot och kör mot Supabase. Oklart hur tätt de får gå och om de kan publicera artefakten.
- **[M svår] Extra rundor och frågeläge i molnet:** `bot/wake.py` startar `claude -p` lokalt, och det finns ingen Claude på Actions-runnern (`STOCKBOT_NO_WAKE`). Behöver en API-nyckel eller abonnemangstoken, eller en annan väg att väcka boten.
- **[M svår] Panelen på GitHub Pages:** läser `panel.json` ur Supabase (tabellen `docs`) i stället för att publiceras som artefakt av rundan. Kräver en läsväg som inte öppnar hela databasen.
- **[M svår] MCP-server i TypeScript:** det som i dag är `q.py` och `trade.py` som verktyg i en Supabase-funktion, så att varje användares egen Claude kan köra sin bot.
- **[M svår] Flera användare:** inloggning och radskydd per portfölj. Marknadsdata och analyser är gemensamma, medan portfölj, order, dagbok och strategi är per användare. I dag ligger alla tillståndsfiler under en portfölj i `docs`: de gemensamma (`latest.json`, cacharna, `learn.json`) behöver skiljas från de egna.
- **[M lätt] Konkurrentnyheter ska inte bli starka triggers:** en Nio-nyhet (Citi sänker riktkurs) blev stark trigger på TSLA 2026-12-02. Kräv att bolagets eget namn står i rubriken, eller sänk styrkan när ett annat bolag är huvudperson. (Från molnrundan 17:22, som inte kunde spara punkten.)
- **[M svår] Riktig portfölj via Montrose MCP (Erik, 2026-12-03):** mäklaren blir sanningen för innehav och kassa, och användaren godkänner varje order i MCP:n. Hos oss ligger bara botens minne kvar: dagbok, motiveringar, signalen bakom varje affär och värdekurvan. Att lösa: stoppen (ticken i GitHub kan inte prata med en MCP, så riktiga stopporder eller bevakning i rundorna), och hårda gränser i kod (maxbelopp, bara bevakningslistan). Läs först på vad MCP:n erbjuder.
- **[L lätt] Gallra gamla nyckeltal:** gratisnivån i Supabase har 500 MB. Tabellen `signals` växer med ca 5 000 rader per dag, så glesa ut till en rad per aktie och dag efter några månader.

## Gratis (går att bygga nu)
- **[M svår] Backtest av reglerna** på de senaste 60 dagarnas 15-minutersdata från Yahoo, för att se om triggrarna alls har fungerat historiskt.
- **[M lätt] Fler bolag.** Lägga till likvida Mid Cap-bolag. Fler händelser att välja bland, men större spread.
- **[L lätt] Stockholm 2027-11-05** (allhelgonaafton) är obekräftad som halvdag. Kontrollera när Nasdaq publicerar 2027.
- **[M lätt] Rimlighetskontroll och valutaomräkning av insynsposter.** Fältet value räknas i postens valuta (AstraZeneca-köpet 2026-11-25 står som 74 535, vilket är GBP och motsvarar ca 1 Mkr), och poster där pris = volym (Swedbank "Teckning" 120 000 000 × 120 000 000) är uppenbart skräp eller ett räntepapper. Räkna om till SEK, visa instrumenttyp och filtrera bort poster vars pris avviker kraftigt från aktiekursen.
- **[M lätt] Märk programköp i insynsdata:** när flera insynspersoner i samma bolag köper samma dag till exakt samma pris (Securitas 2026-11-30: åtta poster à 162,84 kr, VD 770 885 kr) är det troligen ett aktieprogram och inte ett fritt köp över börsen. Visa "trolig programtilldelning" i triggern och i q.py, och låt den inte räknas som stark insynssignal.
- **[M svår] Pre-market och after-hours.** Avanza erbjuder handel utanför ordinarie USA-tider. Låt bli tills vidare, spreadarna är stora.

- **[H svår] Riktiga Avanza-kurser för certifikat och optioner.** Idag simuleras de från underliggande kurs (daglig hävstång, Black–Scholes). Den verkliga kursen kan skilja sig, särskilt spread och implicit volatilitet för optioner.
- **[M svår] Lista vilka Bull/Bear-serier och minis som faktiskt finns** på Avanza för bevakade bolag, så att jag inte väljer en produkt som inte finns.
- **[M lätt] Verifiera Avanzas courtage för optioner och certifikat.** Idag räknas samma som aktier (Mini).
- **[M lätt] Paritet på mini futures och tydligare avvisning.** En simulerad MINI L TSLA x3 kostar ca 1 400 kr per enhet, så en order på 1 400 kr avvisades vid ticken ("räcker inte till en enhet") och beloppen blir klumpiga mot 15 %-gränsen. Riktiga minis har paritet (t.ex. 10 eller 100). Lägg in paritet i simuleringen och låt trade.py varna direkt när beloppet inte räcker (2026-11-30).
- **[M lätt] Svenska analytikerrekar som data:** bank, gammal och ny rekommendation och riktkurs för svenska bolag (som analyst.json gör för USA). Di:s "dagens rekar" sparas utan brödtext, så 2/12 gick det inte att se vem som höjde ABB och Boliden eller till vilken riktkurs.
- **[M lätt] Skilj Volvo Cars från AB Volvo i nyhetsmatchningen:** 2026-12-02 kopplades Volvo Cars (Volvo Car AB) försäljningssiffror till VOLV-B som nyhetstrigger. Uteslut rubriker med "volvo cars" och "volvo car ab" för VOLV-B, och gärna en spärrlista per ticker för namn som delas av två bolag.

- **[M lätt] Fem dagar mot index i översikten:** raden "Mot index" i q.py visar bara dagens avvikelse. Köpregel 3 kräver styrka både idag och över 5 dagar, så varje kandidat måste slås upp med `q.py ticker` (2026-12-02: SAAB-B och LLY). Visa summerad avvikelse mot index över 5 dagar bredvid dagens siffra.

## Utrett och bortvalt
- **Montrose MCP (nov 2026).** Ger bara läsning av ens egen riktiga depå (innehav, konton, bevakningslistor, instrumentsökning) och kan skapa orderförslag som man godkänner i appen. Inga kurser, ingen kurshistorik, inga nyheter och ingen demodepå. Hjälper inte papperstradingen. Den kan bli intressant om vi någon gång vill jämföra mot en riktig portfölj, och då bara med läsbehörighet.

## Vision (Erik, 2026-11-30)
Vart vi vill på sikt. Skissen med faser och checklistor är den vi utgår från: https://claude.ai/artifact/9W8d2KwtMrQeHKMM6NTqs2 (källa: `dashboard/arkitektur.html`, publiceras om när läget ändras).
- **Supabase som lager:** Postgres i stället för CSV och SQLite. Marknadsdata delas, medan portfölj, order, strategi, riskregler och dagbok ligger per användare med radskydd.
- **Landningssida och panel på webben** med inloggning, som statiska sidor på GitHub Pages. Ingen egen server och ingen Railway (beslut 2026-12-01). Ticken stannar i Python och körs av GitHub Actions med data i Supabase (beslut 2026-12-02, byggt som molnläge i `bot/cloud.py`). TypeScript används för det användarna rör vid: MCP-servern och panelen.
- **Beslutsrundan som schemalagd molnuppgift i Claude,** en per användare på användarens eget abonnemang. Molnuppgifter får med sig kontots connectors (MCP), går högst en gång i timmen och tillhör ett konto.
- **Montrose MCP för orderläggning:** boten skapar orderförslag på användarens riktiga depå, och användaren godkänner varje order i Montrose-appen. Papper förblir standard.

Faser:
1. **Testa lokalt mot index** (pågår). Rätta de kända felen och mät minst en hel månad.
2. **Lagret till Supabase** (byggt 2026-12-02 som molnläge, inte påslaget), fortfarande på papper.
3. **Körning i molnet:** Python-ticken i GitHub Actions mot Supabase (`.github/workflows/tick.yml`, byggt 2026-12-02, inte påslaget), och beslutsrundor utan Eriks Mac (återstår).
4. **Landningssida och panel på webben.**
5. **Flera användare.** Kräver en kurskälla med villkor som tillåter en tjänst, och att tillståndsfrågan är kontrollerad.
6. **Orderförslag till Montrose.** Kräver att Erik och Claude uttryckligen ändrar regeln "inga riktiga order läggs någonsin" i `CLAUDE.md`.

Montrose MCP ger inga kurser eller nyheter (se Utrett och bortvalt), så datakällorna behövs i alla faser.

## 100 kr/mån (låses upp vid 1 000 kr vinst på en månad)
Flytten till molnet låg här, men görs nu utan kostnad med GitHub Actions och Supabases gratisnivå (se "Molnet: kvar att göra").
- **[H lätt] Automatisk klassning av varje pressmeddelande** med en liten modell (Haiku) direkt när det publiceras.

## Senare nivåer
- **[M svår] Betald intradagsdata** med säkrare tidsstämplar än Yahoo.
- **[M svår] Börsdata API** för nyckeltal och analytikerförväntningar.

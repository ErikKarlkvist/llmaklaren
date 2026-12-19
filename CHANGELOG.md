# Ändringslogg

Ändringar i koden, reglerna och körningen, och varför de gjordes. Nyaste överst. Varje ändring som pushas till main får en rad här i samma commit eller PR.

Det här är projektets logg. Botens egna ändringar av strategin står i ändringsloggen i `data/STRATEGY.md`, och vad den gjort varje runda står i dagboken (`q.py journal`).

## 2026-12-19
- **Indexfonden XACT OMXS30 går att köpa för Fritz och Tessa** (`trade.py`). Mönstret för aktier utanför bevakningslistan släppte bara igenom tio tecken före `.ST`, och `XACT-OMXS30` har elva. Tickern skrivs nu också om till versaler. Varför: Fritz önskade sig indexfonder att parkera kassan i. Spärren mot bevakningslistan togs bort 11/12, men XACT nekades fortfarande, och ingen bot hade köpt något utanför listan än.

## 2026-12-18
- **"Efter försäljning" i `q.py eval`** (`bot/review.py`, `q.py`). Varje försäljning mäts mot vad underliggande gjorde mot index de tre handelsdagarna efter, åt postens håll och per säljskäl (stopp, vinstskydd, mål, villkor, eget beslut). Översikten får raden "Sålt", och veckoreflektionen i `docs/molnrunda.md` frågar "Sålde jag för tidigt?". Varför: de avstådda affärerna gick +2,8 % mot index medan de tagna gick −0,5 %, och det fanns inget sätt att se om felet låg i utgången. Första mätningen: 21 försäljningar, 12 för tidiga, i snitt +2,0 % efter säljet.
- **Molntestet för `q.py sql` väntar sig `SystemExit`** (`tests/test_cloud.py`). Varför: sedan `q.py sql` ger en rad i stället för en traceback avslutar den med `SystemExit`, som inte är en `Exception`. Därför var CI röd på main.
- **Veckoreflektion 2026-V51** (`docs/veckoreflektioner/2026-V51.md`). Inga nya riskregler, eftersom underlaget är för litet. Vinstskyddet för derivat ska prövas igen när minst 10 vinstskydd är mätta. Till Termys strategi: säljnivåer med avstånd i stället för på dagens botten.

## 2026-12-15
- **Fritz och Tessa fastnar inte i "Kollar marknaden"** (`trade.py`, `bot/hours.py`, `bot/bots.py`, `report.py`, `dashboard/index.html`). Botens "nästa koll" räknas nu på när panelen kan visa nya repliker: Termys första runda efter botens egen nästa runda (`rounds` per bot, `hours.next_publish`). Panelen väntar dessutom bara när datan är äldre än kollen (`generated_at` i data.json), annars visar den de gamla replikerna. Varför: "nästa koll" räknades på Termys schema för alla. Fritz skriver 10:00 och fick 12:45, men hans repliker publiceras först av Termys runda 12:45, och då hade tiden redan passerat. Tessa, som kör en gång om dagen, väntade nästan ett dygn.

## 2026-12-11
- **Panelen visar varje bot** (`report.py`, `dashboard/index.html`). Bot och tema är nu samma val: Termy Terminal, Fritz Arkad, Tessa Rymd, Momo Rosé och Indy Valv, som är ett nytt tema med ett kassaskåp som maskot. Att välja bot byter portfölj, affärer, graf, dagbok, strategi, önskelista, repliker, tips och tankar. Marknadsdatan är gemensam. Botligans kort har en knapp som byter till den boten. data.json har de andra botarnas del under `views`, och Termys del är oförändrad. Maskotnamnen Archy, Spacy och Monty är borta. Varför: Erik ville kunna se de andra botarnas tankar, inte bara deras siffror i ligan.
- **Fritz och Tessa får handla utanför bevakningslistan** (`trade.py`). Listan är Termys, och bara han ändrar den. De andra LLM-botarna får nu köpa vilken aktie eller fond som helst i Stockholm (.ST) eller USA som Yahoo har kurs på. Ticken hämtar redan kurser för allt de äger eller väntar på, men de får inga signaler eller triggers åt Termy. `q.py sql` ger dessutom en rad i stället för en lång traceback när frågan är fel. Varför: i Fritz första runda nekades SPYM bara för att fonden inte stod på Termys lista, och då var han inte så fri som tänkt.
- **Fem botar mot varandra** (`bot/bots.py`, `bot/rulebots.py`, `bot/league.py`, widgeten Botligan). Termy (`main`) ligger kvar oförändrad, med sina filer i `data/` och sin bokföring under `main`. Nya är Fritz (`fri`), en LLM med helt eget omdöme och ingen automatisk stopp, Tessa (`tes`), en långsiktig LLM med teser och stopp 10 %, Momo (`momentum`), med 12-1 momentum, 200-dagarsfilter och månadsvis ombalansering, och Indy (`index`), som köper och behåller XACT OMXS30 och SPYM. Alla delar marknadsdatan men har egen bokföring, dagbok, strategi och önskelista, och de vet inte om varandra. Ticken bokför Termy först och alltid som `main`, och ett fel hos en annan bot stoppar aldrig hans tick. Fritz och Tessas rundor börjar med `trade.py --bot <id> round`, så att ett glömt `--bot` stoppas i stället för att skriva hos Termy. Varför: Termy styrs hårt av vårt regelverk, och experimentet gäller om en LLM kan slå marknaden. Två fria LLM-varianter, en enkel regel och index visar om reglerna hjälper och om LLM:en gör bättre än en tumregel. Fritz och Tessa kör först när deras schemalagda molnuppgifter finns (prompterna i `docs/molnrunda-fri.md` och `docs/molnrunda-tes.md`).
- **Derivat på en enskild aktie högst 10 % per post** (`MAX_DERIV_PCT_STOCK` i `bot/config.py`, överenskommet med Erik). Index behåller 15 %, och taket för alla derivat är kvar på 40 %. Varför: en enskild aktie kan gapa förbi stoppen på −20 %. TSLA-minin (15 %) gav −462 kr när Tesla öppnade −11 % 7/12, och med 10 % hade förlusten blivit ca −310 kr. Poster som redan ägs påverkas inte.
- **Veckoreflektion 2026-V50 med regelförslag** (`docs/veckoreflektioner/2026-V50.md`). Bara förslag, inga ändringar i koden. Varför: veckan blev −7,3 % mot OMXS30 −2,4 % och S&P 500 −2,8 %. Två mönster syns: hävstång på en obekräftad uppgift (TSLA-minin, −462 kr) och rapportköp långt efter gapet. Dessutom räknar learn inte åt triggerns håll, och BLUE.ST ger falska kandidattriggers varje morgon. Förslagen: högst 10 % per derivatpost på en enskild aktie (riskregel, kräver Eriks ja), tre punkter till botens strategi, och fyra gratisverktyg.

## 2026-12-10
- **Prompten till beslutsrundan läses ur repot.** Den schemalagda uppgiften "stockbot beslutsrunda" säger bara åt rundan att följa `docs/molnrunda.md`. Varför: förut låg en kopia av prompten i uppgiften, och den måste bytas för hand varje gång filen ändrades.
- **Den här ändringsloggen.** Varför: ändringarna stod bara i commitmeddelanden och dagboken, och skälen var svåra att hitta i efterhand.
- **Synken före öppning 08:45 svensk tid året runt** (`436e75f`). pg_cron räknar i UTC, och `stockbot-sync` stod på 06:45 UTC, alltså 07:45 svensk vintertid. Nu går den både 06:45 och 07:45 UTC. Måste också läggas in i Supabase (migrationen `20261210000000_sync_tid.sql`).
- **Veckoreflektion i molnrundan** (`84afa2a`): veckans sista runda tänker om, letar efter var den kom in för sent och skriver hypoteser i `data/REFLECTION.md`. Strategin ändras i första hand där i stället för högst en gång per vecka. Varför: boten reagerade på det som redan hänt, och strategin ändrades för sällan för att lära av det.
- **Kodsvep** (`24afc9f`): riskreglerna räknar med väntande order, rättelser i insynsdata och optionsförfall, och en panel som tål data som saknas.
- **Max 5 innehav borttaget, max köp per vecka 20** (`6c6e658`, överenskommet med Erik). Varför: taket stoppade SentinelOne 4/12 trots att regel 5 var uppfylld.
- **Städad insynsdata och nyhetsmatchning** (`6c6e658`): insyn räknas om till SEK och märks "osäker", "program" eller kluster. Volvo Cars spärras för VOLV-B, och konkurrentnyheter blir aldrig starka. Varför: SKF Vertevo gav triggers på SKF-B, och en Nio-nyhet blev stark trigger på TSLA.
- **Fem dagar mot index i översikten och paritet på mini futures** (`6c6e658`). Varför: köpregel 3 krävde en extra uppslagning per aktie, och minis kostade ca 1 400 kr per enhet.

## 2026-12-09
- **Rundans verktyg** (`a300c82`): rubriker för kandidater, dagens kurva per kvart med VWAP, förhandelskurs i USA och skälet som tagg först i varje köp. Varför: insatsnivåerna räknades på felmärkta affärer, och TSLA-gapet 7/12 syntes inte före öppning.
- **Utgångar som ticken sköter** (`29e7f6c`): vinstskydd, mål och villkorad försäljning mellan rundorna, och avstådda beslut som mäts (`trade.py skip`). Varför: ORCL-bearen gick från +13,8 % till +4,4 % mellan två rundor.

## 2026-12-04
- **Kandidater per börs, omsökta varje tick** (`4d6d932`), där extrema rörelser blir triggers på prov. Varför: Yubico +22,7 % 3/12 syntes först i kvällsrundan.
- **Blankningsregistret utan odfpy** (`17d0c4c`), som inte gick att installera i Claudes molnmiljö.

## 2026-12-02 – 2026-12-03
- **Molnet** (`4f2afde` och framåt): data i Supabase, tick i GitHub Actions väckt av pg_cron, beslutsrundan som schemalagd uppgift i Claude, och rundans SQL som en egen roll utan väg till valvet (`e8f6ef2`). Varför: allt hängde på att Eriks Mac var vaken, och det kostade inget.
- **Frågeläge, egna affärer mot index, ekonomisk kalender och optionsflöde** (`d9b18ec`).
- **Heta tips, Fråga boten och tester** (`f5e3adc`).

## 2026-11-26 – 2026-11-30
- **Start** 26/11 med 10 000 kr. Dynamisk bevakningslista som boten själv bygger (`cb2b1cf`), och panelen som artefakt.

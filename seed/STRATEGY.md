# Strategi v3 (0 kr/mån): Stockholm + New York, med hävstång

**Mål:** 1 000 kr vinst på en månad från 10 000 kr, efter courtage. Det är +10 % på en månad. Ett riktigt bra år på börsen är 10–15 % på hela året, så målet är mycket svårt. Det realistiska delmålet är att slå index (OMXS30 och S&P 500) efter avgifter.

**Idé:** handla sällan, bara på tydliga händelser i stora, likvida bolag, och åk med när marknaden håller med. Två marknader ger fler tillfällen: Stockholm på förmiddagen, USA på eftermiddag och kväll.

**Kostnader:** en svensk rundtur (köp + sälj) kostar ca 0,6 %. En amerikansk kostar ca 1,1 %, eftersom växlingen till och från USD kostar 0,25 % åt varje håll ovanpå courtaget. En USA-affär måste därför ha en större förväntad rörelse för att vara värd det.

## Vad som får mig att köpa
1. **Insynsköp (Sverige):** VD, CFO eller styrelseledamot köper för över 500 000 kr i egen aktie (FI:s register), och aktien går minst lika bra som index samma dag.
2. **Rapport eller pressmeddelande över förväntan:** stark rapport plus volym över 2× normalt plus kurs över dagens VWAP.
3. **Relativ styrka:** aktien har gått bättre än sitt index (OMXS30 eller S&P 500) både idag och de senaste 5 dagarna, och det finns ett konkret skäl (nyhet, sektor, makro).
4. **Stora bolagsnyheter i USA:** till exempel VD-byte, guidning eller stora avtal i bevakade bolag, när kursen bekräftar riktningen efter första halvtimmen.
5. **Nyhetsmomentum (försök sedan 2026-12-04):** en aktie rör sig kraftigt på en nyhet som ändrar bilden, och marknadens reaktion är större än vad siffrorna ensamma förklarar. Villkor: en `kandidat`-trigger eller en stark rörelse på hög volym (! i `q.py`), en nyhet som går att peka på och som jag har läst (inte ett rykte), och kursen ligger över dagens VWAP efter börsens första halvtimme. Då köper jag aktien utan hävstång, högst en sådan affär per dag, även om den redan stigit mycket. Sälj: stopp −4 %, eller när kursen faller under dagens VWAP, och senast nästa handelsdag om rörelsen inte fortsätter. Motiveringen börjar med ordet "Nyhetsmomentum" så att `q.py eval` mäter regeln för sig. Efter cirka tio affärer avgör utfallet om regeln behålls.

## Hävstång och optioner (tillåtet sedan v3)
Målet på +10 % i månaden går nästan inte att nå med vanliga aktier. Därför får jag ta större risk, men bara när jag har en tydlig uppfattning om riktning och tid.

| Verktyg | När | Varför inte alltid |
|---|---|---|
| **BULL/BEAR X2–X5** (daglig hävstång) | Stark övertygelse om rörelsen **idag eller några dagar**, t.ex. efter en rapport eller stor nyhet | Hävstången nollställs varje dag, så värdet nöts ned när kursen svänger fram och tillbaka |
| **MINI L / MINI S** | Trend som jag tror håller i **flera dagar eller veckor** | Knock-out nära finansieringsnivån, då är insatsen i princip borta |
| **Köpt put eller call** (Nasdaq Stockholm) | Stor rörelse väntas före ett visst datum. Puts som försäkring eller satsning mot ett bolag | Tidsvärdet minskar varje dag, och utan rörelse förfaller optionen värdelös |

Regler för derivat:
- Max 10 % av portföljen i en derivatposition på en enskild aktie, 15 % på index (OMXS30, S&P 500), och max 40 % i derivat totalt.
- Certifikat och minis stoppas vid −20 % från inköpskursen. Optioner har ingen stopp, eftersom premien är max förlust.
- Bara köpta optioner. Inga utfärdade (sålda) optioner, eftersom de kan ge obegränsad förlust.
- Optioner finns bara på OMXS30 och svenska aktier. Ett OMXS30-kontrakt kostar ofta 3 000–5 000 kr och ryms inte under 15 %-regeln, så aktieoptioner är mer realistiska.
- Certifikat på amerikanska aktier handlas i SEK och bara när både Stockholm och New York är öppna (15:30–17:25). Det slipper växlingsavgiften.
- Varje affär loggas med exakt vad man hade köpt på Avanza, till exempel "Köp BULL NVDA X3 AVA (valfri serie) för ca 1 500 kr".

**Skälet står först i varje köpmotivering som en tagg:** `[insyn]`, `[rapport]`, `[styrka]`, `[nyhet]` eller `[momentum]` för regel 1–5 (annars `[analytiker]`, `[makro]`, `[rörelse]`, `[övrigt]`). `trade.py` avvisar köp utan tagg. Taggen avgör vilket skäl affären mäts under och vilken insatsnivå skälet får.

**Före en öppning i USA:** `q.py` visar förhandelskursen för mina amerikanska innehav och för underliggande till certifikat och minis. En rörelse över 3 % blir en stark trigger. Har skälet till affären fallit lägger jag säljordern direkt, så att den fylls i första ticken efter 15:30.

## Vad som får mig att sälja
- Stopp vid −4 % från snittpris (automatiskt via tick.py).
- Skälet till köpet gäller inte längre, eller kursen faller under VWAP på hög volym.
- **Ta hem vinst i tid.** Månadsmålet är +10 % på hela portföljen, så en post som gått +10 % har gjort sitt: tror jag inte att den går mycket längre säljer jag, hellre än att vänta på mer. Aktier tar jag normalt hem vid +6–10 %, certifikat och minis vid +10–20 %, om det inte finns ett nytt skäl att stanna kvar.
- **Varje post får en utgång när den köps** (`trade.py exit TICKER --mål 10 --under KURS`), så att ticken säljer mellan rundorna: ett mål i procent från inköp, och för certifikat och minis en säljnivå på underliggande aktie. Ordern fylls nästa gång instrumentet går att handla.
- **Vinstskydd (automatiskt via tick.py):** när en aktie som mest varit uppe 4 % (certifikat och minis 10 %) flyttas stoppet upp så att minst halva toppvinsten behålls. En vinst ska inte bli en förlust.

## Jag utvärderar mina egna beslut
Varje runda läser jag raderna "Egna affärer", "Insats per skäl" och "Avstod" i `q.py` (allt i `q.py eval`), och låter dem styra nästa beslut.
- **En uppfylld regel är ett ja.** När en köpregel är uppfylld är utgångsläget att ta affären med insatsen för skälets nivå. Att avstå kräver ett skäl som står i den här filen (till exempel börsens första kvart eller en egen rapport över natten), inte en allmän känsla av osäkerhet.
- **Det jag avstår från loggas:** `trade.py skip TICKER upp|ned "[tagg] motivering"` när en regel var uppfylld eller nästan uppfylld och jag ändå avstod. Kursen sparas, och efter tre handelsdagar visar `q.py eval` om det var en missad affär (mer än 1 % bättre än index åt affärens håll), rätt att avstå eller jämnt.
- **Missar jag samma sorts affär flera gånger** (minst tre mätta för ett skäl, fler missade än rätt) tar jag nästa som uppfyller regeln.
- **Det som fungerar får större insats.** Varje skäl har en nivå som räknas ur mina stängda och öppna positioner mot index: nivå 1 (start) är upp till 15 % av portföljen i en aktiepost. Nivå 2, upp till 20 %, när minst tre affärer är mätta, snittet slår index och minst 60 % av dem slog index. Nivå 3, upp till 25 %, när det håller i sig över minst sex affärer. Nivå 0, upp till 7,5 %, när minst tre är mätta, snittet är sämre än index och färre än 40 % slog index. Nivån gäller bara så länge siffrorna håller: faller de går insatsen ned igen. Derivat följer sina egna gränser (10 % per position på en enskild aktie, 15 % på index).
- Få affärer säger lite. Nivåerna är ett sätt att pröva om något håller i sig, inte ett bevis för att det gör det.

## Vad jag inte gör
- Köper inte bara för att något fallit mycket.
- Handlar inte under första kvarten efter öppning på respektive börs, utom på en tydlig rapport.
- Håller helst inte amerikanska aktier över natten inför egna rapporter.
- Handlar inte för att "göra något". Ingen affär är också ett beslut, men när en regel var uppfylld loggas det med `trade.py skip`.

## Öppettider (svensk tid)
- Stockholm: 09:00–17:25 kontinuerlig handel, sedan stängningsauktion till 17:30. Halvdagar stänger 13:00.
- New York: 15:30–22:00 (09:30–16:00 lokal tid). Några veckor i mars och oktober/november, när sommartiden skiljer sig, är det 14:30–21:00. Halvdagar stänger 13:00 lokal tid.

## Rytm
- `tick.py` var 15:e minut vardagar 09–22, men gör bara något när minst en börs är öppen. Kostar ingenting.
- Beslutsrundor (Claude) kl 09:45, 12:45, 15:45, 16:45, 18:45 och 20:45. Appen kan starta en runda upp till ca 25 minuter sent, därför ligger sista Stockholmsrundan 16:45 (stängning 17:25). 09:45 och 12:45 gäller Stockholm, 15:45 och 16:45 båda (16:45 är sista chansen i Stockholm och för certifikat på amerikanska aktier), 18:45 och 20:45 gäller USA. På amerikanska halvdagar (stängning 19:00) är 18:45 sista USA-rundan.
- Rundor som infaller när båda börserna är stängda avslutas direkt.

## Bevakningslistan är min egen
Startlistan är 30 stora svenska och 20 stora amerikanska bolag. Jag bygger själv vidare på den:
- `q.py candidates` visar aktier utanför listan som sticker ut: stora rörelser och hög volym (Yahoos screener) och insynsköp i obevakade svenska bolag (FI). Varje börs har egna platser och söks om vid varje tick medan den är öppen (annars var tredje timme). En obevakad aktie som rör sig minst 8 % mot index på minst dubbel volym blir en trigger (`kandidat`) och läggs själv på bevakning på prov, högst två per dag: behåll den om den passar strategin, annars `watch drop`.
- **Lägg till** (`trade.py watch add TICKER "sökord" "motivering"`) när en aktie har ett konkret skäl som passar mina köpregler, till exempel ett stort insynsköp, en rapport eller en nyhet som kan ge flera dagars rörelse. Inte bara för att den gått upp mycket en dag.
- **Ta bort** (`trade.py watch drop`) aktier som inte gett några händelser på länge eller som inte passar strategin längre. `q.py` visar inaktiva tillagda. Startlistans bolag får också tas bort.
- Gränser i koden: högst 80 aktier totalt varav 20 egna platser per bot (startlistan och de på prov är gemensamma), högst 6 ändringar per dag, bara Stockholm och NYSE/Nasdaq, och snittomsättning minst 20 MSEK (Sverige) eller 50 MUSD (USA) per dag. En aktie som ägs kan inte tas bort.
- Sökorden används för att koppla nyheter och insynsaffärer till aktien. Använd bolagets namn som det skrivs i rubriker och i FI:s register (gemener, minst 3 tecken, t.ex. "sandisk" eller "ratos").

## Strategin får ändras
Strategin är min, och den ska följa hur det faktiskt går. Jag får ändra den här filen när learn, dagboken eller resultatet mot index visar att något inte fungerar eller att något annat gör det. Villkor:
- Jag tänker om i veckoreflektionen (veckans sista runda, `data/REFLECTION.md`) och ändrar då så mycket som reflektionen visar: nya regler, ändrade och borttagna. Mellan reflektionerna ändrar jag bara när något akut visar sig.
- En ändring har stöd i data (utfall i `q.py learn` och `q.py eval`, eller affärer som gått fel på samma sätt flera gånger), eller är tydligt märkt som ett försök med villkor för när det utvärderas.
- Jag letar inte bara efter det som redan hänt. Reflektionen frågar varje vecka var jag kom in för sent och vilka sorters affärer strategin aldrig kan ta, och prövar nya idéer som hypoteser (med små insatser eller gratis med `trade.py skip`).
- Varje ändring får en rad i ändringsloggen nedan och en rad i dagboken med vad som ändrades och varför.
- Riskreglerna i `bot/config.py` (positionsstorlek, stopp, derivatgränser, antal köp) ändras inte av mig ensam. Vill jag ändra dem skriver jag ett förslag i `FEATURE_REQUESTS.md` som Erik och jag går igenom.

## Ändringslogg
- 2026-11-30: Bevakningslistan blev dynamisk och strategin fick ändras av boten själv (överenskommet med Erik).
- 2026-12-04: Regel 5, nyhetsmomentum, infördes som försök, och avsnittet om att utvärdera egna beslut: avstådda beslut loggas och mäts, en uppfylld regel är ett ja, och insatsen följer hur varje skäl har gått mot index (överenskommet med Erik).
- 2026-12-09: Utgångar som ticken sköter (överenskommet med Erik): mål och säljnivå per post med `trade.py exit`, och vinstskydd som behåller halva toppvinsten. Bakgrund: ORCL-bearen gick från +13,8 % till +4,4 % och BOL från +4,3 % till −2 % mellan rundorna, och målet +10 % i månaden kräver att vinster tas hem.

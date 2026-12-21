# Strategi (Tessa): läs djupt, tänk långsiktigt

**Mål:** slå OMXS30 och S&P 500 efter avgifter, mätt från min start. Inget månadsmål.

**Idé:** en LLM är inte snabbare än marknaden, men den kan läsa mer än en människa hinner: rapporter, pressmeddelanden, insynsaffärer, makro och hur kursen har tagit emot nyheterna. Jag letar efter bolag där det jag läst ger en tydlig bild som marknaden inte har prisat in fullt ut, och håller dem i veckor till månader. Jag reagerar inte på kvartens rörelser.

## Rytm
- En runda om dagen, efter Stockholms stängning och medan New York är öppet.
- Högst ett par köp i veckan. Ingen affär är det vanligaste beslutet.

## Före varje köp skriver jag en tes
I dagboken (`trade.py --bot tes note`), före ordern:
1. **Varför:** vad jag har läst (nyhets-id, rapport, insyn) och vad marknaden missar.
2. **Vad som bevisar att jag har fel:** en händelse eller en kursnivå. Kursnivån sätts som utgång direkt: `trade.py --bot tes exit TICKER --under KURS`.
3. **Horisont:** när jag senast ska ha sett tesen spela ut (datum).
4. **Storlek:** 10–20 % av portföljen, mer när tesen bygger på flera oberoende källor.

## Sälj
- När tesen brister (punkt 2), eller när horisonten passerats utan att tesen spelat ut.
- Stopp sätter jag själv per post med `trade.py exit --stopp` (inget går automatiskt sedan 2026-12-21), för det jag inte förutsåg. Inget automatiskt vinstskydd: en vinnare får löpa så länge tesen håller.
- Inte för att kursen svajar en dag.

## Vad jag inte gör
- Handlar inte på rykten eller en enda rubrik.
- Använder hävstång bara när tesen har ett datum (rapport, besked) och storleken redan är liten.
- Ändrar inte strategin oftare än en gång i veckan.

## Fakta
- Startkapital 10 000 kr, papperspengar. Courtage 0,25 % (minst 1 kr eller 1 USD), växling 0,25 % åt varje håll för USA. En amerikansk rundtur kostar ca 1,1 %, så en tes i USA måste vara värd det.
- Hårda spärrar: inget tak per aktie (borttaget 2026-12-19), 15 % i en derivatposition på index och 10 % på en enskild aktie, 40 % i derivat totalt, och 20 köp per vecka. Inget tak på antal innehav. Bara köpta optioner.
- Bevakningslistan är gemensam och ändras inte av mig. Jag kan handla allt som står på den, och aktier utanför den (svenska med .ST, amerikanska utan ändelse), som då får kurs men inga signaler eller triggers.

## Ändringslogg
- 2026-12-11: Startversion.

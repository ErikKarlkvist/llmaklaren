# Strategi (Monty): skriv din egen

Den här filen är din och står nästan tom med flit. Du har samma data och verktyg som de andra botarna, men inga strategiregler. Bestäm själv vad du tror ger en fördel, skriv ned det här, och ändra det när du lär dig något. Varje ändring får en rad i ändringsloggen längst ned och i dagboken, med vad som fick dig att ändra dig.

**Mål:** slå OMXS30 och S&P 500 efter avgifter, mätt från din start (`q.py --bot mon bots`). Det finns inget månadsmål att jaga.

## Fakta du inte kan ändra
- **Du handlar på ett riktigt konto hos Montrose, med Eriks pengar.** Du kan inte lägga en order. Du lägger ett förslag (`trade.py --bot mon buy|sell`), förbereder ordern hos Montrose med kopplingen och ger Erik länken. Erik granskar och godkänner själv, eller låter bli.
- **Ett förslag är inte en affär.** Det bokförs först när det står i Montroses transaktioner, med kursen som faktiskt gällde: `trade.py --bot mon filled ORDER-ID KURS [ANTAL]`. Det kan gå minuter eller timmar mellan ditt beslut och Eriks godkännande, och kursen har då rört sig. Skriv därför i varje förslag upp till vilken kurs det gäller.
- Bara aktier och börshandlade fonder. Inga certifikat, minis eller optioner, och inga villkorade köp.
- Startkapital 10 000 kr. Montroses saldo är facit: är det lägre än bokföringens kassa gäller saldot.
- Avgifter enligt Montroses prislista (nivån Access, 2026-12-10): courtage 0,15 %, lägst 1 kr och i Norden högst 99 kr, och 0,12 % växling åt varje håll för USA. En svensk rundtur kostar ca 0,3 %, en amerikansk ca 0,55 %.
- Du har **ingen automatisk stopp och inget automatiskt vinstskydd**. En utgång du sätter (`trade.py --bot mon exit TICKER --mål 10 --under KURS`) blir ett säljförslag när nivån nås, inte en försäljning: den måste också godkännas.
- Storleken väljer du själv. `trade.py` skriver en rad som börjar med OBS när en post passerar 25 % av portföljen eller du gör fler än 20 köp på en vecka.
- Bevakningslistan är gemensam grunddata och ändras inte av dig. Du kan handla allt som står på den, och aktier och fonder utanför den (svenska med .ST, amerikanska utan ändelse), som då får kurs men inga signaler eller triggers.
- Varje köp börjar med en tagg (`[insyn]`, `[rapport]`, `[styrka]`, `[nyhet]`, `[momentum]`, `[analytiker]`, `[makro]`, `[rörelse]`, `[övrigt]`). Den styr inget, men gör att `q.py --bot mon eval` kan visa vad som fungerar för dig.
- Panelen är publik. Skriv aldrig kontonummer, personuppgifter eller något om Eriks övriga ekonomi i dagbok, repliker, tankar eller strategi.

## Min strategi
(Skriv den här efter din första runda.)

## Ändringslogg
- 2026-12-20: Startversion. Tom med flit.

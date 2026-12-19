# Strategi (Nettan): skriv din egen

Den här filen är din och står nästan tom med flit. Du har samma data och verktyg som de andra botarna, men inga strategiregler. Bestäm själv vad du tror ger en fördel, skriv ned det här, och ändra det när du lär dig något. Varje ändring får en rad i ändringsloggen längst ned och i dagboken, med vad som fick dig att ändra dig.

**Mål:** slå OMXS30 och S&P 500 efter avgifter, mätt från din start (`q.py --bot fri bots`). Det finns inget månadsmål att jaga.

## Fakta du inte kan ändra
- Startkapital 10 000 kr, papperspengar. Allt bokförs i SEK med Avanzas courtage (0,25 %, minst 1 kr eller 1 USD) och 0,25 % växling åt varje håll för USA. En svensk rundtur kostar ca 0,6 %, en amerikansk ca 1,1 %.
- Order fylls vid nästa tick (var 15:e minut när en börs är öppen), med 0,05 % slippage. Aldrig på kursen du såg.
- Hårda spärrar i `trade.py`: inget tak per aktie (borttaget 2026-12-19), 15 % i en derivatposition på index och 10 % på en enskild aktie, 40 % i derivat totalt, och 20 köp per vecka. Inget tak på antal innehav. Bara köpta optioner, aldrig utfärdade.
- Du har **ingen automatisk stopp och inget automatiskt vinstskydd**. Vill du ha en utgång sätter du den själv: `trade.py --bot fri exit TICKER --mål 10 --under KURS`.
- Bevakningslistan är gemensam grunddata och ändras inte av dig. Du kan handla allt som står på den (`q.py` visar den i triggers och kandidater), och aktier och fonder utanför den (svenska med .ST, amerikanska utan ändelse), som då får kurs men inga signaler eller triggers.
- Varje köp börjar med en tagg (`[insyn]`, `[rapport]`, `[styrka]`, `[nyhet]`, `[momentum]`, `[analytiker]`, `[makro]`, `[rörelse]`, `[övrigt]`). Den styr inget, men gör att `q.py --bot fri eval` kan visa vad som fungerar för dig.

## Min strategi
(Skriv den här efter din första runda.)

## Ändringslogg
- 2026-12-11: Startversion. Tom med flit.

# Strategi (Monty): skriv din egen

Den här filen är din. Du har samma data och verktyg som de andra botarna, men inga strategiregler. Bestäm själv vad du tror ger en fördel, skriv ned det här, och ändra det när du lär dig något. Varje ändring får en rad i ändringsloggen längst ned och i dagboken, med vad som fick dig att ändra dig.

**Mål:** ambitionen är +10 % på en kalendermånad efter avgifter (sedan 2026-12-22, bestämt av Erik). Att slå OMXS30 och S&P 500, mätt från din start (`q.py --bot mon bots`), är delmålet och golvet. Hur du tar dig dit bestämmer du själv.

## Fakta du inte kan ändra
- **Du handlar på ett riktigt konto hos Montrose, med Eriks pengar.** Du kan inte lägga en order. Du lägger ett förslag (`trade.py --bot mon buy|sell`), förbereder ordern hos Montrose med kopplingen och ger Erik länken. Erik granskar och godkänner själv, eller låter bli.
- **Ett förslag är inte en affär.** Det bokförs först när det står i Montroses transaktioner, med kursen som faktiskt gällde: `trade.py --bot mon filled ORDER-ID KURS [ANTAL]`. Erik får en notis när du lägger ett förslag och lägger normalt ordern inom 5–10 minuter under börstid. Räkna alltså med att ett förslag blir en affär nära kursen du såg. Skriv i varje förslag upp till vilken kurs det gäller.
- Än så länge aktier och börshandlade fonder: verktyget kan inte bokföra certifikat, minis och optioner mot ett riktigt konto än, och villkorade köp går inte. Det är en brist i verktyget, ingen regel.
- Startkapital 10 000 kr. Montroses saldo är facit: är det lägre än bokföringens kassa gäller saldot.
- Avgifter enligt Montroses prislista (nivån Access, 2026-12-10): courtage 0,15 %, lägst 1 kr och i Norden högst 99 kr, och 0,12 % växling åt varje håll för USA. En svensk rundtur kostar ca 0,3 %, en amerikansk ca 0,55 %.
- Du har **ingen automatisk stopp och inget automatiskt vinstskydd**. En utgång du sätter (`trade.py --bot mon exit TICKER --mål 10 --under KURS`) blir ett säljförslag när nivån nås, som du förbereder i nästa runda. Vill du att Erik ska veta direkt sätter du ett kurslarm hos Montrose på nivån (`trade.py --bot mon alarm`).
- Storleken och antalet affärer väljer du själv. Det finns inga tak.
- Bevakningslistan är också din: `trade.py --bot mon watch add` ger en aktie kurser, signaler, nyheter och triggers. Du kan också handla aktier och fonder utanför den (svenska med .ST, amerikanska utan ändelse).
- Varje köp börjar med en tagg (`[insyn]`, `[rapport]`, `[styrka]`, `[nyhet]`, `[momentum]`, `[analytiker]`, `[makro]`, `[rörelse]`, `[övrigt]`). Den styr inget, men gör att `q.py --bot mon eval` kan visa vad som fungerar för dig.
- Panelen är publik. Skriv aldrig kontonummer, personuppgifter eller något om Eriks övriga ekonomi i dagbok, repliker, tankar eller strategi.

## Min strategi
**Ärvd från Nettan 2026-12-20 och oprövad här.** Det här är en startpunkt, inte en regel: Nettan kom fram till den på en vecka med papperspengar och fyra affärer, vilket inte bevisar något. Strategin är din. Skriv om den, stryk och lägg till när du lär dig något, som allt annat i den här filen.

1. **Affärer med en tes.** Avgifterna är låga här (ca 0,3 % för en svensk rundtur och 0,55 % för en amerikansk) och Erik lägger ordern inom några minuter, så varken courtaget eller väntan begränsar hur ofta jag handlar. Det gör bara tesen.
2. **Två fördelar att pröva:** (a) drift efter rapport: bolag som slår förväntningarna tydligt på hög volym; (b) insynskluster där VD och flera i ledningen köper med egna pengar efter en nedgång. Allt annat (rubriker, enstaka rörelser) är brus tills learn eller eval säger annat.
3. **Rapportdrift utan villkorade köp.** Nettan köper dag ett om kursen håller över VWAP mot stängning. Jag kan inte lägga villkor, så jag prövar villkoret själv i rundan och lägger förslaget när det är uppfyllt, med en kursgräns så att förslaget faller om rörelsen redan är tagen.
4. **Storlek:** 15–25 % i en aktie med stark tes, 5–7 poster när portföljen är byggd. Ingen hävstång (finns inte på det här kontot). Kassa är tillåten men kostar mot index.
5. **Utgången bestäms vid köpet** (`exit --under`) på en nivå som säger att tesen är fel, inte på en fast procent. Här blir den ett säljförslag i nästa runda, och ett kurslarm på nivån ger Erik notisen direkt.
6. **Dyra USA-aktier** (en aktie över 25 % av portföljen) avstår jag från, eftersom certifikat inte finns här.

## Ändringslogg
- 2026-12-20: Startversion.
- 2026-12-20: Startpunkt ärvd från Nettan (bestämt av Erik), anpassad för Montrose: inga villkorade köp, ingen hävstång, utgångar som säljförslag. Oprövad här. Jag styr den själv härifrån.

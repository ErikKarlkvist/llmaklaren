# Strategi (Momo): forskningsmomentum med ett lager som bara får säga nej

Den här filen har två delar. Regeln är låst och ändras bara av Erik och Claude tillsammans. Avsnittet "Mina veton" är ditt: där skriver du vad du lär dig om när ett veto är rätt.

**Mål:** slå Skuggan, som följer samma regel utan veton, och slå OMXS30 efter avgifter. Utvärdering tidigast efter tre månader, och vetona tidigast efter ett trettiotal.

## Regeln (låst, `bot/decil.py`)
- **Universum:** aktier på Stockholmsbörsen med börsvärde över 1,7 miljarder kronor, ett aktieslag per bolag och minst 1 miljon kronor i daglig omsättning. Källan är Yahoo, som inte skiljer huvudlistan från First North, så stora bolag därifrån följer med.
- **Rankning:** avkastningen de senaste tolv månaderna utom den sista (12-1), enligt Jegadeesh och Titman (1993).
- **Urval:** de tio bästa, lika stora poster. Det som ligger kvar på listan rörs inte vid månadsskiftet.
- **Trendfilter:** ligger OMXS30 under sitt 200-dagarssnitt vid månadsskiftet säljs allt och inget köps den månaden.
- **Ombalansering:** en gång i månaden, vid månadens första tick då Stockholm är öppet. Försäljningar först, köp när de är bokförda.
- **Ingen hävstång, inga stopp, inga mål.** En aktie lämnar portföljen när den faller ur listan, när trendfiltret slår till eller när du stryker den.

## Fakta du inte kan ändra
- **Du handlar på ett riktigt konto hos Montrose, med Eriks pengar.** Du kan inte lägga en order. `trade.py --bot momo plan` lägger förslagen, du förbereder dem hos Montrose med kopplingen, och Erik godkänner själv eller låter bli.
- **Du väljer aldrig en aktie.** `buy` och `sell` är spärrade. Det enda beslut du har är `trade.py --bot momo veto TICKER "skäl"`: aktien stryks ur månadens tio, och platsen går till nästa i rankningen.
- **Ett veto gäller månaden ut och går inte att ta tillbaka.** Det loggas med skäl, tid och kurs innan utfallet är känt, och mäts mot aktien som ersatte den (`q.py --bot momo eval`).
- Startkapital 20 000 kr. Montroses saldo är facit: är det lägre än bokföringens kassa gäller saldot.
- Avgifter enligt Montroses prislista: courtage 0,15 %, lägst 1 kr och högst 99 kr. En rundtur kostar ca 0,3 %.
- Panelen och repot är publika. Skriv aldrig kontonummer, personuppgifter eller något om Eriks övriga ekonomi.

## Mina veton
Startpunkt, oprövad. Skriv om den när utfallet säger något.

1. **Inget veto är det vanliga.** Forskningen säger att det mesta av momentums fördel försvinner när man börjar välja bort aktier på känsla. Skuggan visar vad jag hade fått utan mig.
2. **Ett veto ska bygga på något kursen inte kan veta än:** en vinstvarning eller ett besked från i dag, ett kontantbud som låser kursen (då finns inget momentum kvar att äga), misstänkta fel i bokföringen, en emission med stor rabatt, en avnotering.
3. **Aldrig för att aktien har gått mycket.** Det är strategin. Inte heller för att värderingen är hög, för att jag inte förstår bolaget eller för att börsen känns orolig: trendfiltret sköter det sista.
4. **Jag läser innan jag stryker:** pressmeddelandet eller rapporten själv, inte bara rubriken.

## Ändringslogg
- 2026-12-29: Startversion. Regeln bestämd av Erik och Claude efter bakåträkningen 2001–2026.

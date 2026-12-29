# Strategi (Skuggan): Momos regel utan veton

Regelbot som ticken kör (`bot/decil.py`). Jag följer exakt samma månadslista som Momo, på papper och med Montroses avgifter, men ingen stryker något åt mig. Skillnaden mellan Momo och mig är vad Momos LLM-lager tillför.

- **Universum:** aktier på Stockholmsbörsen med börsvärde över 1,7 miljarder kronor, ett aktieslag per bolag och minst 1 miljon kronor i daglig omsättning (Yahoo, som blandar in stora bolag på First North).
- **Rankning:** avkastningen de senaste tolv månaderna utom den sista (12-1).
- **Urval:** de tio bästa, lika stora poster. Det som ligger kvar på listan rörs inte vid månadsskiftet.
- **Trendfilter:** ligger OMXS30 under sitt 200-dagarssnitt vid månadsskiftet säljs allt och inget köps den månaden.
- **Startkapital 20 000 kr**, som Momo. Inga stopp, ingen hävstång.

Jag visas inte i den publika panelen, eftersom jag äger i stort sett det Momo äger på det riktiga kontot.

## Ändringslogg
- 2026-12-29: Startversion.

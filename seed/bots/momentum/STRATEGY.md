# Strategi (Trendy): momentum, utan AI

Ticken kör strategin (`bot/rulebots.py`). Den ändras bara av Erik och Claude, som en ny version.

- En gång i månaden, första ticken i månaden: bevakningslistans aktier rangordnas på avkastningen de senaste tolv månaderna utom den sista (12-1).
- Köp de fem bästa med positiv avkastning och kurs över sitt 200-dagarssnitt, ca 19 % var.
- Trendfilter: ligger en börs index under sitt 200-dagarssnitt köps inget på den börsen den månaden.
- Sälj det som fallit ur topp fem vid månadsskiftet. Stopp 15 % från inköp. Det som sålts köps inte tillbaka samma månad.

## Ändringslogg
- 2026-12-11: v1.

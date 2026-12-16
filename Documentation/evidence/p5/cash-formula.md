# Formula de numerar: ipoteză, protocol și rezultat (2026-12-16)

Candidatul **2.0.0**, aprobat de utilizator și testat o singură dată pe 2026-12-16. Protocolul a intrat în Git înainte ca
vreun randament să fie legat de indicatorii noi (`41e0189`), iar programul testului înainte de rulare (`45d98c7`).
Publicația lunară rămâne pe 1.7.0. Din decembrie 2026, formula este [urmărită lunar](cash-tracking.md), în paralel și fără bani
reali.

## Pe scurt

**Rezultatul testului: nedecis.** Pe 2017–2022, cea mai bună cincime a depășit-o pe cea mai slabă cu 0,12% pe lună, după
costuri. Însă t este 0,54, mult sub pragul de 2, deci câștigul nu se poate deosebi de noroc. Formula nu intră în producție și
nu este un semnal de cumpărare ([detalii](#rezultatul-testului-2026-12-16)).

Ipoteza: în același sector, companiile care **produc mult numerar** și **cresc fără să blocheze mult capital nou** au
randamente mai bune decât celelalte.

Ambii indicatori vin din situația fluxurilor de numerar, pe care o depune orice companie. Formula se poate calcula
pentru 98% din companiile generale. La formula actuală, numai 7% din scoruri au toți cei șapte indicatori.

## Formula

```text
Numerar  = flux de numerar din exploatare / active totale
Creștere = (profit net − flux din exploatare − flux din investiții) / active totale
Scor     = percentila în sector a mediei dintre percentila Numerar și percentila Creștere inversată
```

- Profitul și fluxurile acoperă ultimele 12 luni. Activele sunt din ultimul bilanț depus.
- **Numerar mare este bine.**
- **Creștere mică este bine.** Indicatorul urcă atunci când profitul nu ajunge în cont sau când compania cheltuie mult
  pe investiții și achiziții. Este forma din fluxuri a „creșterii activelor operaționale nete” din literatură.
- Cei doi indicatori au ponderi egale și se compară numai în interiorul sectorului.
- O companie căreia îi lipsește unul dintre numere nu primește scor. Nu primește zero.
- Băncile, asigurătorii, REIT-urile și celelalte companii financiare rămân în afara formulei, pentru că la ele fluxul din
  exploatare înseamnă altceva.

Definiția exactă, cu conceptele SEC, este în
[cash_formula.py](../../../research-engine/src/quant_research/cash_formula.py).

## De ce aceasta

| Sursa | Ce a găsit |
|---|---|
| [Landier, Simon, Thesmar 2015][capacity], cercetători la fondul CFM; cele mai mari 500 de companii din SUA, 1990–2013 | Din patru strategii, numai fluxul de numerar raportat la active are un efect care nu se explică prin întâmplare. Raport randament/risc (Sharpe) 0,50–0,56 |
| [CFM 2016][cfm]; 1.500 de companii, 1990–2012 | Același indicator: Sharpe 1,2, peste rentabilitatea activelor (0,46) și a capitalului (0,55) |
| [Ball și alții 2016][ball]; 1963–2014 | Profitabilitatea pe bază de numerar anticipează randamentele mai bine decât cea contabilă, inclusiv la companiile mari |
| [Chen, Welch 2026][chen]; companiile mari, după 2005 | Din 170 de semnale, profitabilitatea pe bază de numerar este prima: 0,66% pe lună între extreme. Value și Momentum nu mai au efect |
| [Hirshleifer și alții 2004][noa]; 1964–2002 | Companiile ale căror active operaționale cresc mult au apoi randamente mai slabe |

Perechea „profitabilitate + investiții reduse” este și miezul modelelor academice folosite azi ca reper
([Hou, Xue, Zhang 2015][q]).

### Cum a fost ales al doilea indicator

Am comparat 22 de indicatori lângă primul, pe randamentele publice ale lui [Jensen, Kelly și Pedersen][jkp], 1990–2016. Datele
de după 2016 au fost eliminate la citire, ca să nu atingă perioada testului. Regula: cel mai bun rezultat în cazul cel
mai slab (două perioade, două ponderări), dintre indicatorii netestați încă în proiect și disponibili la cel puțin 90%
din companii.

| Lângă Numerar | Sharpe, cazul cel mai slab | Decizia |
|---|---|---|
| Randamentul numerarului liber (FCF / capitalizare) | 1,09 | Face parte din formula actuală, deja testată pe 2017–2022 |
| **Creșterea activelor operaționale nete** | **1,07** | **Ales** |
| Nivelul activelor operaționale nete | 0,98 | Mai slab și cere datoria totală, care lipsește la multe companii |
| Creșterea investițiilor (capex) | 0,96 | Mai slab |
| Finanțarea externă redusă | 0,83 | Mai slab |
| Creșterea activelor totale | 0,78 | Mai slab |
| Surpriza de profit | 0,59 | Mai slab |

Valorile sunt după eliminarea expunerii la piață. Tabelul complet:
[public-factors-20261216.json](public-factors-20261216.json).

## Ce arată datele noastre, fără randamente

72 de luni, 2017–2022 ([cash-signals-20261216.json](cash-signals-20261216.json)):

| Verificare | Rezultat |
|---|---|
| Companii generale cu scor | 97,9% în medie (403 pe lună); minimul lunar 96,6% |
| Legătura dintre cei doi indicatori | 0,06: aproape independenți, deci se completează |
| Creșterea din fluxuri față de cea din bilanțuri | corelație 0,79, la cele 38% din companii care le au pe amândouă |
| Stabilitatea rangurilor | 0,93 după o lună, 0,63 după șase |
| Cea mai bună cincime | 81 de companii, din care 14% se schimbă lunar |

Clasamentul nu depinde mult de detalii. Măsurat separat, pe 12 luni, are corelația 0,97 cu varianta raportată la activele
de anul trecut și 0,96 cu cea în care cheltuiala de cercetare se adaugă înapoi la numerar. De aceea aceste variante nu se
testează.

## Ce știm împotriva ei

- **Istoricul bun nu garantează nimic.** Pe aceleași date publice, o aproximare a formulei actuale arăta chiar mai bine
  în 2005–2016 (Sharpe 1,0 față de 0,75), dar pe 2017–2022 formula noastră nu a avut putere predictivă.
- **Efectul real poate fi mult mai mic.** După corecția pentru noroc, Chen și Welch estimează numai 0,06% pe lună pentru
  cele mai bune semnale.
- **Al doilea indicator este nesigur la companiile foarte mari.** O măsură înrudită, creșterea activelor, a adus acolo
  0,1–0,3% pe lună după 2005, fără semnificație statistică. Ales din 22, istoricul lui este și el flatat.
- **Câștigul vine mai ales din evitarea companiilor slabe.** În 2005–2016, cele mai bune treimi au depășit piața cu 1,2% pe
  an, iar cele mai slabe au rămas în urmă cu 2,6%.
- **Perioada 2017–2022 nu mai este neatinsă.** Știm deja că Quality, o familie înrudită cu primul indicator, a avut cel mai
  bun IC (+0,017, nesemnificativ). Am văzut și rezultate publicate care acoperă acești ani. Un rezultat bun ar fi un prim
  filtru, nu o dovadă.

**Cât ar putea aduce.** Partea de cumpărare a depășit piața cu 1,2–2,5% pe an înainte de 2017, la ponderare după capitalizare.
Din acești bani se scad costurile (aproximativ 0,3% pe an la 10 bps) și taxele.

## Protocolul testului

1. **O singură rulare** pe 2017–2022 (72 de luni), cu formula de mai sus, fără variante. Anii 2023–2026 rămân închiși.
2. **Companiile:** membrii S&P 500 și Nasdaq-100 de la acea dată, profil general, clasa principală, sectoare cu minimum cinci
   companii. Acoperirea se măsoară față de companiile generale. Randamentele sunt cele din panoul P4, cu cumpărare la
   deschiderea următoare. O companie fără rând în panou (0,2% din scoruri) nu intră.
3. **Măsura principală:** diferența lunară de randament dintre cea mai bună și cea mai slabă cincime.
   - Cea mai bună cincime are scorul de cel puțin 0,80, cea mai slabă sub 0,20. Ponderile sunt egale și se refac lunar.
   - Costul este de 10 bps din valoarea fiecărei tranzacții și se scade pentru ambele cincimi, ca pentru cineva care o cumpără
     pe prima și o vinde în lipsă pe a doua.
   - t este cel folosit deja în proiect (`hac_mean`, HAC cu 6 decalaje).
   - „Media companiilor scorate” este media simplă a randamentelor lor, fără costuri.
4. **Verificări:** programul de test rulează întâi numai cu scoruri amestecate la întâmplare și intră în Git înainte de rularea
   reală. După ea, o a doua implementare recalculează rezultatul, care se scrie oricare ar fi el.
5. **Numai descriptiv:** IC-ul pe 6 luni, top 20, fiecare indicator separat, anii, sectoarele și comparația cu indicele.

| Rezultat | Condiția | Ce urmează |
|---|---|---|
| **Trece** | media pozitivă cu t ≥ 2; pozitivă și pe 2017–2019, și pe 2020–2022; cea mai bună cincime, după costuri, peste media companiilor scorate | Validare o singură dată pe 2023–2024, cu pragul fixat înainte, apoi urmărire fără bani reali |
| **Nedecis** | media pozitivă, dar lipsește cel puțin una dintre celelalte condiții | Nicio schimbare în producție și niciun ban. Se poate cere mai mult istoric |
| **Respinsă** | media zero sau negativă | Formula se abandonează, fără variante pe 2017–2022 |

### De ce nu IC-ul pe 6 luni

Din 1.000 de scoruri aleatoare care se schimbă la fel de lent, 7% ating t ≥ 2 la IC-ul pe 6 luni și numai 3% la diferența
lunară ([noise-check-20261216.json](noise-check-20261216.json)). Ferestrele de 6 luni se suprapun, deci t-ul lor pare mai
sigur decât este.

### Cât poate arăta testul

| Diferența reală dintre extreme | Șansa de a trece t ≥ 2 în 6 ani | În 18 ani |
|---|---|---|
| 0,31% pe lună, ca în 2005–2016 | 35% | 73% |
| 0,15% pe lună, jumătate | 13% | 27% |

Rezultatul cel mai probabil este deci „nedecis”, chiar dacă formula are valoare.

## Ce ar crește șansa de a afla răspunsul

Opțiuni pentru mai târziu, niciuna necesară pentru test:

- **Mai mult istoric.** [Sharadar][sharadar] vinde pentru uz personal membrii S&P 500, prețurile și fluxurile de numerar din 1998,
  inclusiv companiile delistate: 69 USD pe lună. Ar adăuga 1999–2016, adică de trei ori mai multe luni. Licența cere ștergerea
  datelor la încheierea abonamentului (rezultatele pot fi păstrate) și permite serviciilor AI numai extrase.
- **Companiile medii.** În studiul din 2015, același indicator a avut un Sharpe aproape dublu la companiile de pe locurile
  501–1500 (0,88–1,1 față de 0,50–0,56). Ar cere un univers mai larg.

## Decizia utilizatorului

- [x] Se implementează și se testează formula după acest protocol, o singură dată (2026-12-16).

## Implementarea (2026-12-16, înainte de rulare)

Modulul de cercetare `quant_research.cash_formula` calculează scorurile și testul. Nu atinge baza de date, aplicația sau
modelul publicat. Verificările de mai jos nu au legat niciun scor real de randamente:

| Verificare | Rezultat |
|---|---|
| Definițiile mutate din scriptul protocolului (`41e0189`) în modul | Identice, rând cu rând |
| Scorurile recalculate de a doua implementare ([cash_formula_check.py](cash_formula_check.py)) | 29.045 din 29.045 identice |
| Testul pe 1.000 de amestecări ale scorurilor | Media −0,067% pe lună, adică aproape exact costul (0,070%). t ≥ 2 în 1,3% din cazuri |
| Raportul de probă, recalculat de a doua implementare | Aceleași valori |
| Testele Python | 959 trecute; 72 sărite, cele ale bazei de date |

**O singură corecție față de scriptul din protocol.** Companiile cu medii egale primesc acum același rang, cum cere definiția.
Înainte, eroarea de rotunjire a calculatorului le ordona la întâmplare. Se schimbă 18% din scoruri, cu cel mult 0,08, și 0,8%
din cea mai bună cincime.

## Rezultatul testului (2026-12-16)

Rulat o singură dată, din commitul `45d98c7`, pe 72 de luni și 403 companii pe lună. Cifrele complete sunt în
[cash-formula-test-20261216.json](cash-formula-test-20261216.json).

| Condiția din protocol | Rezultat | Îndeplinită |
|---|---|---|
| Cea mai bună minus cea mai slabă cincime, după costuri, pozitivă | +0,124% pe lună | da |
| t ≥ 2 | 0,54 | **nu** |
| Pozitivă pe 2017–2019 | +0,020% pe lună | da |
| Pozitivă pe 2020–2022 | +0,228% pe lună | da |
| Cea mai bună cincime, după costuri, peste media companiilor scorate | +0,144% pe lună | da |

**Verdict: nedecis.** Lipsește o singură condiție, dar este cea care deosebește un efect de noroc. A doua implementare a
recalculat valorile din tabel și IC-ul și a obținut același rezultat.

### Cum se citește

- **Testul nu confirmă și nu infirmă.** Intervalul de 95% merge de la −0,33% la +0,58% pe lună. Cuprinde și zero, și efectul
  din 2005–2016 (0,31%).
- **A fost mai puțin precis decât am estimat.** Eroarea standard este 0,23% pe lună, nu 0,20%. Șansa de a trece era deci de
  11–28%, nu de 13–35%.
- **Numai cu cumpărare,** cea mai bună cincime a adus 13,9% pe an după costuri, față de 11,6% la media companiilor scorate și
  11,9% la piața americană. Și această diferență poate fi noroc: t = 1,14 și 1,09.
- **Din 1.000 de amestecări, 6% au ieșit cel puțin la fel de bine.** Comparația este însă prea blândă. Companiile care
  produc mult numerar tind să se miște împreună, iar un scor amestecat nu are acest risc comun: diferența lui oscilează cu
  4,0% pe an, față de 6,8% la cel real. De aceea decide t.

### Numai descriptiv

| | Medie pe lună | t |
|---|---|---|
| Cea mai bună minus cea mai slabă cincime, înainte de costuri | +0,19% | 0,83 |
| Numai Numerar, după costuri | +0,23% | 0,67 |
| Numai Creștere inversată, după costuri | −0,07% | −0,28 |
| Cea mai bună cincime peste piața americană, după costuri | +0,17% | 1,09 |
| Top 20 peste media companiilor scorate, după costuri | +0,31% | 1,52 |

- **IC pe 6 luni:** +0,034, cu t = 2,02. Este primul model evaluat al proiectului cu IC pozitiv; pe companiile generale, 1.11.0
  avea −0,028. Însă 7% din scorurile aleatoare ating t ≥ 2 la această măsură, motiv pentru care protocolul nu o folosea la
  verdict.
- **Pe ani,** după data scorului: +0,02% (2017), +0,52%, −0,48%, +0,03%, +0,88% și −0,22% (2022) pe lună.
- **Pe sectoare,** de la +1,00% (Health Care) la −0,60% (Materials). Cu câteva companii pe sector, diferențele pot fi numai zgomot.
- **Costul:** 0,4% pe an pentru fiecare cincime, față de 0,3% estimat.

Nicio cifră din tabel nu justifică o altă formulă. „Numai Numerar”, de exemplu, ar fi o variantă aleasă după rezultat.

### Ce urmează

Conform protocolului, nimic nu se schimbă în producție și nu se investesc bani. Formula rămâne înghețată, iar 2023–2026 rămân
închiși. Opțiunile declarate înainte de test, recalculate cu zgomotul măsurat; limita de jos presupune jumătate din efectul
publicat:

| Aceeași formulă, pe alte date | Șansa de a trece t ≥ 2 | Observații |
|---|---|---|
| Companii mari, 1999–2016 | 22–61% | Al doilea indicator a fost ales pe date publice din 1990–2016, deci acești ani nu sunt independenți |
| Companii medii (locurile 501–1500), 2017–2022 | 21–56% | Ani care nu au intrat în alegerea formulei |
| Companii medii, 1999–2022 | 56–98% | Cele mai multe date, cu aceeași rezervă pentru anii până în 2016 |

Cifrele pentru companiile medii folosesc raportul randament/risc din [studiul din 2015][capacity], înainte de costuri, deci sunt
orientative.

**Recomandarea:** companiile medii, cu formula neschimbată și un protocol nou, scris înainte. Abonamentul [Sharadar][sharadar] cu tot
istoricul (69 USD pentru o lună) conține companiile americane active și delistate, deci ar acoperi toate cele trei rânduri.

- [x] Decizia utilizatorului (2026-12-16): deocamdată nu se cumpără date, deci acest test este amânat.
- [x] Decizia utilizatorului (2026-12-16): formula este urmărită în paralel cu cea publicată ([reguli](cash-tracking.md)).

## Limite

- Costurile nu includ taxele și nici împrumutul titlurilor vândute în lipsă.
- Piața americană este cea a lui [Ken French][french], pe luni calendaristice. Formula cumpără la prima deschidere din lună.
- Formula acoperă numai companiile generale. Dacă trece, locul companiilor financiare în clasament se decide separat.
- Compararea în interiorul sectorului face testul mai precis, dar cine numai cumpără poate pierde din câștig prin ea
  ([Ehsani, Harvey, Li 2023][sector]). Forma portofoliului se discută numai dacă formula trece.
- Cumpărarea de titluri financiare intră în fluxul din investiții, deci apare drept capital blocat.
- După alegerea formulei, am afișat companiile de la extreme pentru o singură dată (2019-12-31). Formula nu s-a schimbat
  după aceea, în afară de completarea conceptelor SEC lipsă.
- O primă rulare a simulării cu scoruri aleatoare a inclus și ferestre care se termină în 2023. Nu a atins indicatorii noi, iar
  cifrele de aici vin din rularea corectată.

## Reproducere

```powershell
$env:PYTHONPATH = "research-engine/src"
.\research-engine\.venv\Scripts\python.exe Documentation/evidence/p5/cash_signals.py local-backups/p4/sec/bundles-20261211 local-backups/p4/scores/dev-1.11.0-20261216
.\research-engine\.venv\Scripts\python.exe Documentation/evidence/p5/public_factors.py local-backups/p5/public
.\research-engine\.venv\Scripts\python.exe Documentation/evidence/p5/noise_check.py local-backups/p4/returns/dev-1.11.0-20261216/panel.csv
```

Scorurile, proba cu scoruri amestecate și testul:

```powershell
$python = ".\research-engine\.venv\Scripts\python.exe"; $d = "local-backups/p5/cash-formula"
$panel = "local-backups/p4/returns/dev-1.11.0-20261216/panel.csv"; $market = "local-backups/p5/public/french_market.zip"
$inputs = "local-backups/p4/scores/dev-1.11.0-20261216/inputs"; $sec = "local-backups/p4/sec/bundles-20261211"
& $python -m quant_research.cash_formula scores --bundles $sec --inputs $inputs --output $d/scores.csv
& $python -m quant_research.cash_formula shuffle --scores $d/scores.csv --seed 20261216 --output $d/scores-shuffled.csv
& $python -m quant_research.cash_formula test --scores $d/scores-shuffled.csv --panel $panel --market $market --output $d/report-shuffled.json
& $python -m quant_research.cash_formula test --scores $d/scores.csv --panel $panel --market $market --output $d/report.json
& $python Documentation/evidence/p5/cash_formula_check.py scores $sec $inputs $d/scores.csv
& $python Documentation/evidence/p5/cash_formula_check.py result $d/scores.csv $panel $d/report.json
```

Fișierele publice nu sunt în Git; adresele lor sunt în [public_factors.py](public_factors.py). Randamentele lui Jensen, Kelly și Pedersen
au licența CC BY-NC 4.0, iar aici apar numai statistici calculate din ele.

[capacity]: https://www.aeaweb.org/conference/2016/retrieve.php?pdfid=21020&tk=BGQnasd4
[cfm]: https://arxiv.org/abs/1601.04478
[ball]: https://www.anderson.ucla.edu/documents/sites/about/clubs/asam/6-Accruals-cash-flows-and-operating-profitability.pdf
[chen]: https://arxiv.org/abs/2607.06502
[noa]: https://econwpa.ub.uni-muenchen.de/econ-wp/fin/papers/0412/0412001.pdf
[q]: https://econpapers.repec.org/RePEc:oup:rfinst:v:28:y:2015:i:3:p:650-705.
[jkp]: https://jkpfactors.com/
[sector]: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3959116
[french]: https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html
[sharadar]: https://sharadar.com/subscribe

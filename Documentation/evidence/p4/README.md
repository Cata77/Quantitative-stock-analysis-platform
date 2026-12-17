# P4 — Dovezi

## Inventarul datelor (2026-12-09, numai citire)

Baza locală, interogările din [inventory.sql](inventory.sql), rulate pe 2026-12-09. Nimic nu a fost
scris în bază. Scopul: ce istoric există deja pentru un backtest și ce lipsește pentru punctul de
decizie din P4.

### Ce avem

| Date | Sursă | Interval stocat | Acoperire |
|---|---|---|---|
| Prețuri brute (SIP) | Alpaca `daily-prices-sip-raw` | 2025-08-01 – 2026-12-08 | 518 instrumente |
| Prețuri ajustate (split + dividend) | Alpaca `daily-prices-sip-split_dividend` | câte o fereastră de ~260 de sesiuni pe vintage; cel mai recent (2026-12-09): 2025-11-25 – 2026-12-08 | 512 din 518 complete |
| Raportări SEC (10-K, 10-Q și amendamente) | SEC `companyfacts`, maparea `sec-us-gaap-v3` | depuse 2022-01-03 – 2026-12-01; perioade din 2017 (comparative) | 508 emitenți; 9.974 de raportări |
| FR Y-9C (bănci) | FFIEC, `ffiec-y9c-v2` | 2025-09-30 – 2026-09-30 (5 trimestre) | 19 holdinguri |
| Acțiuni corporative | Alpaca `corporate-actions` | ex-date 2025-06-20 – 2026-11-17 | 408 instrumente cu dividende; 22 de splituri, spin-off-uri și fuziuni |
| Componența indicilor | Wikipedia (S&P 500), API Nasdaq (Nasdaq-100), apoi instantanee publice datate | 2026-08-27 și 2026-09-26, `CURRENT_SNAPSHOT_FORWARD` | numai componența curentă |
| Calendarul sesiunilor | XNYS, XNAS, ARCX, BATS | 2025-08-01 – 2027-01-31 | 376 de sesiuni |
| Instrumente inactive | — | — | 1 (WBD, până la 2026-10-06) |

### Lipsuri în datele curente

- **Prețuri:** 6 instrumente au sesiuni lipsă în vintage-ul 2026-12-09 (260 așteptate). HONA (123
  sesiuni) și FDXF (133) sunt listări recente; WBD (215) și KVUE (234) nu mai au prețuri după 05.10,
  respectiv 30.10; AES (255) și TECH (256) au sesiuni lipsă confirmate de furnizor (`MISSING_SESSION`).
- **SEC:** 10 instrumente nu au raportări în `sec-us-gaap-v3`. Șapte sunt emitenți străini care
  depun 20-F/40-F, nu 10-K/10-Q (ARM, ASML, CCEP, FER, NBIS, PDD, TRI). BLDR, TAP și TTD erau în
  S&P 500 la instantaneul din 2026-08-27, dar nu și la cel din 2026-09-26: au ieșit din indice, nu
  fac parte din universul curent și nu au fost colectate niciodată. Nu este o eroare, ci un exemplu
  de schimbare a componenței pe care un backtest trebuie s-o reconstituie.

### Disponibilitatea în timp a raportărilor

`fundamental_facts.available_at` este data colectării (2026-12-02 pentru `sec-us-gaap-v3`), nu
data publicării, conform regulii că o descărcare nouă nu devine informație observată în trecut.
Tabelul `fundamentals.filings` păstrează însă `filed_date` și `accepted_at` din EDGAR pentru
fiecare raportare. Din 291.116 chei (emitent, metrică, perioadă), 157.322 apar în mai multe
raportări, iar la 13.565 valoarea s-a schimbat ulterior. Valorile originale se pot deci
reconstitui din datele SEC. Folosirea lor într-un backtest cere politica explicită din P4:
disponibilitatea istorică dovedită prin `accepted_at`, versionată, fără rescrierea `available_at`.

### De ce începe istoricul SEC în 2022

Configurarea implicită a colectorului începe în 2010 (`SEC_FILINGS_START_DATE`, implicit
`2010-01-01`), dar toate colectările SEC înregistrate în `operations.job_definitions` au
`startDate` 2022-01-01 (sau 2026-07-01). Este o setare locală, nu o limită a SEC: `companyfacts`
conține faptele XBRL de la începutul raportării XBRL (aproximativ 2009–2011, după mărimea
emitentului).

## Verificarea furnizorului de prețuri (Alpaca, 2026-12-09)

Cereri de citire către `data.alpaca.markets` cu cheile din configurarea proiectului: bare zilnice
`/v2/stocks/bars` (`feed=sip`, `adjustment=raw`) și `/v1/corporate-actions`.

| Verificare | Cerere | Rezultat |
|---|---|---|
| Începutul istoricului | AAPL, 2015-12-01 – 2016-01-15 | prima bară: 2016-01-04 |
| Companii delistate | SIVB, FRC, TWTR, ATVI (2022-06 – 2023-12) | bare până în ultima zi: 2023-03-09, 2023-04-28, 2022-10-27, 2023-10-13 |
| Companii delistate mai vechi | XLNX, CTXS, TIF (2020-06 – 2022-12) | bare până la 2022-02-11, 2022-09-29, 2021-01-06 |
| Simbol schimbat | FB și META, ianuarie 2021 | răspunde numai META, cu istoricul de dinainte de redenumire |
| Acțiuni corporative vechi | AAPL 2020 și 2016 | splitul 4:1 din 2020-08-31; 4 dividende în 2016 |

Limite:
- Istoricul are aproximativ 11 ani: din ianuarie 2016 până azi.
- Identitatea se face după simbol. Un simbol refolosit de altă companie poate amesteca istorii, așa
  că legătura trebuie verificată (de exemplu prin CUSIP-ul din acțiunile corporative).
- Notele de licență ale dataseturilor locale spun că nu sunt un dataset de cercetare istorică
  licențiat; termenii Alpaca pentru această utilizare rămân de verificat. Verificați la 2026-12-10:
  [Termenii Alpaca](#termenii-alpaca-pentru-cercetarea-istorică-2026-12-10).

## Concluzii pentru punctul de decizie

1. **Raportări:** disponibile gratuit la SEC, cu data publicării, inclusiv pentru companiile
   delistate (EDGAR păstrează emitenții vechi). Cer recolectarea de la 2010 și adăugarea CIK-urilor
   foștilor membri ai indicilor.
2. **Prețuri și acțiuni corporative, inclusiv delistări:** Alpaca, din ianuarie 2016. Cu un an de
   inițializare pentru Momentum, prima dată de scor este ianuarie 2017. Rezultă aproximativ 119
   luni până în noiembrie 2026, sub pragul de 180 de luni al validatorului. Decizie necesară: un
   prag de ~10 ani sau o sursă licențiată de prețuri mai vechi.
3. **Componența istorică a indicilor:** lipsește complet și nu are încă o sursă. Este singura piesă
   fără soluție; urmează evaluarea surselor (gratuite reconstruite vs licențiate, cu costuri).
4. **Calendarul** începe în 2025-08 și trebuie extins (sursă de ales).
5. **FR Y-9C:** 5 trimestre; FFIEC publică istoricul, de verificat ca format și acoperire.

## Sursele pentru componența istorică (2026-12-09)

Evaluare din paginile publice ale furnizorilor și surselor, citite pe 2026-12-09. Prețurile și
condițiile se reverifică la cumpărare. Paginile FMP (403), S&P DJI (403) și Nasdaq IR (403) nu au
putut fi citite.

### Surse plătite

| Furnizor | Produs | Preț afișat | S&P 500 istoric | Nasdaq-100 istoric | Delistate | Acces | Condiții |
|---|---|---|---|---|---|---|---|
| [Norgate Data](https://norgatedata.com/stockmarketpackages.php) | US Stocks Platinum | 346,50 USD / 6 luni; 630 USD / 12 luni | da, din 1957 (din rezumatul [tabelelor de conținut](https://norgatedata.com/data-content-tables.php), de confirmat) | da, din 1990 (idem) | da, și prețurile lor (din 1990) | aplicație Windows + Python numai pe Windows | [EULA](https://norgatedata.com/subscribe/eula.php): numai uz personal, necomercial; datele se șterg la expirare (rezultatele derivate, ca backtesturile, se pot păstra); conținutul brut nu se trimite unui cont AI personal |
| [EODHD](https://eodhd.com/marketplace/unicornbay/spglobal) | Indices Historical Constituents | 29,99 USD / lună | da (de la S&P Global) | **nu** | da | API JSON | numai indici S&P și Dow Jones |
| [Siblis Research](https://siblisresearch.com/data/historical-component-changes/) | History Licence | 378 USD o dată (sau 576 USD / an) | indicii nu sunt numiți | indicii nu sunt numiți | „inclusiv companiile care au ieșit” | fișier Excel | fără mostră; de întrebat furnizorul |
| [FirstRate Data](https://firstratedata.com/fundamental-data/sp500-index-components/) | S&P 500 Index Components | preț unic neafișat; ~60 USD / lună pentru actualizări | din 2000 | **nu** | da | CSV sau API | — |
| [FMP](https://site.financialmodelingprep.com/developer/docs/stable/historical-sp-500) | historical S&P 500 / Nasdaq | nevăzut (403) | endpoint documentat | endpoint documentat | — | API | plan necunoscut |

### Surse gratuite

| Sursă | Indici | Interval | Formă | Licență | Limite |
|---|---|---|---|---|---|
| [Wikipedia: Historical components of the S&P 500](https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500) | S&P 500 | până la 2026-12-04 (2021–2026 citit integral; 2016–2020 neverificat) | dată efectivă, adăugat, scos, motiv | CC BY-SA 4.0 | fără declarație de completitudine; rânduri cu un singur simbol ambigue |
| [Wikipedia: Historical components of the Nasdaq-100](https://en.wikipedia.org/wiki/Historical_components_of_the_Nasdaq-100) | Nasdaq-100 | 2015-12-21 – 2026-10-09, citit integral | dată, adăugat, scos, motiv (reconstituire anuală, pondere minimă etc.) | CC BY-SA 4.0 | idem |
| [unliftedq/index-constitution](https://github.com/unliftedq/index-constitution) | S&P 500, Nasdaq-100 | până la 2026-10-06 / 2026-10-09 | CSV: simbol, intrare, ieșire; evenimente (delistări, schimbări de simbol) | MIT | derivat din Wikipedia; simbolul actual pe tot istoricul (FB apare ca META); date de început fictive (2006-01-01, 1976-07-01) |
| [fja05680/sp500](https://github.com/fja05680/sp500) | S&P 500 | schimbări 2019 – 2026-08-18 | CSV dată/adăugat/scos | MIT | autorul spune că Wikipedia nu are toate schimbările; corecturi de date ulterioare |

Verificări punctuale (agentul de citire): CSV-urile unliftedq coincid cu Wikipedia pe rândurile
verificate din 2016–2026 (de exemplu Nasdaq-100: BBBY scos 2016-12-19; CCEP intrat și EBAY scos
2023-12-18; S&P 500: CIEN/DAY 2026-02-09, FERG/EA 2026-08-05).

### Legătura cu datele noastre

Schimbările recente din Wikipedia explică lipsurile din universul curent:

- KVUE (scos 2026-10-30), AES (scos 2026-12-02) și TECH (scos 2026-12-04) nu mai au tranzacții
  după 2026-10-30, 2026-12-01 și 2026-12-02, confirmat la Alpaca. `MISSING_SESSION` pentru AES și
  TECH este de fapt încetarea tranzacționării, nu o lipsă a furnizorului.
- TWLO (2026-10-06), OKTA (2026-10-30), SN (2026-12-02) și RKT (2026-12-04) au intrat în S&P 500
  după instantaneul nostru din 2026-09-26 și nu există în bază.
- BLDR, TAP și TTD ies între instantaneele 2026-08-27 și 2026-09-26, ca în Wikipedia.

### Concluzie

- Pentru 2016–2026, sursa gratuită (Wikipedia, eventual pornind de la CSV-urile unliftedq) acoperă
  ambii indici cu date efective și motive. Riscurile sunt erorile și omisiunile nedeclarate,
  identitatea numai după simbol și rândurile ambigue. Se poate valida cantitativ: numărul de
  membri la fiecare dată (503 / ~101), potrivirea cu instantaneele noastre și cu delistările
  observate la Alpaca.
- Singura sursă plătită verificată care acoperă ambii indici și prețurile delistatelor dinainte
  de 2016 este Norgate Platinum (630 USD/an). Condițiile ei contează pentru proiect: numai uz
  personal, ștergerea datelor la expirare și interdicția de a trimite conținutul brut unui cont
  AI personal, adică inclusiv acestui agent.
- EODHD și FirstRate nu acoperă Nasdaq-100; Siblis nu își numește indicii.

## Decizii (2026-12-10)

Deciziile utilizatorului pentru punctul de decizie din P4:

- **Componența istorică:** Wikipedia (S&P 500 și Nasdaq-100, CC BY-SA 4.0), cu validare cantitativă
  înaintea folosirii: numărul de membri la fiecare dată, potrivirea cu instantaneele noastre datate și
  cu delistările observate la Alpaca. Norgate nu se cumpără. Validatorul acceptă componența
  reconstituită numai cu raportul de validare (`POINT_IN_TIME_RECONSTRUCTED_VALIDATED`).
- **Pragul de istoric:** aproximativ 10 ani (120 de luni complete, `MIN_HISTORY_MONTHS` în
  `quant_research.validation`), în loc de 180 de luni. Motivul: prețurile Alpaca încep în ianuarie 2016.

Rămâne de verificat: termenii Alpaca pentru folosirea datelor în cercetarea istorică. Verificați la
2026-12-10: [Termenii Alpaca](#termenii-alpaca-pentru-cercetarea-istorică-2026-12-10).

## Simboluri refolosite în istoricul Alpaca (2026-12-10)

Constatat la revizuirea identității membrilor noi (pasul `identity` al publicării lunare): pentru
`SN`, Alpaca întoarce o singură serie continuă din 2016-01-04, atât cu maparea `asof`, cât și cu
tickerul literal. Seria lipește Sanchez Energy (cotații OTC până la 2023-07-28) de
SharkNinja (de la 2023-07-31; CIK 1957132, prima raportare SEC la 2023-03-30). Maparea
`asof` nu separă deci companiile care au folosit același ticker. Concluzie pentru backtest: identitatea
unei serii de prețuri se verifică independent de furnizor, de exemplu cu data primei raportări SEC a
CIK-ului, cu CUSIP-ul din acțiunile corporative și cu salturile de preț la granița dintre emitenți.

## Componența istorică din Wikipedia — prima reconstituire (2026-12-10)

Instrumentul este `quant_research.membership_history` (cu teste în
`research-engine/tests/test_membership_history.py`). Nu scrie în baza de date și nu decide singur
că datele sunt bune. Produce intervalele de membru, schimbările interpretate și un raport de
validare, toate în `local-backups/p4/membership/` (ignorat de Git). Corecturile revizuite stau în
[membership-history-reviews.json](../../../infrastructure/reference-data/membership-history-reviews.json),
fiecare cu dovezi și data revizuirii.

```powershell
$env:PYTHONPATH = "research-engine/src"
$py = ".\research-engine\.venv\Scripts\python.exe"
& $py -m quant_research.membership_history fetch --output local-backups/p4/membership/wikipedia-20261210
& $py -m quant_research.membership_history renames --output local-backups/p4/membership/alpaca-renames-20261210.json --end 2026-12-09
& $py -m quant_research.membership_history build --input local-backups/p4/membership/wikipedia-20261210 --output local-backups/p4/membership/build --renames local-backups/p4/membership/alpaca-renames-20261210.json
```

Pentru aceleași revizii, `fetch --revisions <manifest.json>` le descarcă din nou exact pe acelea.
Cifrele de mai jos sunt cele de după verificarea cu barele Alpaca (secțiunea următoare). Raportul
(`build/validation.json`) are SHA-256 `8f41eda1…6ba2`, iar fișierul de revizuiri folosit are
`6cd1cd75…990d`. Fișierul a primit apoi secțiunile de identitate (vezi legarea de emitenți);
secțiunile citite de reconstituire nu s-au schimbat.

### Surse

Paginile Wikipedia sunt sub licența CC BY-SA 4.0. Au fost descărcate prin API-ul MediaWiki, cu un
User-Agent generic, la 2026-12-10T08:11:53Z. Revizia și SHA-256 sunt ale răspunsului API salvat:

| Pagină | Revizie | Data reviziei | SHA-256 |
|---|---|---|---|
| Historical components of the S&P 500 | [1390040279](https://en.wikipedia.org/w/index.php?oldid=1390040279) | 2026-12-07 | `cd205144…efe5e7` |
| List of S&P 500 companies | [1390039731](https://en.wikipedia.org/w/index.php?oldid=1390039731) | 2026-12-07 | `dbd23b42…11529f` |
| Historical components of the Nasdaq-100 | [1389527503](https://en.wikipedia.org/w/index.php?oldid=1389527503) | 2026-12-04 | `0accdeab…4eabb` |
| List of NASDAQ-100 companies | [1381716526](https://en.wikipedia.org/w/index.php?oldid=1381716526) | 2026-10-24 | `843096df…7aaf2a` |

Schimbările de simbol vin de la Alpaca (`/v1/corporate-actions`, `name_change`, 2016-01-01 –
2026-12-09). Sunt 3549 de schimbări în 44 de răspunsuri, fiecare cu checksum
(`alpaca-renames-20261210.json`, SHA-256 `01270147…20dd`). Furnizorul nu are schimbări de simbol
înainte de 2017-04 și are foarte puține înainte de 2019-10: 2 în 2017, 2 în 2018.

### Metoda

Reconstituirea pornește de la lista curentă, la data reviziei ei, și merge înapoi în timp:

- un rând efectiv în ziua `d` înseamnă că simbolul adăugat e membru din `d`, iar cel eliminat
  până în `d`, exclusiv;
- tabelele Wikipedia folosesc simbolul din ziua respectivă, așa că schimbările de simbol (FB → META)
  se anulează și ele, în ziua efectivă, toate cele dintr-o zi împreună;
- simbolurile when-issued (`HWM.WI` → `HWM`, `VTRSV` → `VTRS`) nu sunt schimbări de simbol: 184 sunt
  ignorate. Una dintre ele a produs singura anomalie a primei rulări (ARNC, 2016-11-01).

Nimic nu se repară în tăcere. În raport intră:

- anomaliile: un simbol adăugat care nu e membru, unul eliminat care încă este, ambiguitățile;
- rândurile fără dată și cele de după data listei;
- rândurile cu o singură parte;
- tickerele cu mai multe companii;
- schimbările aplicate cu CUSIP diferit.

Numărul de companii folosește emitentul, nu simbolul:

- membrii curenți sunt identificați prin CIK (S&P 500) sau prin primele șase caractere CUSIP din
  ISIN (Nasdaq-100);
- foștii membri sunt identificați prin articolul Wikipedia, legat de un membru curent când e același
  articol, altfel prin ticker.

Fiecare perioadă în care numărul de companii diferă de 500 sau 100 se explică automat, cu rândurile
din prima și din ultima ei zi:

- `SPIN_OFF_WINDOW`: adăugare fără eliminare, adică spin-off ținut în indice până la o eliminare;
- `DELAYED_REPLACEMENT`: eliminare urmată de o adăugare fără eliminare;
- `REVIEWED`: perioadă explicată de o revizuire.

### Rezultat

| | S&P 500 | Nasdaq-100 |
|---|---|---|
| Rânduri de schimbare | 416 | 228 |
| Intervale de membru (din 2016-01-01) | 782 (770 de simboluri) | 216 (204 simboluri) |
| Membri curenți cu identificator | 503/503 (CIK) | 101/101 (ISIN) |
| Anomalii | 0 | 0 |
| Instantaneul 2026-08-27 | 503 = 503, identic | 102 = 102, identic |
| Instantaneul 2026-09-26 | 503 = 503, identic | 101 = 101, identic |
| Titluri la sfârșit de lună (131 / 129 de luni) | 503–505 | 101–107 |
| Companii la sfârșit de lună | 500–501 | 100–102 |
| Perioade cu alt număr de companii | 16, toate explicate (15 spin-off, 1 revizuită) | 7, toate explicate (6 spin-off, 1 înlocuire întârziată) |
| Schimbări de simbol aplicate | 48 (26 Alpaca, 22 revizuite) | 6 (2 Alpaca, 4 revizuite) |
| Rânduri corectate | 1 | 3 |
| Rânduri ambigue | 39 cu o singură parte, 7 tickere cu mai multe articole | 20 cu o singură parte, 9 tickere cu mai multe articole |

Pe Nasdaq-100, cele 104–107 titluri din 2016–2017 sunt clase multiple ale acelorași companii:
GOOG/GOOGL, FOX/FOXA, DISCA/DISCK, LBTYA/LBTYK, LMCA/LMCK, BATRA/BATRK. Pe emitenți, numărul este
exact 100 în afara ferestrelor explicate. Ferestrele Nasdaq-100 sunt:

- CEG (2022-02-02 – 2022-12-19, închisă de eliminarea NTES la reconstituire);
- ANSS → TRI (2025-07-17 – 2025-07-28);
- SOLS, VSNT;
- HONA și SPCX (2026-06-29 – 2026-09-14), închisă de eliminarea EA și KHC.

### Corecturi revizuite

Fiecare corectură este verificată cu barele literale Alpaca și cu numele anterioare din SEC:

- **UA → UAA și UA.C → UA, 2016-12-07** (CIK 1336917): clasa A a primit UAA, iar clasa C a preluat
  UA. Barele UA.C acoperă 2016-04-08 – 2016-12-06, iar cele UAA încep la 2016-12-07.
- **Alte 22 de schimbări de simbol, dinainte de 2019-10 sau lipsă la Alpaca**, găsite de verificarea
  cu barele: MHFI → SPGI, TSO → ANDV, COH → TPR, DLPH → APTV, PCLN → BKNG, HCN → WELL,
  QVCA → QRTEA, CBG → CBRE, LUK → JEF, PX → LIN, KORS → CPRI, FOXA → TFCFA, FOX → TFCF, HRS → LHX,
  TMK → GL, BHGE → BKR, SYMC → NLOK, CTRP → TCOM, CBS → VIAC, MYL → VTRS, LB → BBWI, PARA → PSKY.
  Pentru fiecare, barele brute cu tranzacții arată ultima sesiune a vechiului simbol chiar înaintea
  primei sesiuni a noului. Prețul continuă, cu excepția spin-off-urilor din aceeași zi: Delphi
  Technologies la APTV, Victoria's Secret la BBWI.
- **CBS → VIAC, 2020-02-13 (Alpaca), respinsă**: furnizorul o datează cu zece săptămâni mai târziu.
  CBS se oprește la 2019-12-04, VIAC începe la 2019-12-05, iar schimbarea revizuită ține data reală.
- **S&P 500, 2017-07-07, BKR → BHGE**: rândul folosește tickerul de mai târziu. Baker Hughes, a GE
  company, s-a tranzacționat ca BHGE până la 2019-10-17.
- **Nasdaq-100, 2018-12-24 și 2020-04-30, WTW → WLTW**: Willis Towers Watson a fost WLTW până la
  2022-01-10. În 2018–2019, WTW era alt titlu.
- **CUK → CCL, 2026-05-08, respinsă**: este linia de ADR-uri Carnival plc unită în CCL, nu o
  schimbare de simbol a membrului S&P. CCL (CIK 815097, în indice din 1998) se tranzacționează fără
  întrerupere peste dată, iar CUK se oprește la 2026-05-06. Anularea ei ar fi pus CUK în indice
  până în mai 2026, fără ca vreo verificare să observe: instantaneele sunt ulterioare.
- **Nasdaq-100, AVGO, 2016-02-01**: rândul nu are partea eliminată. Motivul din același rând spune
  că titlul Avago a fost înlocuit de Broadcom Limited. Fără corectură, ianuarie 2016 avea 99 de
  companii.
- **S&P 500, 2016-01-01 – 2016-01-19, 499 de companii, perioadă revizuită**: este o refolosire de
  ticker, nu un membru lipsă. ACE Ltd a cumpărat The Chubb Corp și a preluat numele și tickerul CB.
  SEC are numele anterior ACE Ltd până la 2016-01-15, iar barele ACE se opresc la 2016-01-14.
  Setul de simboluri (ACE, CB) este corect. Numai cheia de companie a lui CB, care e Chubb Ltd de
  azi, le unește. Sfârșitul de lună nu este afectat.

Schimbări aplicate verificate fără corectură:

- **FLT → CPAY** (CUSIP diferit): Fleetcor redenumit Corpay. Barele FLT se opresc la 2024-03-22,
  iar cele CPAY încep la 2024-03-25.
- **Schimbările la care noul simbol avea barele altui titlu înainte**, cu preț foarte diferit de cel
  al membrului: META (ETF-ul Roundhill), DOC (Physicians Realty, cumpărat de Healthpeak), BNY, FI,
  GEN, CTRA. Acolo e vorba de refolosirea tickerului, nu de alt titlu al membrului.
- **Cazuri cu preț apropiat**: HCP → PEAK (listat cu o zi înainte de data de procesare) și COR
  (AmerisourceBergen → Cencora) sunt redenumiri cunoscute. O regulă automată după preț nu le
  separă de cazul CCL; de aceea, verificarea rămâne o revizuire.

### Limitări și pașii următori

- **Instantaneele S&P 500 nu sunt independente de Wikipedia.** Ambele vin din
  `datasets/s-and-p-500-companies`, care preia lista Wikipedia. Pentru S&P, verificarea independentă
  este structurală (numărul de companii, anomaliile) și vine din piață: barele Alpaca pe fiecare
  interval, descrise în secțiunea următoare.
  Instantaneele Nasdaq-100 vin din API-ul oficial Nasdaq.
- **Nu există încă instantanee lunare** în baza de date: numai cele din 0827 și 0926. Primul
  instantaneu lunar vine din publicarea din decembrie.
- **Legarea foștilor membri de CIK/CUSIP** este făcută în secțiunea
  [Legarea intervalelor de emitenți](#legarea-intervalelor-de-emitenți-cik-și-cusip-2026-12-10):
  fiecare interval are CIK-ul emitentului, pe perioade când tickerul a trecut la alt emitent.
- **Importul în baza de date** se face în tabele separate de cercetare (V035), descrise în
  [Importul în baza de date](#importul-în-baza-de-date-v035-2026-12-10). `import_mode` rămâne
  neschimbat. Datele derivate din Wikipedia păstrează atribuirea și licența CC BY-SA 4.0.

## Verificarea intervalelor cu barele Alpaca (2026-12-10)

Instrumentul este `quant_research.membership_bars`, cu teste în
`research-engine/tests/test_membership_bars.py`. Fiecare interval de membru trebuie să se vadă în
piață sub tickerul lui din ziua respectivă:

- bare cu tranzacții din prima sesiune până în ultima;
- fără goluri lungi;
- fără salturi de preț care ar trăda două titluri lipite sub același ticker.

Barele sunt închiderile zilnice SIP pentru tickerul literal (`asof=-`), ajustate la split.
Calendarul sesiunilor este dat de barele SPY.

```powershell
& $py -m quant_research.membership_bars fetch --intervals local-backups/p4/membership/build --output local-backups/p4/membership/alpaca-bars-20261210.json.gz --end 2026-12-09
& $py -m quant_research.membership_bars check --intervals local-backups/p4/membership/build --bars local-backups/p4/membership/alpaca-bars-20261210.json.gz --output local-backups/p4/membership/bars-check.json
& $py -m quant_research.membership_bars verify-changes --output local-backups/p4/membership/evidence/symbol-changes-verified-20261210.json
```

`fetch --update` descarcă numai tickerele pe care fișierul existent nu le acoperă. Cele 818 tickere
au 1.457.444 de bare (`alpaca-bars-20261210.json.gz`, SHA-256 `9f9b5536…6ff159` după ultima
completare). Raportul `bars-check.json` are `06b8c184…aa17` după împărțirea intervalelor din
secțiunea despre CIK (`8fd3cd97…344d` înainte).

### Ce a găsit

Prima verificare a semnalat 23 de intervale cu început târziu. Toate erau schimbări de simbol de
dinainte de 2019-10, pe care Alpaca nu le are: tickerul curent nu se tranzacționa la începutul
intervalului (Booking a fost PCLN până la 2018-02-27). Am căutat simbolul vechi. Am verificat apoi
fiecare schimbare pe barele brute: ultima tranzacție a vechiului simbol, prima a noului și prețul
de-a lungul schimbării. Am adăugat 22 de schimbări revizuite (vezi „Corecturi revizuite”).
`verify-changes` le reverifică pe toate 24. Singura semnalare, `NEW_TRADED_BEFORE` la UA.C → UA,
este așteptată: în aceeași zi, UA era clasa A care a primit UAA.

Verificarea a mai găsit două date greșite: CBS → VIAC la Alpaca, cu zece săptămâni mai târziu, și
WTW în loc de WLTW în tabelul Nasdaq-100.

### Rezultat

| | Valoare |
|---|---|
| Intervale verificate | 998 (995 înaintea împărțirii FOXA, FOX și AVGO; vezi secțiunea despre CIK) |
| Fără semnalări | 995 |
| Semnalări revizuite | 3 salturi de preț (TGNA, WRK, CTVA) |
| Intervale neexplicate | 0 |
| Note `HELD_AFTER_DELISTING` | 5: COL, JNPR, NBL, RHT, XLNX. Ultima tranzacție a fost cu 4–5 sesiuni înaintea eliminării, la închiderea achiziției; indicele i-a înlocuit apoi. |
| Note `ACQUIRED_STILL_TRADING` | 17. Indicele i-a scos înaintea închiderii tranzacției (ATVI, CERN, SNDK pe Nasdaq) sau motivul din rând descrie tranzacția altei companii. Toți s-au tranzacționat până la eliminare. |

### Constatări despre datele Alpaca, importante pentru prețurile istorice

- **Bare-substitut după delistare.** După delistare, Alpaca continuă să emită bare zilnice cu ultima
  închidere, cu volum și număr de tranzacții 0 (SNDK, ADT, EMC, MON, XL în 2016–2018). O serie de
  prețuri trebuie tăiată la ultima bară cu tranzacții. Altfel, un titlu delistat pare că se
  tranzacționează la preț constant.
- **Spin-off-uri înregistrate ca reverse split.** Pentru Tegna (Cars.com, 2017-06-01) și WestRock
  (Ingevity, 2016-05-16), Alpaca are câte un reverse split (1/3, respectiv 0,1666). Închiderile
  ajustate la split de dinaintea acestor date sunt deci înmulțite cu 3 și cu 6. Prețurile ajustate
  pentru backtest nu se pot lua orbește din `adjustment=split`/`all`: trebuie verificate cu
  acțiunile corporative brute.
- **Date de procesare târzii.** CBS → VIAC are data de procesare 2020-02-13, în loc de 2019-12-05.
- **Tickere refolosite.** Istoricul literal lipește titluri diferite: DLPH (Delphi Automotive, apoi
  Delphi Technologies), FOXA/FOX (21st Century Fox, apoi Fox Corporation), DOC, BNY, META. Bara
  singură nu dovedește identitatea.

### Ce nu prinde verificarea

O schimbare de identitate sub un ticker care se tranzacționează continuu, la un preț apropiat, nu
apare nici ca gol, nici ca salt. Exemplu: pe Nasdaq-100, FOXA/FOX au trecut la 2019-03-19 de la
21st Century Fox la Fox Corporation, fără un rând în tabel. Aceste cazuri sunt rezolvate de
legarea intervalelor de CIK (secțiunea următoare).

## Legarea intervalelor de emitenți: CIK și CUSIP (2026-12-10)

Instrumentul este `quant_research.membership_identity`, cu teste în
`research-engine/tests/test_membership_identity.py`. Tickerul nu identifică emitentul. Un ticker
poate trece la alt emitent fără întrerupere: FOXA la 2019-03-19 sau XOM la 2026-07-02, la holdingul
nou. Datele SEC pe care le citește modelul sunt indexate după CIK. De aceea, fiecare interval de
membru primește CIK-ul emitentului său, iar CUSIP-ul acolo unde îl arată documentele SEC. Comanda
nu scrie în baza de date.

```powershell
& $py -m quant_research.membership_identity fetch --intervals local-backups/p4/membership/build --output local-backups/p4/membership/identity-sources-20261210.json.gz
& $py -m quant_research.membership_identity build --intervals local-backups/p4/membership/build --sources local-backups/p4/membership/identity-sources-20261210.json.gz --output local-backups/p4/membership/identity
& $py -m quant_research.membership_identity covers --identity local-backups/p4/membership/identity --sources local-backups/p4/membership/identity-sources-20261210.json.gz --output local-backups/p4/membership/identity-covers-20261210.json.gz
& $py -m quant_research.membership_identity build --intervals local-backups/p4/membership/build --sources local-backups/p4/membership/identity-sources-20261210.json.gz --covers local-backups/p4/membership/identity-covers-20261210.json.gz --output local-backups/p4/membership/identity
```

`fetch --earlier <fișier>` refolosește răspunsurile unui fișier din aceeași zi și descarcă numai ce
lipsește. Așa se adaugă CIK-urile unor revizuiri noi. `covers --earlier` reia o citire întreruptă.
Cererile către SEC folosesc `SEC_USER_AGENT` din `.env`, cerut de SEC. Valoarea nu intră în
fișiere.

### Surse

- **Wikidata** (CC0): elementul fiecăruia dintre cele 781 de articole Wikipedia ale intervalelor,
  prin `pageprops`, cu redirecționările urmate. 780 de articole au element, iar 644 de elemente au
  CIK (P5531).
- **SEC** (domeniu public): harta tickerelor curente (`company_tickers.json`) și istoricul de
  filinguri al celor 1052 de CIK-uri candidate (`data.sec.gov/submissions`, cu paginile mai vechi
  până la 2015). Se păstrează filingurile de succesiune 8-K12B/8-K12G3, rapoartele periodice,
  Formularele 25/15 și rapoartele Schedule 13G/13D despre emitent. Căutarea de entități EDGAR a
  primit 147 de texte pentru 106 intervale nerezolvate.

Fișierul final de surse are 1917 răspunsuri, fiecare cu SHA-256: răspunsurile Wikidata din prima
preluare (09:46:03Z), răspunsurile SEC din preluările de la 10:06:53Z și 10:14:44Z și harta
tickerelor de la 10:16:28Z (`identity-sources-20261210.json.gz`, `01f7d17c…7c44`). Copertele
Schedule 13G/13D sunt în `identity-covers-20261210.json.gz` (`3c89fe13…585d`, 3661 de răspunsuri,
ultimul la 10:48:32Z). Raportul `identity/identity.json` are `dbcabd89…2d94`, iar fișierul de
revizuiri are `83d5cf0e…ee8c`.

### Metoda

Candidații pentru CIK vin din cinci surse:

1. CIK-ul din lista S&P 500 curentă (membrii curenți);
2. harta SEC a tickerelor curente (membrii curenți);
3. Wikidata, prin articolul intervalului;
4. intervalul continuat printr-o schimbare de simbol, din aproape în aproape;
5. pentru un interval închis fără alți candidați, deținătorul actual al tickerului în harta SEC,
   numai dacă istoricul lui acoperă intervalul.

Câștigă CIK-ul numit de cele mai multe surse, apoi cel care se potrivește mai bine istoricului.
Astfel, CIK-ul nou al unui membru curent nu este ascuns de un CIK Wikidata mai vechi. Semnalarea
care urmează cere o împărțire. Potrivirea cu istoricul SEC produce semnalările:

- `REGISTRANT_AFTER_START`: primul filing al CIK-ului este după începutul perioadei;
- `REGISTRANT_GONE_BEFORE_END`: ultimul filing este cu mult înaintea sfârșitului;
- `PERIODIC_GAP`: peste 400 de zile fără 10-K, 10-Q, 20-F, 40-F sau 6-K în perioadă;
- `NO_OWNERSHIP_REPORTS`: o perioadă de peste 400 de zile fără niciun Schedule 13G/13D despre CIK.
  Deținătorii a peste 5% dintr-o clasă listată raportează pe aceste formulare. O filială care își
  depune singură rapoartele periodice nu are astfel de rapoarte, deci nu e emitentul listat;
- `SOURCES_DISAGREE`: surse cu CIK-uri diferite. Este informativă când CIK-ul ales se potrivește.

Pentru fiecare perioadă semnalată, raportul propune candidați din căutarea EDGAR. Pentru un emitent
înregistrat în timpul intervalului, propune și o împărțire la filingul de succesiune. Propunerile nu
se aplică singure. O filială care își depune rapoartele se potrivește istoricului la fel de bine ca
emitentul.

O revizuire (`identityReviews`) atribuie un CIK sau împarte intervalul în perioade cu CIK-uri
diferite. Data împărțirii este prima sesiune în care titlul reprezintă acțiunile noului emitent,
citată din 8-K12B/8-K12G3 (de exemplu „New Cigna common stock will commence trading on the NYSE on
December 21, 2018”) sau din data Formularului 25 al vechiului emitent. O semnalare care rămâne
justificată se explică prin `identityFlagReviews`. Ambele secțiuni refuză intrările învechite: o
revizuire fără interval sau cu perioade în afara lui oprește rularea. Numărul de companii se
recalculează pe CIK, cu aceleași explicații ca în reconstituire.

Două schimbări în `membership_history` au venit din acest pas:

- **Un rând care adaugă un titlu deja membru deschide un interval nou.** Pe S&P 500, FOXA și FOX au
  la 2019-03-19 câte două intervale, 21st Century Fox și Fox Corporation. Pe Nasdaq-100, AVGO are
  Avago până la 2016-02-01 și Broadcom Limited de atunci. Intervalele sunt acum 782 pe S&P 500 și
  216 pe Nasdaq-100. Verificarea cu barele Alpaca, refăcută, are 998 de intervale: 995 fără
  semnalări, 3 revizuite, 0 neexplicate (`bars-check.json`, `06b8c184…aa17`).
- **Articolul se transmite de-a lungul schimbărilor de simbol.** Un interval fără articol propriu ia
  articolul intervalului pe care îl continuă: 21st Century Fox ca FOXA până la 2019-03-19, apoi ca
  TFCFA o zi. Cheile de companie nu mai despart același titlu în două companii.

### Rezultat

| | S&P 500 | Nasdaq-100 |
|---|---|---|
| Intervale | 782 | 216 |
| Perioade de identitate | 794 | 220 |
| Cu CIK | 794 | 220 |
| Lista S&P și harta SEC, de acord (cu Wikidata) | 495 (453) | — |
| Harta SEC (cu Wikidata) | — | 99 (83) |
| Numai Wikidata | 198 | 88 |
| Lanț de schimbări de simbol | 5 | 1 |
| Deținătorul actual al tickerului în harta SEC | 17 | 10 |
| Din revizuiri | 79 de perioade (67 de revizuiri) | 22 de perioade (18 revizuiri) |
| Semnalări neexplicate | 0 | 0 |
| Membri curenți: CIK-ul din listă = cel din harta SEC | 503/503 | — |
| Companii la sfârșit de lună, pe CIK | 500–501 | 100–102 |
| Perioade cu alt număr de companii | 17, toate explicate (16 spin-off, 1 revizuită) | 7, toate explicate (6 spin-off, 1 înlocuire întârziată) |

Singurele CIK-uri comune unor intervale concurente sunt clase ale aceluiași emitent:

- GOOG/GOOGL, FOX/FOXA, NWS/NWSA, DISCA/DISCK, UA/UA.C/UAA, LBTYA/LBTYK;
- acțiunile de urmărire Liberty Media (LMCA/LMCK, BATRA/BATRK);
- fereastra revizuită ACE/CB din ianuarie 2016.

### Revizuiri

Cele 85 de revizuiri de identitate se împart în trei grupe; li se adaugă 4 semnalări justificate.

**Ticker trecut la alt emitent, 15 împărțiri.** Fără ele, istoricul de dinainte ar fi fost citit din
filingurile CIK-ului nou, care încep la reorganizare.

| Titlu | Emitenți și data trecerii | Dovada |
|---|---|---|
| AVGO (S&P) | Avago 1441634 → Broadcom Ltd 1649338 (2016-02-01) → Broadcom Inc. 1730168 (2018-04-05) | 8-K12B 2016-02-02 și 2018-04-04 |
| AVGO (Nasdaq, din 2016-02-01) | Broadcom Ltd → Broadcom Inc. (2018-04-05) | 8-K12B 2018-04-04 |
| FOXA, FOX (Nasdaq) | 21st Century Fox 1308161 → Fox Corp 1754301 (2019-03-19) | rândul S&P din aceeași zi, Formularul 25 al 21CF din 2019-03-20 |
| FTI | FMC Technologies 1135152 → TechnipFMC 1681459 (2017-01-17) | Formularul 25 FMC Technologies |
| JCI | Johnson Controls, Inc. 53669 → Johnson Controls International plc 833444 (2016-09-06) | Formularul 25 din ziua în care TYC iese |
| CI | Cigna 701221 → The Cigna Group 1739940 (2018-12-21) | 8-K12B 2018-12-20 |
| WRK | WestRock (WRKCo) 1636023 → WestRock 1732845 (2018-11-05) | 8-K12B 2018-11-07 |
| DIS | TWDC Enterprises 18 1001039 → The Walt Disney Company 1744489 (2019-03-20) | 8-K12B 2019-03-20 |
| XRX | Xerox Corp 108772 → Xerox Holdings 1770450 (2019-08-01) | 8-K12B 2019-07-31 |
| APA | Apache 6769 → APA Corp 1841666 (2021-03-01) | 8-K12B 2021-03-01 |
| MRVL (Nasdaq) | Marvell Technology Group 1058057 → Marvell Technology, Inc. 1835632 (2021-04-21) | 8-K12B 2021-04-20 |
| BG | Bunge Ltd 1144519 → Bunge Global 1996862 (2023-11-01) | 8-K12G3 2023-11-01 |
| BLK | BlackRock 1364742 → BlackRock, Inc. nou 2012383 (2024-10-01) | 8-K12B 2024-10-01 |
| XOM | Exxon Mobil 34088 → ExxonMobil Holdings 2115436 (2026-07-02) | 8-K12B 2026-07-01 |

Platforma folosește deja CIK-ul nou al XOM (corecturile de continuitate din P2). Pasul de față
adaugă istoricul de dinainte.

**CIK Wikidata al altei entități, 17 intervale.** Elementul articolului desemnează uneori:

- compania desprinsă (AA: Alcoa Corp, nu Alcoa Inc./Arconic);
- succesorul (ADT Inc., Baker Hughes Co, DuPont de Nemours, HF Sinclair, Viatris, Linde plc,
  Paramount Skydance);
- o filială (Transocean International, United Airlines, Inc.);
- un CIK aproape gol (Cameron 1281057, GameStop, Inc. 1360557, Express Scripts dinainte de 2012);
- alt articol (MBC, prin articolul Fortune Brands).

Lanțul de la PSKY de azi ducea CIK-ul Paramount Skydance înapoi până la CBS din 2016. CBS, VIAC și
PARA sunt un singur emitent, CIK 813828, până la 2025-08-07.

**Fără CIK în Wikidata, 53 de intervale.** CIK-ul vine din căutarea EDGAR sau din CIK-ul cunoscut.
Este verificat prin numele SEC, numele anterioare și Formularul 25 de la eliminare. Exemple: APC,
BCR (EDGAR: BARD C R INC /NJ/), CELG, EMC (nu EMCOR), TWC, YHOO (Altaba). Acțiunile de urmărire
Liberty Media și QVC Group primesc CIK-ul emitentului lor.

**Semnalări justificate, 4.**

- FRC și SBNY: `PERIODIC_GAP`. Băncile fără holding își depun rapoartele la FDIC (secțiunea 12(i)),
  nu pe EDGAR.
- PSKY și ARM: `NO_OWNERSHIP_REPORTS`. Sunt companii controlate, cu un singur raport 13G/13D.

Trei erori au trecut de semnalările de potrivire, pentru că CIK-ul greșit avea istoric complet:

- **JCI** avea pe tot intervalul CIK-ul Johnson Controls International plc, adică al fostei Tyco,
  achizitorul legal la fuziunea din 2016. JCI și TYC ar fi avut același CIK înainte de
  2016-09-06. Eroarea a ieșit la atribuirea CIK-ului lui TYC.
- **MBC** avea CIK-ul Fortune Brands, prin articolul intervalului. A ieșit la verificarea
  CIK-urilor comune unor intervale concurente.
- **UAL pe Nasdaq-100** era filiala United Airlines, Inc., cu un singur raport 13G în toată
  istoria. A ieșit la căutarea perioadelor fără rapoarte 13G/13D, din care a rezultat semnalarea
  `NO_OWNERSHIP_REPORTS`.

O comparație a numelor Wikipedia și SEC nu a găsit alte nepotriviri decât abrevieri (ADP, IBM,
TSYS).

### CUSIP

`covers` citește coperta rapoartelor Schedule 13G/13D depuse în fiecare perioadă de identitate:
până la 4 pe perioadă, răspândite în timp, întâi 13G, apoi 13D. CUSIP-ul se ia din câmpul copertei,
cu cifra de control verificată, iar textul copertei (primele 4000 de caractere) se păstrează pentru
reanaliză. Lista SEC a filingurilor unui CIK conține și rapoartele depuse de companie ca deținător:
JPMorgan, Amgen sau Truist despre alte companii. Prima trecere a dat astfel CUSIP-uri străine
pentru bănci și pentru companiile cu participații. De aceea:

- se sar filingurile al căror număr de acces începe cu CIK-ul însuși, adică cele depuse de companie;
- contează numai copertele al căror „Name of Issuer” este registrantul, cu numele curent sau cu unul
  anterior (McGraw Hill Financial pentru S&P Global).

Două surse ale furnizorilor completează și verifică rezultatul:

- CUSIP-ul nou dintr-o schimbare de simbol Alpaca, datat la schimbare. CUSIP-ul „vechi” al
  înregistrării Alpaca este adesea deja cel nou (CTL, UTX, HCP, WRK), deci nu se folosește.
- ISIN-ul unui membru Nasdaq-100 curent, datat la data listei. Se aplică numai ultimei perioade a
  intervalului.

S-au citit 3523 de coperte, fără eșecuri; 3423 au un CUSIP valid, iar 3999 de folosiri sunt despre
emitentul perioadei. Copertele pot servi perioade din ambii indici.

| | S&P 500 | Nasdaq-100 |
|---|---|---|
| Perioade de identitate | 794 | 220 |
| Un singur CUSIP, din coperte (`SINGLE`) | 726 | 187 |
| Numai din furnizor (`PROVIDER`) | 2 | 2 |
| CUSIP schimbat în perioadă (`SEQUENTIAL`) | 26 | 9 |
| Mai multe clase deodată (`CONCURRENT`) | 10 | 6 |
| Emitent cu mai multe clase membre (`SHARED_CIK`) | 17 | 14 |
| Fără CUSIP (`NONE`) | 13 | 2 |
| Cu un CUSIP atribuit perioadei | 728 (91,7%) | 191 (86,8%) |

Verificarea cu furnizorii:

- Copertele confirmă 25 dintre cele 27 de CUSIP-uri noi Alpaca. Celelalte două (BNY, SKYD, 2026)
  nu au încă o copertă.
- Copertele confirmă 90 dintre cele 95 de ISIN-uri Nasdaq-100. Trei nu au coperte: ARM, GILD și
  ASML. La ASML, singura copertă folosește CUSIP-ul de dinainte de 2012 (N07059202).
- La HON și TRI, copertele de până în 2026 au alt CUSIP decât ISIN-ul din lista de 2026-10-24.
  Sunt semnalate `CUSIP_SOURCES_DISAGREE` și rămân deschise. Nu blochează identitatea, care e pe
  CIK.

`SEQUENTIAL` adună schimbări reale de CUSIP: split-uri și reverse split-uri (GE, LRCX, ANET,
SMCI), redomicilieri (CCL, STX, TEL) și fuziuni (CHTR 2016). Adună însă și coperte ale altei clase a
aceluiași emitent (BRK.B cu clasa A, CBS cu clasa A). `CONCURRENT` și `SHARED_CIK` sunt emitenți
cu mai multe clase: Alphabet, Fox, News Corp, Comcast, Brown-Forman, Viacom, Under Armour,
Liberty. Pentru toate acestea, perioada păstrează linia de timp observată, fără un CUSIP unic. Cele
15 perioade `NONE` sunt:

- ferestre fără niciun raport în ele: câteva zile la BMS, FOSL, MBC și VSNT, opt luni la BG în 2023;
- membri noi din 2026: SN, VYLR, CASY;
- PSKY, companie controlată;
- un emitent străin: SHPG;
- companii ale căror coperte alese nu au trecut filtrul de emitent: AMP, BLK până în 2024, GILD,
  VFC, DD în 2016–2017.

### Limitări

- CIK-ul ales se potrivește istoricului SEC și rapoartelor de proprietate, dar cele aproximativ
  650 de perioade din surse automate nu au fost citite una câte una. Verificările de control prind
  CIK-uri de filiale, de succesori și de entități goale, nu și un emitent greșit cu istoric complet.
  Un asemenea caz ar cere ca Wikidata să indice alt emitent listat în aceeași perioadă, ca la MBC.
- Data împărțirii are precizia unei sesiuni. Este cea declarată în 8-K12B sau data Formularului 25
  (BLK: data intrării în vigoare, fără o frază despre tranzacționare).
- Importul în baza de date este descris în secțiunea următoare.

## Importul în baza de date (V035, 2026-12-10)

Instrumentul este `quant_research.membership_import`, cu teste în
`research-engine/tests/test_membership_import.py` și, cu baza de date,
`research-engine/tests/integration/test_membership_import_db.py`. `check` verifică fără să scrie;
`import` primește aceleași argumente și scrie numai dacă verificările trec.

```powershell
& $py -m quant_research.membership_import check --build local-backups/p4/membership/build --bars-check local-backups/p4/membership/bars-check.json --identity local-backups/p4/membership/identity --source local-backups/p4/membership/alpaca-renames-20261210.json --source local-backups/p4/membership/alpaca-bars-20261210.json.gz --source local-backups/p4/membership/identity-sources-20261210.json.gz --source local-backups/p4/membership/identity-covers-20261210.json.gz
```

### De ce tabele separate

Componența reconstituită nu intră în `reference.universe_snapshots`, din două motive:

- Instantaneele sunt citite fără filtru de mod. Colectorul își ia prima dată suportată din cel mai
  vechi instantaneu complet (`firstSupportedDate`), deci ar începe colectarea din 2016. Publicarea
  lunară alege instantaneul după dată.
- `reference.universe_memberships` cere un instrument din `reference.instruments`, iar foștii membri
  nu au încă instrumente.

V035 adaugă deci `research.membership_reconstructions` și `research.membership_periods`
([Database](../../DATABASE-MIGRATIONS.md#componența-istorică-reconstituită-v035-p4)), iar
`import_mode` rămâne neschimbat. Universul la fiecare dată, cu instrumente pentru foștii membri, se
va construi din aceste perioade la pasul următor din P4.

### Verificarea

Pe fișierele de la 2026-12-10, `check` nu găsește nicio problemă: 782 de intervale și 794 de perioade
pentru S&P 500, 216 și 220 pentru Nasdaq-100. Ultima descărcare a surselor este cea a copertelor,
la 10:48:32Z. `evidence_sha256` este `7a1c2c37…d815` și acoperă:

| Fișier | SHA-256 |
|---|---|
| `build/validation.json` | `8f41eda1…6ba2` |
| `build/sp500-intervals.csv` | `232b2460…ccb8` |
| `build/nasdaq100-intervals.csv` | `9940f67d…7c03` |
| `bars-check.json` | `06b8c184…aa17` |
| `identity/identity.json` | `dbcabd89…2d94` |
| `identity/sp500-identity.csv` | `f5625608…1381` |
| `identity/nasdaq100-identity.csv` | `4535c87a…b772` |
| `membership-history-reviews.json` | `83d5cf0e…ee8c` |
| `alpaca-renames-20261210.json` | `01270147…20dd` |
| `alpaca-bars-20261210.json.gz` | `9e4bf375…c661` |
| `identity-sources-20261210.json.gz` | `01f7d17c…7c44` |
| `identity-covers-20261210.json.gz` | `3c89fe13…585d` |

### Aplicarea pe baza locală (2026-12-10)

1. **Backup verificat:** `local-backups/p4-v035-20261210/`, făcut cu `infrastructure/backup/backup.sh`
   în containerul TimescaleDB (client 18.4, ca serverul). Dump-ul are 3,87 GB și SHA-256
   `ed1fea31…bd3d`, verificat după copierea pe gazdă. `pg_restore --list` are 530 de intrări, cu
   două mai multe decât la V033: funcția V034 și dreptul ei.
2. **Migrarea:** serviciul `database-migrations`. Fișierele V035 și `R__security_grants.sql` din
   imaginea lui au aceleași SHA-256 ca în depozit. Schema a trecut de la v034 la v035, iar
   `R__security_grants` a rulat din nou (`local-backups/migrate-v035-20261210.log`). Drepturile
   efective sunt cele din V035:
   - `quant_web` și `quant_ingestion` nu au acces;
   - `quant_research` doar citește;
   - `quant_scoring` scrie (`UPDATE` vine din grantul pe toată schema și e blocat de triggere);
   - proprietarul este `quant_migrator`.
3. **Importul:** reconstituirile `0cf7c383-227c-48af-b5d4-2a0c84d3e271` (S&P 500: 782 de intervale,
   794 de perioade) și `f83c0925-595b-4705-b45a-c31d2c515812` (Nasdaq-100: 216 și 220), cu
   `evidence_sha256` `7a1c2c37…d815` (`local-backups/import-membership-20261210.log`). Un al doilea
   import nu a schimbat nimic.

Verificarea datelor scrise, citite cu rolul `quant_research`:

- numărul de titluri și numărul de companii (CIK distincte) la fiecare sfârșit de lună coincid cu
  rapoartele: 131 de luni la S&P 500, 129 la Nasdaq-100;
- membrii de la 2026-08-27 și 2026-09-26 coincid simbol cu simbol cu instantaneele din
  `reference.universe_snapshots` (503/503; 102/102 și 101/101).

Ancora este data reviziei listei curente: 2026-12-07 pentru S&P 500 și 2026-10-24 pentru
Nasdaq-100. O perioadă deschisă înseamnă membru la acea dată. Schimbările ulterioare intră cu o
reconstituire nouă.

### Limitări

- Importul verifică concluziile rapoartelor și concordanța fișierelor, nu reface calculele.
  Reproducerea cere comenzile din secțiunile anterioare.
- Rapoartele nu înregistrează SHA-256 al fișierului de revizuiri cu care au fost construite. Importul
  păstrează fișierul așa cum este la import.

## Termenii Alpaca pentru cercetarea istorică (2026-12-10)

Documentele publice Alpaca au fost citite integral pe 2026-12-10. Copiile descărcate sunt în
`local-backups/p4/alpaca-terms-20261210/`, cu `SHA256SUMS`. Nu sunt în depozit, pentru că
documentele Alpaca nu se redistribuie. Concluziile de mai jos sunt interpretarea proiectului, nu o
consultanță juridică.

### Documente

| Document | Versiune | SHA-256 |
|---|---|---|
| [Alpaca Master Market Data Services User Agreement](https://files.alpaca.markets/disclosures/library/Alpaca+-+Market+Data+-+Master+Services+Agreement.pdf) (MSA) | Last Updated: Oct 19, 2026 | `b76fcd05…c8bb` |
| [Alpaca Terms and Conditions](https://files.alpaca.markets/disclosures/library/TermsAndConditions.pdf) | fără dată | `2dc774d4…9859` |
| [Alpaca Account Application and Customer Agreement](https://files.alpaca.markets/disclosures/library/AcctAppMarginAndCustAgmt.pdf) | V26.2026.07 | `d086d69f…fcf6` |
| [About Market Data API](https://docs.alpaca.markets/us/docs/about-market-data-api) (planurile) | — | `14b0b1ae…a292` |
| [Articolul de suport despre redistribuire](https://alpaca.markets/support/redistribute-alpaca-api) | — | `5c1772d0…9ece` |
| [Disclosures](https://alpaca.markets/disclosures) și [Market Data](https://alpaca.markets/disclosures/market-data) (lista documentelor) | — | `adb023a6…80ab`, `a0479f6f…9e5c` |

### Care acord se aplică

- MSA 2(a): pentru datele de piață nu e nevoie de un cont de brokeraj.
- MSA 2(b): pentru cine are și un cont de brokeraj, datele primite prin acel cont (inclusiv planul
  „Basic”) rămân sub acordurile de brokeraj (Customer Agreement, Terms and Conditions), până când
  Alpaca anunță trecerea lor sub MSA.
- Colectorul folosește chei Trading API (calendarul vine de la `paper-api.alpaca.markets`). Tipul
  contului nu se vede în depozit, iar `.env` nu a fost citit.

Proiectul respectă deci cea mai restrictivă dintre condițiile celor două seturi, cum cere și MSA 3(d)
(„Most Restrictive Term Applies”).

### Ce este permis

- **Planul Basic (gratuit):** istoric din 2016, fără ultimele 15 minute, 200 de cereri pe minut.
  Colectorul cere bare zilnice SIP după închiderea pieței, deci se încadrează în plan.
- **Utilizarea personală, necomercială:** MSA 6(b)(i) („if you are an individual, you may use Market
  Data solely for your personal, non-commercial purposes”), secțiunea „Personal and Non-Commercial
  Usage” din Terms and Conditions și secțiunea 30 din Customer Agreement. Stocarea în sistemele
  proprii (baza locală, `local-backups/`) face parte din această utilizare: definiția redistribuirii
  exclude persoana însăși „within your own systems”.
- **Customer Output:** MSA 1 și 6(c). Analizele, modelele, semnalele și cercetarea care nu conțin
  date de piață și nu permit recalcularea lor se pot folosi „for any lawful purpose”. Rezultatele
  agregate ale backtestului (randamente de portofoliu, corelații rang–randament, rapoarte de
  acoperire) sunt de acest tip.

### Ce este interzis

- **Redistribuirea**, cu definiția din MSA 1: „to make Market Data (including in any derived, delayed
  or reformatted form) available, by any means, to any person or system other than you […], including
  by display, data feed, API, file, website, application or Machine Context Interface”. Este
  interzisă prin MSA 6(b)(iii) și 9(a). Customer Agreement 30 adaugă „I agree not to reproduce,
  distribute, sell or commercially exploit the market data in any manner without written consent
  from Alpaca”. Terms and Conditions interzic copierea, publicarea și afișarea publică „to any other
  computer, server, web site or other medium”. Articolul de suport: „Unfortunately, you cannot
  redistribute Alpaca API data for business purpose.”
- **Valorile derivate care permit recalcularea prețului:** definiția „Market Data” din MSA 1 include
  „any data derived from either […] that can be used to identify, recalculate, reverse engineer […]
  or to create a substitute”. Capitalizarea, raportul P/E afișat lângă EPS și maximul și minimul pe
  52 de săptămâni sunt deci date de piață, nu Customer Output.
- **Instrumentele AI:** MSA 9(i) interzice punerea datelor la dispoziția unui „AI Tool that may
  retain, train on or use Market Data for its own purposes” sau printr-un „Machine Context Interface”
  (inclusiv servere MCP). „AI Tool” include modelele de limbaj și agenții software, operați de
  utilizator sau de terți.
- **Indicii și benchmarkurile:** MSA 9(e) interzice folosirea datelor pentru a crea sau calcula un
  indice, benchmark sau produs financiar.
- **Aplicațiile pentru alții:** Terms and Conditions cer o notificare scrisă cu 30 de zile înainte ca
  o aplicație proprie să facă serviciul și conținutul disponibile altor persoane.
- Terms and Conditions precizează că serviciul și conținutul sunt „intended for United States
  residents only”. Eligibilitatea contului o decide Alpaca la deschidere.

### Obligații

- **Evidențe:** MSA 10(c) cere evidențe ale utilizatorilor, sistemelor și utilizărilor, păstrate
  cel puțin 3 ani.
- **Statutul de neprofesionist:** MSA 8(b) și 8(c). Statutul se declară, iar o schimbare se
  anunță în 5 zile lucrătoare.
- **Licențele directe:** MSA 7(b). Utilizatorul răspunde dacă o utilizare cere licență de la bursă.
- **Ștergerea la încetare:** MSA 20(d). În 5 zile lucrătoare de la încetare se șterg toate datele
  de piață, „including stored and historical copies”, cu excepția Customer Output. Asta înseamnă:
  - prețurile și acțiunile corporative din bază;
  - dump-urile din `local-backups/`;
  - fișierele `alpaca-bars-*.json.gz`;
  - valorile din publicații din care se poate recalcula prețul.

### Consecințe pentru proiect

1. **Cercetarea istorică locală (P4 și P5) este permisă** ca uz personal, necomercial, cu datele
   stocate local. Termenii nu cer o sursă plătită pentru această etapă.
2. **Rezultatele care se păstrează sau se arată altora sunt numai agregate** (Customer Output), nu
   serii de prețuri. Randamentele grupelor de rang nu se publică drept indice sau benchmark.
3. **Interfața web** rulează acum local, pentru un singur utilizator. Câmpurile `market.price`,
   `high52w` și `low52w`, ca și valorile care permit recalcularea prețului (capitalizarea, rapoartele
   de evaluare), sunt date de piață. Înaintea expunerii publice din P7 sau a unui cont pentru altă
   persoană e nevoie de o licență de afișare sau de scoaterea acestor câmpuri.
4. **Date de piață comise în depozit:** depozitul de pe GitHub este public (confirmat de utilizator
   la 2026-12-10). Dovezile și datele de referință conțineau prețuri Alpaca și valori derivate din
   capitalizare. Au fost scoase din tot istoricul publicat; vezi
   [Curățarea depozitului public](#curățarea-depozitului-public-2026-12-10). De acum, dovezile
   comise folosesc date, numere de sesiuni, raporturi între două prețuri și scoruri normalizate, nu
   prețuri.
5. **Agenții AI:** în sesiunile P4, agentul a citit rapoarte locale cu valori izolate, de exemplu
   prețurile din revizuiri. Regula prudentă: seriile brute rămân în bază și în fișierele locale și
   sunt prelucrate de scripturi, iar agentul vede rezumate (date, numere, semnalări, rapoarte). Dacă
   MSA 9(i) se aplică, depinde și de setările de date ale furnizorului AI, care nu se văd din depozit.

## Curățarea depozitului public (2026-12-10)

Decizia utilizatorului (2026-12-10): valorile se scot din tot istoricul publicat, nu numai din
versiunea curentă, cu o hartă a commiturilor pentru proveniență.

### Ce s-a scos

Inventarul a scanat toate versiunile fișierelor JSON, Markdown, CSV și HTML din istoric:
- câmpurile de preț și cele derivate din capitalizare, cu valori numerice (nu contoare);
- textul cu prețuri.

Valorile au devenit `"REDACTED"`, iar frazele au fost reformulate fără prețuri.

| Fișier | Valori scoase |
|---|---|
| `Documentation/evidence/p2/closeout/snapshot-comparison.json` | 4.122: închideri brute și ajustate, intrări Momentum (înainte/după) |
| `Documentation/evidence/p2b/aapl-summary.json` | 8: preț, maxim și minim pe 52 de săptămâni, capitalizare, P/E, P/S, P/FCF, randamentul FCF (AAPL) |
| `Documentation/evidence/p2b/verification.json` | 6 capitalizări |
| `Documentation/evidence/p2b/README.md` | P/E, capitalizarea și randamentul FCF pentru AAPL |
| `Documentation/evidence/p3/bank-validation-20261207.json` | 82: `earnings_yield`, `tangible_book`, `net_payout` (publicat și recalculat) |
| `Documentation/evidence/p3/comparison-20261126.json`, `comparison-20261207.json`, `comparison-20261207-v3v3.json` | 23, 41, 41: valoarea brută a acelorași metrici (poziția 4 din listă) |
| `Documentation/evidence/p3/comparison-20261209.json` | 93: valorile brute înainte și după |
| `Documentation/evidence/p3/nonbank-v2-v3-20261207.json` | 35: `fcf_yield` și `book_market` |
| `Documentation/evidence/p4/README.md` | prețurile SN (Sanchez Energy, SharkNinja) |
| `infrastructure/reference-data/membership-history-reviews.json` | prețurile din 26 de revizuiri (câmpul `evidence`), înlocuite cu raportul deschidere/ultima închidere sau cu variația procentuală |
| `infrastructure/reference-data/local-identity-reviews.json` | 2 (SN) |

Metricile derivate din capitalizare sunt cele împărțite la `MARKET_CAP` sau `EV` în manifestele
modelului: `earnings_yield`, `fcf_yield`, `book_market`, `tangible_book`, `net_payout`, `ebit_ev`,
`ffo_yield`, `affo_yield` și `ebitdare_yield`.

Rămân, pentru că nu permit recalcularea prețului:
- scorurile normalizate (poziția 1 din listele P3);
- randamentele și Momentum ca raport;
- volumul median în dolari;
- datele fundamentale SEC;
- contoarele.

Fixture-urile modelului (`research-engine/fixtures/model-v1*`) au instrumente și valori sintetice.

### Excepția: `preparation-v4/canonical.json`

Fișierul conține 6 valori reale: închiderile și Momentum pentru Q și HONA la 2026-10-30. El face
parte din înghețarea modelului 1.7.0: amprenta lui e în `research-engine/fixtures/model-v1/freeze.json`,
iar hash-ul arborelui (`985b66c5…`) e înregistrat în V033. Auditul publicației rulează
`verify_freeze`, deci o modificare ar bloca publicarea lunară. Fișierul rămâne până la următoarea
versiune a modelului, care îl va înlocui cu date sintetice.

**Rezolvat pe 2026-12-15.** Fișierul a ieșit din depozit și din înghețare odată cu modelul 1.8.0. Nu
îl mai citea niciun test: pregătirea v4 este acoperită cu date sintetice de
`research-engine/tests/test_preparation_v4.py`. Fișierul rămâne în istoricul Git deja publicat.

### Rescrierea istoricului

- **Copii locale:** `local-backups/git-history-20261210/before-market-data-rewrite.bundle`
  (SHA-256 `7cb5c26c…6dec`, verificat) păstrează istoricul de dinainte.
  `local-backups/market-data-redaction-20261210/` păstrează fișierele originale și scriptul de
  curățare. Scriptul nu e comis, pentru că regulile lui citează prețurile.
- **Rescrierea:** `git filter-branch --index-filter`, numai pe commiturile de după `54d9b11`.
  Primele 33 de commituri, până la ultimul fără fișiere afectate, își păstrează hash-ul și
  semnăturile. Cele 26 de commituri de la `8112502` (2026-10-26) încolo au hash nou. Autorul,
  datele și mesajele sunt neschimbate, iar diferențele ating numai fișierele din tabel.
- **Harta commiturilor:** [commit-map-20261210.tsv](commit-map-20261210.tsv), cu commitul vechi și
  cel nou. Trei dintre ele sunt `source_commit` ale unor modele înregistrate în bază:
  - `8112502` → `ff25f95`;
  - `c5b7eb1` → `8704f0a`;
  - `654e136` → `22e5373` (modelul 1.7.0).

  Fișierele modelului sunt identice, deci `source_tree_sha256` rămâne valabil. Migrațiile aplicate
  păstrează hash-urile vechi.
- **Verificare după rescriere:**
  - scanarea istoricului nou găsește numai excepțiile de mai sus;
  - `verify_freeze` trece;
  - testele Python trec: 369 imediat după rescriere, 728 cu testul de pază (care se aplică pe
    fiecare fișier); cele 53 cu bază de date nu au rulat;
  - `membership_import check` trece fără probleme.
- **Testul de pază:** `research-engine/tests/test_no_market_data_in_repository.py` verifică
  dovezile, datele de referință și fixture-urile. Pe originalele salvate găsește toate valorile din
  JSON și frazele din Markdown.

### Efecte asupra componenței reconstituite (V035)

- **Amprenta revizuirilor:** tabelul de import dă pentru `membership-history-reviews.json`
  SHA-256 `83d5cf0e…ee8c`, adică copia de lucru cu CRLF a versiunii dinainte de curățare
  (`local-backups/market-data-redaction-20261210/originals/…/membership-history-reviews.crlf-as-imported.json`).
  Reconstituirile `0cf7c383` și `f83c0925` rămân valabile.
- **Un import nou** cu fișierul curățat dă `evidence_sha256` `c4a08624…38bc` și o reconstituire
  nouă, cu aceleași perioade.
- **Terminațiile de linie:** `membership_import` hașurează octeții copiei de lucru, deci amprenta
  depinde de ele (`core.autocrlf`).

### Limitări

- GitHub poate servi o vreme commiturile vechi după hash, până la curățarea lor. Clonele și fork-urile
  existente le păstrează. Ștergerea completă a copiilor din cache cere o cerere la suportul GitHub.
- Detectarea folosește nume de câmpuri și tipare de text. Un preț scris altfel, în proză sau
  într-un tabel, poate scăpa.

## Istoricul SEC al membrilor (2026-12-11)

Primul pas al pilotului 2017–2021 (deciziile utilizatorului din 2026-12-11, [ROADMAP](../../ROADMAP.md)):
raportările SEC ale tuturor CIK-urilor din componența reconstituită (V035), depuse din 2010, într-un
pipeline Python separat de colector. Codul este în `quant_research.sec_canonical` (portul regulilor
Java) și `quant_research.sec_history` (`fetch`, `parity`, `check`, `import`), cu teste în
`research-engine/tests/test_sec_canonical.py`, `test_sec_history.py` și, cu baza de date,
`tests/integration/test_sec_history_db.py`.

### Paritatea cu colectorul Java

`parity` reparsează artefactele SEC stocate de colectarea de producție `sec-us-gaap-v3` (rularea
`faa6c3ae…`, raportări depuse 2022-01-01 – 2026-12-02) și compară rezultatul cu tabelele
`fundamentals.*` scrise de Java (`local-backups/p4/sec/parity-v3-20261211.json`):

| | Python | Java |
|---|---|---|
| Emitenți (CIK) | 515 | 515 |
| Raportări | 9.974 | 9.974 |
| Raportări identice, inclusiv `revision_hash` | 9.974 | |
| Fapte | 572.076 | 572.076 |
| Fapte cu același conținut | 572.076 | |

Nicio raportare sau niciun fapt nu apare într-o singură parte.

- **Mai multe artefacte pentru un CIK:** News Corp (1564708), Alphabet (1652044) și Fox (1754301) au
  câte un artefact pentru fiecare clasă de acțiuni. Raportările sunt stocate o singură dată, deci
  paritatea se face pe CIK, cu toate artefactele lui.
- **Hash-ul faptului sursă:** în Java, `source_fact_hash` serializează contextul faptului în ordinea
  de iterare a unui `Map.copyOf`, care se schimbă la fiecare pornire a JVM. Același fapt are deci alt
  hash după o repornire. Idempotența nu e afectată: faptele se scriu numai pentru o revizie nouă a
  raportării, iar `revision_hash` (JSON canonic, chei sortate) e stabil. În Python contextul se
  sortează, iar hash-urile din `sourceFactHashes` ale reconcilierii se compară prin faptele la care
  trimit. Niciun hash de fapt nu coincide (`factHashEqual` = 0), iar conținutul coincide integral.

### Descărcarea

`fetch` a citit pe 2026-12-11, pentru 773 de CIK-uri, submissions (paginile care se suprapun cu
fereastra) și companyfacts (`local-backups/p4/sec/bundles-20261211`, câte o arhivă per CIK, cu
SHA-256 per răspuns, plus `manifest.json`). Fereastra este 2010-01-01 – 2026-12-11. JPMorgan (68
de pagini din 2010) și Morgan Stanley (43) depășesc limita implicită de 40 a colectorului, din cauza
prospectelor pentru note structurate. Ele au fost descărcate separat, cu `--max-pages 80`; limita
refuză un emitent și nu trunchiază niciunul.

### Verificarea

`check` pe colecția completă nu găsește nicio problemă (`local-backups/p4/sec/import-check-20261211.json`,
`evidence_sha256` `40f681c9…5477`). Arhivele au fost descărcate între 07:51:52Z și 08:03:42Z.

| | Număr |
|---|---|
| Emitenți (CIK) | 773 |
| Raportări (10-K, 10-Q și amendamentele lor) | 44.506 |
| Fapte | 2.497.873 |
| Fapte valide | 2.320.419 |

Problemele per CIK, păstrate cu colecția:

- **Raportări excluse (38 de CIK-uri, 44 de raportări, depuse 2010–2021):** colectorul ar fi respins
  tot emitentul, deci 38 de istorice complete, printre care IBM, KLA și Duke Energy. Cauzele:
  - 30 de raportări au fapte cu forma 10-K sau 10-Q sub o accesiune pe care submissions o dă drept
    10-K/A sau 10-Q/A;
  - 10 au data depunerii diferită cu 1–3 zile (de exemplu vineri în submissions, luni în fapte);
  - 2 sunt rapoarte de tranziție (10-KT, 10-QT) etichetate 10-K, respectiv 10-Q;
  - 2 au accesiuni absente din submissions.

  Valorile lor devin cunoscute abia din raportările următoare, prin comparative.
- **Fără raportări suportate (15):** emitenți care nu depun 10-K/10-Q în fereastră, de exemplu
  emitenți străini (20-F/40-F).
- **Fără companyfacts (2):** SEC nu are date XBRL pentru acești CIK.

Comparația cu colectarea de producție, în fereastra ei (2022-01-01 – 2026-12-02, 508 emitenți
comuni):

- **9.924 de raportări** au același `revision_hash`.
- **50 diferă doar prin marcajele `frame`:** revizia stocată de producție, recitită din propriul
  artefact, are același conținut fără `frame`. SEC mută acest marcaj pe faptele raportării celei mai
  noi pentru aceeași perioadă calendaristică. Prima verificare a găsit 45 de astfel de raportări, cu
  398 de fapte diferite numai prin `frame`.
- **2 raportări au fost acceptate de EDGAR** pe 2026-12-02, după 21:00Z, adică după ce producția
  descărcase emitenții.

Nu există raportări numai în producție sau numai în istoric, nici revizii cu alt conținut.

Observație pentru producție: o colectare nouă va salva ca revizie nouă orice raportare veche căreia
SEC i-a mutat un `frame`, cu același `accepted_at` și aceleași valori. Scorurile nu se schimbă:
`scoring-inputs.sql` alege, la egalitate de `accepted_at`, colectarea mai nouă. Rămân doar rânduri
duplicate.

### Aplicarea pe baza locală (2026-12-11)

1. **Backup verificat:** `local-backups/p4-v036-20261211/`, făcut cu `infrastructure/backup/backup.sh`
   în containerul TimescaleDB (client 18.4). Dump-ul are 3,87 GB și SHA-256 `b35429f8…0d36`, verificat
   după copierea pe gazdă. `pg_restore --list` are 550 de intrări.
2. **Migrarea:** serviciul `database-migrations`, cu V036 și `R__security_grants.sql` identice (SHA-256)
   cu cele din depozit. Schema a trecut de la v035 la v036 (`local-backups/migrate-v036-20261211.log`).
   Drepturile efective sunt ca la V035:
   - `quant_web` și `quant_ingestion` nu au acces;
   - `quant_research` doar citește;
   - `quant_scoring` scrie (`UPDATE` și `DELETE` vin din grantul pe toată schema și sunt blocate de
     triggere);
   - proprietarul este `quant_migrator`.
3. **Importul:** colecția `28244023-2462-4f5e-86ec-ce4aaedcf050`, cu `evidence_sha256`
   `40f681c9…5477` (`local-backups/p4/sec/import-20261211.out`). Conține 773 de emitenți, 44.506
   raportări și 2.497.873 de fapte, dintre care 2.320.419 valide. Importul a durat ~15 minute.
   Un al doilea import nu a schimbat nimic.

Verificarea datelor scrise, citite cu rolul `quant_research`:

- **Emitenți:** 756 au raportări, adică 773 minus cei 15 fără raportări suportate și cei 2 fără
  companyfacts. Cele 55 de probleme per CIK sunt păstrate cu colecția.
- **Raportări:** acceptate între 2010-01-05 și 2026-12-10, între 2.500 și 2.700 pe an. 1.094 sunt
  amendamente. Niciuna nu are `accepted_at` după `retrieved_at`.
- **Fapte:** acoperă 28 de metrici.

Două încercări anterioare nu au ajuns la commit. Tranzacția s-a anulat de fiecare dată, iar
tabelele au rămas goale.

- **Prima** a fost oprită de Claude Code din lipsă de memorie pe stația locală (15,4 GB RAM), după
  550 de CIK-uri. Cache-ul de fișiere al VM-ului Docker creștea cu fiecare pagină scrisă de
  PostgreSQL, iar `vmmemWSL` lua memoria din Windows. Pentru import, containerul TimescaleDB a primit
  temporar o limită de 3,5 GB (`docker update --memory`). Kernelul a reciclat cache-ul înăuntrul ei,
  iar Windows a păstrat ~2 GB liberi. După import limita a fost ridicată la 8 GB, peste memoria
  VM-ului.
- **A doua** a fost de zece ori mai lentă (400 de CIK-uri în 57 de minute) și a fost oprită. După
  anularea primei încercări, autovacuum găsise `sec_filings` gol. Planul verificării cheii externe
  fapt → raportare a devenit atunci o scanare secvențială: fiecare fapt parcurgea toate raportările
  scrise înaintea lui. Importul rulează acum cu `SET LOCAL enable_seqscan = off`.

Testele cu baza de date (`QUANT_DB_TESTS=1`) verifică importul pe o colecție mică:

- importul o singură dată și citirea după `accepted_at`;
- imuabilitatea colecției și refuzul unei colecții care crește după commit;
- oprirea la arhive lipsă sau modificate;
- refuzul unei raportări acceptate după descărcare.

### Limitări

- Portul este verificat pe raportările depuse din 2022, fereastra colectării de producție. Înainte de
  2022, regulile sunt aceleași, dar nu există o referință Java independentă.
- `accepted_at`, momentul acceptării în EDGAR, nu apare în companyfacts. Se ia din submissions, din
  intrarea cu același număr de accesiune, ca în colector. Un amendament (`/A`) trimite la ultima
  raportare de aceeași formă și cu aceeași dată de raportare acceptată înaintea lui.
- Companyfacts conține doar faptele XBRL ale raportării care le-a adus. Valorile comparative
  retratate apar sub accesiunea raportării noi, deci sunt cunoscute de la acceptarea ei.
- Hash-urile faptelor din producție nu pot fi comparate între rulări Java diferite (vezi mai sus).

## Prețurile istorice ale membrilor (2026-12-11)

Pasul 2 al pilotului: barele zilnice SIP brute, acțiunile corporative și calendarul Alpaca pentru
fiecare perioadă din componența reconstituită (V035), din 2016, cu ajustarea calculată de pipeline.
Codul este în `quant_research.price_history` (`fetch`, `check`, `import`), cu teste în
`research-engine/tests/test_price_history.py` și, cu baza de date,
`tests/integration/test_price_history_db.py`. Termenii Alpaca interzic redistribuirea prețurilor:
arhivele și rapoartele rămân în `local-backups/p4/prices/`, iar aici apar numai date, numere și
rapoarte între două prețuri.

### Liniile de preț

O perioadă din componență cere tickerul zilei între 400 de zile înainte (253 de sesiuni pentru
Momentum) și 220 de zile după ea (randamentele pe șase luni). Tickerul se urmărește peste
schimbările de simbol și se oprește unde aparținea altui titlu. Perioadele ale căror bare
tranzacționate se suprapun pe același ticker formează o linie.

- **Volum:** 1.014 perioade dau 1.016 părți. S&P 500 a ținut sub UA întâi clasa A, apoi clasa C,
  iar Wikipedia a păstrat FBHS după ce titlul a devenit FBIN. Rezultă 779 de linii, pe 857 de
  tickere și 2.751 de sesiuni.
- **Linii compuse:** 59 de linii trec prin mai multe tickere, iar 13 au mai mulți emitenți (CIK),
  toți revizuiți.
- **Tickere refolosite:** o planificare pe ferestre ar fi unit Dow Chemical cu Dow Inc. (DOW) sau
  Alcoa Inc. cu Alcoa Corporation (AA). Liniile se formează de aceea după barele tranzacționate, nu
  după ferestrele cerute.

### Descărcarea

`fetch` a citit pe 2026-12-11 calendarul, acțiunile corporative (34 de cereri, până la 2027-04-09,
fiindcă Alpaca datează unele dividende după data plății) și barele brute și ajustate ale celor 857
de tickere (`local-backups/p4/prices/bundles-20261211`, 105 MB, câte o arhivă cu SHA-256 per
răspuns, plus `manifest.json`). Fereastra este 2016-01-01 – 2026-12-10 și nu a avut eșecuri. Trei
workeri au împărțit o spațiere de 0,31 s între cereri. Cu un singur worker, răspunsurile lente
limitau descărcarea la ~14 tickere pe minut.

### Ajustarea și verificarea

Pipeline-ul calculează factorii. Închiderile ajustate Alpaca servesc doar la comparație. Fiecare
dintre cei 1.514.185 de pași dintre două bare tranzacționate ale aceluiași ticker se compară cu ele:

| Rezultat | Pași |
|---|---|
| Identic (diferență relativă ≤ 0,001) | 1.514.115 |
| Dividend listat de Alpaca sub două CUSIP-uri și aplicat de două ori | 28 |
| Spin-off evaluat altfel de Alpaca | 24 |
| Spin-off neajustat de Alpaca | 5 |
| Acțiune revizuită | 11 |
| Diferență explicată de o revizie de semnalare (KIM 2020-04-01, AZN 2026-02-02) | 2 |

Constatările despre datele Alpaca:

- **Dividendul:** factorul Alpaca este 1 − D/închiderea anterioară. Pipeline-ul folosește aceeași
  formulă.
- **Dubluri:** după o schimbare de CUSIP (reorganizări în holding sau redomicilieri la APA, LIN,
  MRVL, BG, STX și FRT; separarea AIV; consolidările SLG), Alpaca listează același dividend sub
  CUSIP-ul vechi și sub cel nou și îl aplică de două ori. Linia îl
  aplică o dată și păstrează dublura neaplicată, cu trimitere la original.
- **Spin-off-uri ca split-uri:** Alpaca înregistrează unele spin-off-uri ca reverse split cu rata
  veche 1. Cazurile sunt AA 2016-11-01, WRK 2016-05-16, TGNA 2017-06-01, DLPH 2017-12-05, EQT
  2018-11-13, ARNC 2020-04-01 și UTX 2020-04-03. La UTX, Carrier lipsește cu totul. Verificarea
  prețurilor refuză aceste „split-uri”, iar reviziile le tratează ca spin-off-uri.
- **Spin-off-uri ca valori proprii:** altele apar ca split cu o rată neîntreagă. DWDP 2019-04-02
  (1000:1487) și DD 2019-06-03 (10000:4725) se aplică, fiindcă prețurile se mișcă după ele. La AIV
  2020-12-15, rata 1000:9295 dublează spin-off-ul listat separat și se ignoră.
- **Evaluarea spin-off-urilor:** Alpaca le evaluează după alte prețuri decât prima închidere a
  copilului: MMM/SOLV −5%, FTV/RAL −12%, IP/SMDS chiar un factor negativ. Pipeline-ul folosește
  P/(P + acțiuni × închiderea copilului), cu ambele închideri din aceeași zi. Randamentul
  deținătorului peste ex-date trebuie să rămână între ±15%.
- **Acțiuni lipsă:** Alpaca nu are dividendul de clasă C al Under Armour (2016-04-08),
  recapitalizarea Liberty Media în acțiuni-tracker (LMCA/LMCK, 2016-04-18) și spin-off-ul nVent
  (PNR, 2018-05-01). Nici închiderile ei ajustate nu le reflectă, deci comparația nu le vede. Le
  prinde pragul de 1,5× pentru salturile închiderii ajustate. Reviziile le adaugă.
- **Același schimb, de două ori:** SIRI 2024-09-10 (1 la 10) apare și ca reverse split, și ca
  fuziune SIRI → SIRI; fuziunea se ignoră. Schimburile în același ticker se tratează ca split-uri:
  reorganizările 1:1 WELL, PEAK, KIM, PSA și ADR-urile AZN (1 la 0,5, neajustate de Alpaca).
- **Schimbări de simbol:** Alpaca nu are niciuna înainte de sfârșitul lui 2019. Reviziile adaugă
  TYC → JCI, AA → ARNC → HWM, AMSG → EVHC, Q → IQV, DWDP → DD și DISCA → WBD și resping WBDWV → WBD
  (tickerul când-emis).

### Reviziile

`infrastructure/reference-data/price-history-reviews.json` are 97 de intrări, fiecare cu dovadă și
dată:

- **8 schimbări de simbol**, dintre care o respingere;
- **16 schimbări de emitent:**
  - 14 continuări 1:1, cu 8-K12B sau 8-K12G3 pentru APA, AVGO (2016, 2018), LIN, WRK 2018, XOM,
    XRX, MRVL și BG; BLK, CI, DIS, FTI și VTRS au avut o acțiune nouă pe acțiune;
  - 2 titluri noi: SW (1 acțiune + 5 USD) și PSKY (numerar sau acțiuni, la alegere);
- **15 acțiuni Alpaca tratate altfel:** 11 spin-off-uri, 3 ignorate (RJF 2023-04-13, SIRI, AIV)
  și consolidarea HON 2026-06-29;
- **6 acțiuni adăugate;**
- **52 de semnalări explicate:**
  - 47 de salturi reale de piață, cu cauza lor: căderea petrolului din 2020-03-09, criza băncilor
    regionale din 2023, raportări cu 10-Q acceptat în ziua sau seara dinaintea saltului;
  - 3 linii noi în fereastră (UA.C, BATRA, BATRK);
  - 2 diferențe față de Alpaca (KIM, AZN).

Doi copii nu au bare utilizabile:

- **Millrose (LEN, 2025-01-21):** tranzacționează abia din 2025-02-07, deci părintele și copilul se
  evaluează la închiderile acelei zile.
- **Technip Energies (FTI, 2021-02-16):** se tranzacționează doar la Paris. Se evaluează la valoarea
  declarată de TechnipFMC (12,67 EUR, cursul VWAP din 2021-02-16), la ~1,21 USD/EUR.

### Ieșirile

108 linii se opresc din tranzacționare în fereastra lor. 67 nu au o acțiune terminală la Alpaca:
fuziuni dinainte de 2020, unde Alpaca are puține înregistrări, plus DISCK, RTN, WCG, ABMD și băncile
falimentare SIVB, FRC, SBNY. Ele sunt listate în validarea colecției. Randamentele ulterioare (pasul
6) trebuie să le evalueze din altă sursă.

### Aplicarea pe baza locală (2026-12-11)

1. **Backup verificat:** `local-backups/p4-v037-20261211/`, făcut cu `infrastructure/backup/backup.sh`
   în containerul TimescaleDB (client 18.4). Dump-ul are 4,01 GB și SHA-256 `869ba82b…d430`,
   verificat după copierea pe gazdă. `pg_restore --list` are 598 de intrări.
2. **Migrarea:** serviciul `database-migrations`. Cele 41 de fișiere SQL din imagine sunt identice
   (SHA-256) cu cele din depozit. Schema a trecut de la v036 la v037
   (`local-backups/migrate-v037-20261211.log`).
3. **Importul:** colecția `e3a8f3fd-fa13-47fc-9370-b7ee35f285f0`, cu `evidence_sha256`
   `48f45b9a…0682` (`local-backups/p4/prices/import-20261211.out`). Conține:
   - 2.751 de sesiuni;
   - 779 de linii, care servesc 1.016 părți de perioadă;
   - 1.515.028 de bare;
   - 18.987 de acțiuni, dintre care 6 adăugate prin revizie.

   Ca la V036, containerul a avut temporar o limită de 3,5 GB.

   O primă încercare a fost oprită în timpul scrierii, ca docstring-ul modulului să descrie metoda
   finală. Amprenta colecției include codul modulului. Tranzacția s-a anulat, iar tabelele au
   rămas goale.
4. **Al doilea import:** nu a schimbat nimic: aceeași colecție, `imported: false`
   (`local-backups/p4/prices/import-again-20261211.out`). După import, limita containerului a
   revenit la 8 GB.

Verificarea datelor scrise, citite cu rolul `quant_research`:

- **Perioadele:** toate cele 1.014 au cel puțin o linie.
- **Disponibilitatea:** nicio bară nu are alt `available_at` decât închiderea sesiunii + 16
  minute. Calendarul are 22 de închideri devreme.
- **Tratamentele:**

  | Tratament | Acțiuni |
  |---|---|
  | Aplicate | 18.648 |
  | Informative | 249 |
  | Neaplicate | 38 |
  | Terminale | 52 |
- **Raportul ajustat peste distribuirile revizuite:**

  | Eveniment | Raport brut | Raport ajustat |
  |---|---|---|
  | LMCA 2016-04-18 | 0,4872 | 0,9716 |
  | UA 2016-04-08 | 0,5065 | 1,0185 |
  | TGNA 2017-06-01 | 0,6466 | 1,0296 |
  | PNR 2018-05-01 | 0,6662 | 1,0039 |
  | UTX → RTX 2020-04-03 | 0,5805 | 1,0523 |
- **Accesul:** `quant_web` și `quant_ingestion` sunt refuzate.

### Limitări

- Spin-off-urile se evaluează la prima închidere a copilului. Este o aproximare: piața îl poate
  evalua altfel în primele zile.
- Pragul de 1,5× prinde distribuirile mari lipsă. O distribuire lipsă de sub o treime din valoare,
  pe care nici Alpaca nu o ajustează, poate trece neobservată.
- Fuziunile fără acțiune terminală lasă linia fără valoarea de ieșire (vezi mai sus).
- Dividendele în numerar se iau așa cum le listează Alpaca. O sumă greșită care apare la fel în
  închiderile ei ajustate nu e detectată.

## Profilurile istorice ale membrilor (2026-12-14)

Pasul 4 al pilotului: profilul fiecărui membru la fiecare sfârșit de lună, din SIC-ul emitentului
la data raportării, nu din SIC-ul de azi. Codul este în `quant_research.sec_profiles` (`fetch`,
`check`, `import`), cu teste în `research-engine/tests/test_sec_profiles.py` și, cu baza de date,
`tests/integration/test_sec_profiles_db.py`. Arhivele și rapoartele sunt în
`local-backups/p4/profiles/`. Antetele EDGAR sunt date publice SEC, fără prețuri.

### De ce antetele

SIC-ul din `research.sec_filings` (V036) este cel dat de API-ul submissions la descărcare, același
pe toate raportările unui CIK, ca în colector. Pentru o lună din trecut ar fi informație din viitor.
Antetul `.hdr.sgml` al fiecărei raportări păstrează `ASSIGNED-SIC` din ziua acceptării. 1.334 din
cele 44.506 raportări au în antet alt SIC decât cel de azi.

### Descărcarea

`fetch` a luat antetele celor 44.506 raportări ale colecției SEC `28244023…` pentru 756 de CIK-uri
(`local-backups/p4/profiles/headers-20261211`, câte o arhivă gzip per CIK, cu SHA-256 per antet,
plus `manifest.json`). Descărcarea a pornit pe 2026-12-11 la 13:58Z. A fost oprită de Claude Code
din lipsă de memorie pe stația locală după 418 CIK-uri și reluată pe 2026-12-14, cu doi workeri.
Ultimul antet a fost descărcat la 08:32Z. 19 CIK-uri au primit erori 502/504 de la SEC și au fost
descărcate la reluări. Toate cele 73 de antete ale ultimului CIK eșuat răspundeau normal la o
verificare separată.

### Verificarea

`check` nu găsește nicio problemă (`local-backups/p4/profiles/check-20261214.json`,
`evidence_sha256` `58836fd2…3aa8`). Fiecare antet aparține raportării sale: aceeași accesiune,
același formular, aceeași oră de acceptare, iar CIK-ul este printre cei care depun.

Constatările, informative:

- **Mai mulți emitenți (2.951 de raportări):** rapoarte combinate cu filiale, de exemplu American
  Electric Power. SIC-ul se ia din blocul CIK-ului membru.
- **Fără SIC atribuit (3 raportări):** primele trei raportări Ingersoll-Rand plc (Trane
  Technologies), din 2010. Nu afectează pilotul: din 2010-11-01 antetul are SIC 3822.

**Schimbările de SIC:** 58, la 54 de CIK-uri, între 2010 și 2026. 13 schimbă profilul:

| Companie | Acceptare | SIC | Profil |
|---|---|---|---|
| Weyerhaeuser | 2011-02-25 | 2400 → 6798 | GENERAL → EQUITY_REIT |
| American Tower | 2012-02-29 | 4899 → 6798 | GENERAL → EQUITY_REIT |
| Crown Castle | 2014-11-07 | 4899 → 6798 | GENERAL → EQUITY_REIT |
| Iron Mountain | 2015-04-30 | 4220 → 6798 | GENERAL → EQUITY_REIT |
| Equinix | 2015-10-30 | 4813 → 6798 | GENERAL → EQUITY_REIT |
| SBA Communications | 2017-03-01 | 4899 → 6798 | GENERAL → EQUITY_REIT |
| Leucadia / Jefferies | 2019-04-09 | 2011 → 6211 | GENERAL → FINANCIAL |
| Alliance Data / Bread Financial | 2024-02-20 | 7389 → 6141 | GENERAL → FINANCIAL |
| Broadridge | 2011-05-10 | 6199 → 7389 | FINANCIAL → GENERAL |
| Ingersoll-Rand (Trane) | 2010-11-01 | fără → 3822 | → GENERAL |
| GS Acquisition / Vertiv | 2020-03-11 | 6770 → 3679 | FINANCIAL → GENERAL |
| Churchill Capital IV / Lucid | 2021-05-14 | 6770 → 3711 | FINANCIAL → GENERAL |
| Vector Acquisition / Rocket Lab | 2021-05-24 | 6770 → 3760 | FINANCIAL → GENERAL |

Ultimele trei sunt SPAC-uri (SIC 6770) care au devenit companii operaționale.

### Profilurile în pilot

Regula este cea din producție (`scoring-inputs.sql`): SIC-ul ultimei raportări acceptate până la
sfârșitul zilei de sfârșit de lună (ora New York-ului), mapat cu `sec-sic-profiles-v2`. Componența
este reconstituirea din V035.

| Profil | Luni-membru 2017-01 – 2021-12 |
|---|---|
| GENERAL | 24.644 |
| EQUITY_REIT | 1.813 |
| INSURER | 1.473 |
| BANK | 1.341 |
| FINANCIAL | 1.332 |
| Nicio raportare cunoscută (`NO_FILING`) | 467 |
| Total | 31.070 |

`NO_FILING` cuprinde emitenții fără 10-K/10-Q (de exemplu cei străini, cu 20-F/40-F) și membrii
intrați înaintea primei lor raportări.

**Efectul SIC-ului de azi:** cu el, 123 de luni-membru din 2016–2026 ar avea alt profil, la 4
membri:

| Companie | Luni | Profil istoric | Cu SIC-ul de azi |
|---|---|---|---|
| Alliance Data (2016-01 – 2020-05) | 53 | GENERAL | FINANCIAL |
| Leucadia (2016-01 – 2019-03) | 39 | GENERAL | FINANCIAL |
| Yahoo (2016-01 – 2017-05) | 17 | GENERAL | nemapat (submissions nu mai dă un SIC) |
| SBA Communications (2016-01 – 2017-02) | 14 | GENERAL | EQUITY_REIT |

Celelalte schimbări către REIT au avut loc înainte de 2016, deci nu afectează fereastra.

**Băncile:** decizia utilizatorului din 2026-12-11 le exclude din pilot. Cele 1.341 de luni-membru
BANK rămân nescorate, cu `MISSING_REGULATORY_ANCHOR`, și apar separat în raportul de acoperire.
FR Y-9C istoric (FFIEC NIC) se adaugă înaintea evaluării pe 10 ani
([ROADMAP](../../ROADMAP.md)).

### Aplicarea pe baza locală (2026-12-14)

1. **Backup verificat:** `local-backups/p4-v038-20261214/`, făcut cu `infrastructure/backup/backup.sh`
   în containerul TimescaleDB (client 18.4). Dump-ul are 4,06 GB și SHA-256 `a48549ea…6d11`, verificat
   după copierea pe gazdă. `pg_restore --list` are 642 de intrări.

   O primă încercare a fost oprită de Claude Code din lipsă de memorie: cache-ul de pagini al
   VM-ului Docker crescuse până la 0,4 GB liberi în Windows. `pg_dump` a fost oprit în container, iar
   dump-ul parțial a fost șters. A doua încercare a rulat cu `web-ui` și `web-backend` oprite și cu
   containerul TimescaleDB limitat temporar la 3,5 GB. După import limita a revenit la 8 GB, iar
   containerele web au fost repornite.
2. **Migrarea:** serviciul `database-migrations`. Cele 42 de fișiere SQL din imagine sunt identice
   (SHA-256) cu cele din depozit. Schema a trecut de la v037 la v038
   (`local-backups/migrate-v038-20261214.log`).
3. **Importul:** colecția `e3a5a8d7-c688-4189-8e08-e9a8fa86ac04`, cu `evidence_sha256`
   `58836fd2…3aa8` și maparea `sec-sic-profiles-v2`
   (`local-backups/p4/profiles/import-20261214.out`). Conține 44.506 antete pentru 756 de CIK-uri.
4. **Al doilea import:** nu a schimbat nimic: aceeași colecție, `imported: false`
   (`local-backups/p4/profiles/import-again-20261214.out`).

Verificarea datelor scrise, citite cu rolul `quant_research`:

- **Antetele:** 44.506, adică câte unul pentru fiecare raportare; 3 fără SIC.
- **Momentul descărcării:** niciun antet nu are `retrieved_at` înaintea acceptării raportării.
- **Accesul:**
  - `quant_web` și `quant_ingestion` sunt refuzate;
  - `quant_scoring` are `UPDATE` și `DELETE` din grantul pe toată schema, ca la V036, dar o
    ștergere este refuzată de trigger (verificat într-o tranzacție anulată).

### Limitări

- `ASSIGNED-SIC` este clasificarea SEC, nu GICS. Sectoarele vin separat, din reviziile Wikipedia
  (pasul 3).
- Antetul dă SIC-ul din ziua acceptării. O reclasificare SEC între două raportări devine vizibilă
  abia la raportarea următoare.
- Băncile sunt excluse din pilot (vezi mai sus). Asigurătorii, REIT-urile și FINANCIAL au aceleași
  limite ca în producție ([ROADMAP](../../ROADMAP.md), P3).

## Sectoarele istorice ale membrilor (2026-12-14)

Pasul 3 al pilotului atribuie fiecărui membru sectorul GICS valabil la fiecare sfârșit de lună.
Sursa este revizia Wikipedia a listelor, salvată înainte de sfârșitul acelei zile, ora
New York-ului. Regula este cea din producție:

- **membrii S&P 500** iau sectorul din lista S&P;
- **membrii doar din Nasdaq-100** îl iau din tabelul Nasdaq-100 sau dintr-o revizuire locală.

Codul este în `quant_research.sector_history` (`fetch`, `check`, `import`), cu teste în
`research-engine/tests/test_sector_history.py` și, cu baza de date,
`tests/integration/test_sector_history_db.py`. Arhivele și rapoartele sunt în
`local-backups/p4/sectors/`. Wikipedia este sub licența CC BY-SA 4.0.

### Descărcarea

`fetch` a citit pe 2026-12-14, între 09:21:50Z și 09:25:23Z, istoricul celor trei pagini:

| Pagină | Revizii listate |
|---|---|
| Lista S&P 500 | 2.500 |
| Lista Nasdaq-100 | 29, mult timp o redirecționare |
| Articolul Nasdaq-100 | 1.500 |

A ales revizia valabilă la fiecare dintre cele 132 de sfârșituri de lună, 2015-12 – 2026-11, și a
descărcat conținutul celor 268 de revizii distincte în loturi de câte 10
(`local-backups/p4/sectors/revisions-20261214`, 33 MB, 36 de răspunsuri cu SHA-256). Luna 2015-12
nu are membri: servește doar căutării în urmă.

Nicio revizie S&P nu a fost inutilizabilă. O primă variantă, cu câte o cerere per revizie, primea
429 de la Wikipedia și ar fi durat ~2,5 ore. Ea a fost oprită și înlocuită.

### Ce dau sursele

- **Lista S&P 500** are coloanele GICS Sector și CIK în toate reviziile.
- **Pagina listei Nasdaq-100** nu are nicio lună cu un tabel GICS utilizabil.
- **Articolul Nasdaq-100:**
  - are coloana GICS între 2020-12 și 2025-09 (58 de luni);
  - înainte de 2020-12, tabelul nu avea sector;
  - din 2025-10, articolul și lista arată industrii ICB, nu GICS.
- **Adoptarea schimbărilor GICS pe Wikipedia:**
  - Real Estate, creat de GICS din 2016-09-01, apare în lista S&P abia în revizia din 2016-11. În
    2016-09 și 2016-10, REIT-urile S&P (AMT, CCI) sunt încă Financials, iar Equinix e IT.
  - Communication Services apare chiar din 2018-09.
  - Reclasificarea din 2023-03 apare în aceeași lună.
- **Numele de sector:** se păstrează cele din acea vreme. Wikipedia scrie uneori
  „Telecommunications Services” și „Communications Services”; cele două grafii se mapează explicit
  la numele GICS.

### Verificarea

`check` nu găsește nicio problemă (`local-backups/p4/sectors/check-20261214.json`,
`evidence_sha256` `27df8520…3be4`). Toate cele 67.831 de luni-membru (CIK × sfârșit de lună) au un
sector:

| Sursă și potrivire | Luni-membru |
|---|---|
| Lista S&P a lunii, după CIK | 65.076 |
| Lista S&P a lunii, după simbol | 399 |
| O listă S&P anterioară, după CIK | 9 |
| Articolul Nasdaq-100 al lunii, după simbol | 1.116 |
| Un articol Nasdaq-100 anterior, după simbol | 139 |
| Revizuire locală | 1.087 |
| Corectură locală | 5 |

- **Potrivirile S&P după simbol:** aparțin a 25 de companii, mai ales reorganizări în holding (MDT,
  MYL, LLL, CI, DIS, AVGO, APA). Wikipedia păstrează pentru ele CIK-ul vechii entități.
- **O listă anterioară:**
  - se folosește când membrul lipsește din lista lunii: a fost scos înainte de data efectivă sau
    tabelul Nasdaq nu mai are GICS;
  - nu are limită de vechime, fiindcă e informație cunoscută la acea dată. Vechimea maximă este de
    14 luni, la membrii doar din Nasdaq-100 de după 2025-09;
  - se potrivește după simbol numai în perioada de membru a companiei. Altfel, noul Sandisk (SNDK,
    2025) ar fi luat sectorul vechiului SanDisk, membru S&P până în 2016.
- **Comparația cu producția:** sectorul istoric coincide cu instantaneele de producție
  `sp500-2026-08-27.csv` și `sp500-2026-09-26.csv` la toate cele 503 companii, la 2026-08-31 și
  2026-09-30.
- **Diferențe față de articolul Nasdaq-100:** sunt 27 de luni-membru, la 5 membri din ambii
  indici, în 2023-03 – 2023-08. Articolul Nasdaq a întârziat reclasificarea din 2023, iar sectorul
  S&P are prioritate, ca în producție.
- **Schimbările de sector:** sunt 98, aproape toate la cele trei schimbări GICS (2016-11 pe
  Wikipedia, 2018-09, 2023-03). Nu rămâne nicio schimbare anulată în cel mult două luni.

Luni-membru pe sector în pilot (2017-01 – 2021-12):

| Sector | Luni-membru |
|---|---|
| Information Technology | 4.602 |
| Consumer Discretionary | 4.416 |
| Industrials | 4.201 |
| Financials | 3.999 |
| Health Care | 3.825 |
| Consumer Staples | 2.012 |
| Real Estate | 1.875 |
| Energy | 1.695 |
| Utilities | 1.686 |
| Materials | 1.591 |
| Communication Services | 1.057 |
| Telecommunication Services | 111 |

### Revizuirile

`infrastructure/reference-data/sector-history-reviews.json` are 69 de intrări, acceptate de
utilizator pe 2026-12-14. Fiecare are perioada, sectorul, temeiul și dovada, cu numărul reviziei
Wikipedia. O revizuire este cunoaștere de azi, nu din acea lună: rândurile ei nu au `available_at`.

| Temei | Intrări | Cazuri |
|---|---|---|
| `LATER_LIST` | 41 | Sectorul din prima listă ulterioară. Membri S&P adăugați chiar la sfârșit de lună, înainte ca lista să fie actualizată (LIN, CE, BIO, TYL, TDY, TER, ETSY, CTLT, SNDK, CRH, CVNA, OKTA), și membri doar din Nasdaq-100 înainte de 2020-12, a căror subindustrie nu s-a mutat |
| `GICS_CHANGE` | 8 | Sectorul ulterior, dus înapoi peste schimbarea din 2018-09-29 așa cum s-a mutat aceeași subindustrie la membrii S&P (Alphabet, EA, Discovery, Comcast, AT&T, eBay): Baidu și NetEase din IT, Sirius și Liberty Global din Consumer Discretionary, T-Mobile și Vodafone din Telecommunication Services, MercadoLibre din IT în Consumer Discretionary; SBA în Real Estate din 2016-09-01 |
| `PEERS` | 7 | Companii care nu apar în nicio listă cu GICS: Vodafone, BioMarin, Qurate, Liberty Media, Liberty Global, Shire, Insmed, după membrii S&P cu aceeași activitate |
| `PRODUCTION_REVIEW` | 7 | Membri doar din Nasdaq-100 din perioada ICB (ALNY, FER, NBIS, ALAB, CRWV, RKLB, SPCX), după `local-sector-reviews.json` |
| `CORRECTION` | 5 | Erori de editare din lista S&P, valabile o lună (detalii mai jos) |
| `NO_SOURCE` | 1 | SBA, 2016-01 – 2016-08: n-a fost nici în S&P 500, nici în S&P 400, așa că rămâne fără sector (8 luni-membru, în afara pilotului) |

Corecturile:

- **Revizia 843790751 (2018-05):** inversează sectoarele lui Wynn Resorts (Health Care) și
  ABIOMED (Consumer Discretionary, Hotels, Resorts & Cruise Lines), adăugat în acea lună.
- **Revizia 889061070 (2019-03):** trece Visa și Mastercard la Financials / „Credit Card Services”
  și Weyerhaeuser la Materials / „Lumber & Wood Production”. Niciuna nu este o subindustrie GICS,
  iar revizia următoare revine. Visa și Mastercard au trecut la Financials abia în 2023.

### Aplicarea pe baza locală (2026-12-14)

1. **Backup verificat:** `local-backups/p4-v039-20261214/`, făcut cu `infrastructure/backup/backup.sh`
   în containerul TimescaleDB (client 18.4). Dump-ul are 4,06 GB și SHA-256 `d4c473b4…13e7`, verificat
   după copierea pe gazdă. `pg_restore --list` are 666 de intrări.

   La fel ca la V038, `web-ui` și `web-backend` au fost oprite, iar containerul TimescaleDB a fost
   limitat temporar la 3,5 GB. IntelliJ a fost închis, ca Windows să aibă 5,2 GB liberi.
2. **Migrarea:** serviciul `database-migrations`. Cele 43 de fișiere SQL din imagine sunt identice
   (SHA-256) cu cele din depozit. Schema a trecut de la v038 la v039
   (`local-backups/migrate-v039-20261214.log`).
3. **Importul:** colecția `7a2163fb-23ac-4e36-b933-556e2c77f44e`, cu `evidence_sha256`
   `27df8520…3be4`, pentru 2015-12 – 2026-11 (`local-backups/p4/sectors/import-20261214.out`).
   Conține 67.831 de luni-membru și cele 69 de revizuiri.
4. **Al doilea import:** nu a schimbat nimic: aceeași colecție, `imported: false`
   (`local-backups/p4/sectors/import-again-20261214.out`). Limita containerului a revenit la 8 GB,
   iar containerele web au fost repornite.

Verificarea datelor scrise, citite cu rolul `quant_research`:

- **Sursele:**

  | Sursă | Potrivire | Luni-membru |
  |---|---|---|
  | `SP500` | `CIK` | 65.085, dintre care 9 dintr-o listă anterioară |
  | `SP500` | `SYMBOL` | 399 |
  | `NASDAQ100_ARTICLE` | `SYMBOL` | 1.255, dintre care 139 dintr-o listă anterioară |
  | `LOCAL_REVIEW` | `REVIEW` | 1.087, dintre care 8 fără sector |
  | `LOCAL_REVIEW` | `CORRECTION` | 5 |
- **Disponibilitatea:** nicio revizie folosită nu e salvată după sfârșitul zilei de sfârșit de
  lună, ora New York-ului.
- **Accesul:**
  - `quant_web` și `quant_ingestion` sunt refuzate;
  - `quant_scoring` are `DELETE` din grantul pe toată schema, dar ștergerea este refuzată de
    trigger.

### Limitări

- Wikipedia este un intermediar pentru GICS, nu clasificarea licențiată. Erorile de editare care
  durează mai mult de două luni sau care nu revin nu sunt detectate automat.
- Real Estate apare pe Wikipedia cu două luni întârziere (2016-09 și 2016-10, înaintea pilotului).
- Revizuirile `LATER_LIST`, `GICS_CHANGE`, `PEERS` și `PRODUCTION_REVIEW` folosesc cunoștințe
  ulterioare lunii. Ele privesc 1,6% din lunile-membru și 2,6% în pilot (796 din 31.070), aproape
  toate la membri doar din Nasdaq-100 dinainte de 2020-12.
- Din 2025-10, membrii noi doar din Nasdaq-100 depind de revizuiri, până când apare o sursă GICS.

## Secțiunea transversală istorică (2026-12-14)

Pasul 5 al pilotului construiește, pentru fiecare sfârșit de lună, secțiunea transversală a
membrilor în contractul `scoring-inputs.sql`. O pregătește cu `canonical-preparation-v6` și o
scorează cu modelul 1.7.0, prin aceleași funcții ca o publicație.

- **Codul:** `quant_research.historical_scores` și `sql/historical-inputs.sql`, cu teste în
  `research-engine/tests/test_historical_scores.py` și, cu baza de date,
  `tests/integration/test_historical_scores_db.py`.
- **Clasele principale:** clasa principală a celor 9 emitenți cu mai multe titluri este în
  `infrastructure/reference-data/historical-primary-classes.json`: clasa A, ca în producție.
- **Dovezile:** documentele au prețuri și rămân în `local-backups/p4/scores/`. Amprentele și
  numărătorile pe lună sunt în
  [historical-scores-20261214.json](historical-scores-20261214.json).

Regulile, pe lângă cele din [Research Engine](../../RESEARCH-ENGINE.md):

- **Momentul:** cel din producție pentru o publicație lunară (`NEXT_OPEN_MINUS_30M_V1`), pe
  sesiunile colecției de prețuri.
- **Prețurile:** ajustarea la sesiunea următoare înmulțește factorii acțiunilor de după ea în
  aceeași ordine ca factorii stocați pe bare.
- **Sectorul:** este cel al ultimului sfârșit de lună cunoscut la cutoff. Pentru o ultimă sesiune
  într-o vineri 28, este sfârșitul calendaristic al lunii. Un membru ieșit înaintea lui păstrează
  sectorul ultimei luni în care apare.
- **Acțiunile în circulație:** se leagă de titlu numai când emitentul are un singur titlu în
  secțiune, regula colectorului. Un emitent cu mai multe clase rămâne fără capitalizare, ca în
  modelul 1.5+.
- **Identificatorii:** sunt UUID-uri deterministe, derivate din linia de preț, CIK și faptul SEC.

### Comparația cu publicația 1.7.0 de producție

`compare --run-id c8a1f026` reconstruiește din colecțiile de cercetare secțiunea publicației din
2026-12-08, cu momentul ei: cutofful 2026-12-09T10:48Z, sectoarele din 2026-11-30 și raportările
depuse din 2022, ca în colecția de producție.

| | Cercetare | Producție |
|---|---|---|
| Titluri | 518 | 518 |
| Scorate | 512 | 511 |

Sunt 513 titluri comune, iar 510 sunt scorate în ambele. Pe cele 404 companii GENERAL scorate în
ambele, corelația rangurilor scorului final este 0,995. Pe familii este 0,9993 la Value, 0,9993 la
Quality și 0,988 la Momentum. Pe toate cele 510 este 0,960, din cauza băncilor.

Diferențele au toate cauză cunoscută:

- **Componența:** OKTA, RKT, SN, TWLO și VYLR apar numai la cercetare; AES, CTVA, KVUE, TECH și
  WBD numai în producție. Reconstituirea S&P 500 este ancorată pe 2026-12-07, instantaneul de
  producție este mai vechi. MRNA apare în Nasdaq-100 numai la cercetare, a cărei reconstituire
  Nasdaq-100 se oprește la 2026-10-24.
- **Băncile:** producția le scorează cu FR Y-9C. Pilotul nu are Y-9C istoric, așa că la cercetare
  au numai Momentum.
- **Momentum:** 8 titluri diferă cu peste 0,1%.
  - Spin-off-urile APTV, BDX, CMCSA, FDX, HON, SKYD și SPGI sunt aplicate la cercetare cu factorul
    verificat la pasul 2, iar producția folosește ajustarea Alpaca.
  - BNY are și o schimbare de simbol (BK în BNY).
  - Celelalte diferențe sunt sub 0,1%.
- **Faptele (12 emitenți):** BBY, CASY, CRM, DELL, DG, HPQ, HRL, LULU, MDT, ULTA, VEEV și BF.B au
  raportări acceptate în noiembrie–decembrie, înainte de cutoff. Producția le-a colectat după
  ultima colectare (2026-12-02). Aceleași companii, plus ARES și HOOD, au alte acțiuni în
  circulație.
- **Utilitățile (de exemplu AEP și DUK):** ultimele raportări combinate nu au fapte mapate
  (nici în producție). Cercetarea ia ultima raportare acceptată (`NO_MAPPED_FACTS`). Producția
  alege între observațiile salvate în același moment după cheia observației. Limitarea e soft,
  deci rândurile sunt scorate în ambele.
- **Volumul median:** diferă la 36 de titluri, fără a schimba vreo excludere. Cauza nu a fost
  investigată.
- **Titlurile noi (FDXF, HONA, SPCX):** au alt număr de sesiuni, dar sub 252 în ambele.

### Pilotul cu maparea v3

`build` a construit cele 60 de luni ale pilotului, 2017-01 – 2021-12
(`local-backups/p4/scores/pilot-v3-20261214`, 834 MB, cca. 90 s pe lună). Nu există nicio problemă
de componență sau de clasă principală.

**Spațiul local (2026-12-16):** pentru a elibera spațiu, s-au șters intrările (`inputs`, 3,3 GB) piloților v3, v4,
1.8.0 și 1.9.0. Scorurile, rezumatele lunare și manifestele lor au rămas. Intrările se refac cu `build`, din
colecțiile din bază. Verificarea pe câte o lună din fiecare pilot a dat aceleași scoruri și aceleași intrări, octet cu
octet, în afară de amprenta codului (`sourceSha256`), care s-a schimbat de atunci. Pilotul 1.10.0 era inclus, fișier cu
fișier, în `dev-1.10.0-20261216`, deci i-a rămas doar manifestul. Intrările din `dev-1.11.0-20261216` sunt legături
(hard links) către cele din `dev-1.10.0-20261216`: nu se modifică pe loc.

- **Acoperirea:** sunt 520–529 de titluri pe lună, 31.417 luni-titlu în total. Doar 169 sunt
  excluse:

  | Motiv | Luni-titlu |
  |---|---|
  | `NO_VALID_NORMALIZED_METRICS` | 125 |
  | `PRICE_BELOW_MINIMUM` | 24 |
  | `INCOMPLETE_LIQUIDITY_WINDOW` | 15 |
  | `ILLIQUID` | 5 |
  | `INACTIVE_OR_UNSUPPORTED_SECURITY` | 3 |
  | `MISSING_SCORE_DATE_PRICE` | 3 |
  | `NOT_REPORTED` | 3 |
- **Băncile:** toate cele 1.341 de luni-titlu BANK sunt eligibile numai cu Momentum, pentru că
  `MISSING_REGULATORY_ANCHOR` este o limitare soft în modelul 1.7.0. Potrivit deciziei din
  2026-12-11, evaluarea trebuie să excludă profilul BANK până la importul FR Y-9C istoric.
- **Rândurile din afara profilului GENERAL:** cca. 105 pe lună: bănci, REIT-uri, asigurători și
  alte financiare.
- **Reproducerea:** construcția a rulat înaintea opțiunii `--sec-mapping`. Codul final reproduce
  luna 2017-01 identic: secțiunea, rândurile pregătite și scorurile. Singura diferență este
  amprenta codului din cerere.

Ponderea companiilor GENERAL scorate cu toate cele trei familii crește însă în timp. Cauza este
maparea `sec-us-gaap-v3`, construită pe raportările din 2022:

| An | 3 familii (v3) | 3 familii (v4) | Doar Momentum (v3) | Doar Momentum (v4) |
|---|---|---|---|---|
| 2017 | 50,4% | 68,4% | 15,2% | 3,2% |
| 2018 | 56,5% | 68,4% | 11,6% | 2,9% |
| 2019 | 63,2% | 68,8% | 5,1% | 2,4% |
| 2020 | 67,8% | 70,0% | 4,0% | 3,1% |
| 2021 | 69,3% | 71,6% | 4,3% | 3,4% |

În ambele construcții, ca și în producție, `ebit_ev` și `roic` lipsesc la cca. 95% dintre
companiile GENERAL. Cauza nu ține de istoric și nu a fost investigată aici.

## Maparea SEC v4 pentru istoric (2026-12-14)

Conceptele care lipsesc din v3 au fost găsite în pachetele companyfacts locale, pe raportările
10-K/10-Q depuse în 2016 (771 de CIK-uri):

| Metrică | Concept care lipsește din v3 | CIK-uri |
|---|---|---|
| `PRETAX_INCOME` | `IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments` | 353 |
| `OPERATING_CASH_FLOW` | `NetCashProvidedByUsedInOperatingActivitiesContinuingOperations` | 306 |
| `COST_OF_REVENUE` | `CostOfGoodsSold` | 208 |

Conceptul din v3 pentru profitul înainte de impozit apare la 360 de CIK-uri. V040 adaugă conceptele
ca rezervă în `sec-us-gaap-v4` ([Database](../../DATABASE-MIGRATIONS.md)).

Aplicarea pe baza locală (2026-12-14):

1. **Backup verificat:** `local-backups/p4-v040-20261214/`. Dump-ul are 4,06 GB și SHA-256
   `4b85b3d2…213e`, verificat după copierea pe gazdă. `pg_restore --list` are 690 de intrări.
2. **Migrarea:** cele 44 de fișiere SQL din imagine sunt identice cu cele din depozit. Schema a
   trecut la v040 (`local-backups/migrate-v040-20261214.log`).
3. **Colecția SEC v4:** `e622a211-aa77-4501-8cd5-c932ec7ecb9b`, din aceleași pachete ca v3
   (`sec_history import --mapping sec-us-gaap-v4`). Are aceleași 44.506 raportări și 2.598.590 de
   fapte, față de 2.497.873 în v3.
4. **Colecția de antete:** `af151bcb-9670-46c0-bf41-533b523d1ef2`, din arhiva pasului 4
   reambalată pentru noua colecție. Corpul fiecărui antet și SHA-256 al lui sunt neschimbate;
   manifestul păstrează originea (`repackagedFrom`).
5. **Pilotul v4:** `build --sec-mapping sec-us-gaap-v4`
   (`local-backups/p4/scores/pilot-v4-20261214`, 873 MB), cu același cod, aceleași 31.417 luni-titlu și
   aceleași 169 de excluderi. Acoperirea pe familii devine aproape constantă în timp (tabelul de
   mai sus).

Efectul pe o secțiune actuală: pe datele publicației din 2026-12-08, v4 schimbă valorile pregătite
a 65 de companii.
- **Profitul înainte de impozit:** schimbarea principală. Conceptul de rezervă este folosit și azi,
  de exemplu de AKAM, GIS, TMO și UBER.
- **Fluxul de numerar operațional:** de exemplu, la GD, JCI și T.
- **Scorurile:** 262 dintre cele 512 scoruri rămân identice. Corelația rangurilor dintre v3 și v4
  este 0,991.

Modelul 1.7.0 cere în continuare v3. Folosirea v4 cere un model nou:
[1.8.0](#modelul-180-2026-12-15).

## Randamentele ulterioare și panoul (2026-12-15)

Pasul 6 al pilotului calculează ce a urmat după fiecare secțiune lunară și scrie panoul pe care îl
citește `quant_research.validation`. Regulile sunt în [Research Engine](../../RESEARCH-ENGINE.md).

- **Codul:** `quant_research.historical_returns`, cu teste în
  `research-engine/tests/test_historical_returns.py` și, cu baza de date,
  `tests/integration/test_historical_returns_db.py`.
- **Dovezile:** panourile sunt în `local-backups/p4/returns/pilot-v3-20261215` și
  `pilot-v4-20261215`. Acoperirea pe lună, profil și sector, ieșirile și amprentele sunt în
  [forward-returns-20261215.json](forward-returns-20261215.json).

### Acoperirea

Cele două panouri diferă numai prin scoruri și familiile disponibile. Fiecare are 29.902 de
luni-titlu din cele 31.417 ale pilotului:

| Starea | Luni-titlu |
|---|---|
| În panou | 29.902 |
| BANK, fără FR Y-9C istoric | 1.341 |
| Nescorate (motivele din pasul 5) | 169 |
| Fără tranzacție la execuție | 5 |

- **Profilurile din panou:** 24.849 GENERAL, 1.801 EQUITY_REIT, 1.460 INSURER, 1.332 FINANCIAL și
  460 UNKNOWN. Cele din afara profilului GENERAL au numai Momentum.
- **Acoperirea lunară:** 98,6–100% din membrii care nu sunt bănci.
- **Fără tranzacție la execuție:** DOW și DD (2017-08-31), ANDV (2018-09-28), SCG (2018-12-31) și
  LLL (2019-06-28) au fost preluate chiar la sfârșitul lunii. Nu mai puteau fi cumpărate.
- **Capitalizarea:** lipsește la 2.644 de luni-titlu (8,8%), mai ales la emitenții cu mai multe
  clase (Alphabet, Facebook, Visa, Mastercard). Vederea `cap_weight` nu îi conține, deci nu este un
  benchmark de piață.

### Ieșirile

În intervalele panoului, 55 de titluri ies din tranzacționare: 49 de luni-titlu în prima lună și
301 în șase luni.

| Dovada | Titluri |
|---|---|
| Acțiune terminală Alpaca | 14 |
| Revizuire cu 8-K: fuziune | 38 |
| Revizuire cu 8-K: titlul a continuat sub alt ticker (YHOO, WYN, DPS) | 3 |

8-K-urile au fost descărcate de pe EDGAR pe 2026-12-15
(`local-backups/p4/returns/exits-20261215`, cu SHA-256). Ultima închidere s-a comparat cu termenii:

| Verificarea | Titluri |
|---|---|
| Diferență de cel mult 2% | 45 |
| Diferență explicată în revizuire (GGP, RTN) | 2 |
| Succesorul nu are prețuri în colecție (SE, RAI, SHPG, NFX, KSU) | 5 |
| Titlul a continuat, fără termeni | 3 |

Raportul exact nu se publică. Împreună cu suma publică a unei fuziuni în numerar, ar da prețul
Alpaca. Când schimbul de acțiuni a avut efect abia în sesiunea următoare, succesorul se evaluează la
prima lui deschidere.

### Verificările

- **Integritatea temporală:** în cele 60 de secțiuni, niciun fapt nu are `availableAt` după cutoff,
  nicio perioadă nu se termină după data scorului și niciun preț nu este ulterior ei.
- **Recalcularea:** 6.000 de rânduri alese aleator, cu câte două randamente, au fost recalculate
  separat din deschiderile brute și din acțiunile corporative aplicate. Nu există nicio diferență
  peste 1e-9. Recalcularea folosește aceiași factori V037, deci nu îi verifică pe ei.
- **Deschiderile:** două sunt la peste 25% de închiderea aceleiași zile: CCL 2020-04-01 și MRNA
  2020-12-01. Au rămas în panou.
- **Reproducerea:** construcția repetată dă același panou (SHA-256).
- **Fluxul:** `placebo` trece panoul prin validator pe partiția de dezvoltare. IC-ul mediu al
  scorurilor aleatoare este −0,009 (t = −1,84, 31 de luni), sub pragul de 2. Starea este
  `DIAGNOSTIC_ONLY`.

Performanța modelului **nu** a fost calculată. Alegerea între v3 și v4 trebuie făcută pe acoperire,
înainte ca rezultatele să fie văzute.

### Limitări

- Suma primită la o ieșire stă în numerar fără dobândă. La titlurile care au continuat sub alt
  ticker, deținătorul real ar fi avut randamentul acelui titlu.
- Execuția este la prima tranzacție a zilei, fără slippage. Validatorul aplică 5–50 de puncte de
  bază pe parte.
- Validatorul împarte pilotul 60/20/20. Tot pilotul este însă în partiția de dezvoltare a istoricului
  de ~10 ani.

## Modelul 1.8.0 (2026-12-15)

Utilizatorul a ales maparea v4 pentru evaluarea pilotului, pe acoperire, înainte ca vreo performanță să
fie calculată. Modelul 1.8.0 are aceleași profiluri, formule, ponderi și praguri ca 1.7.0. Diferă
numai:
- maparea SEC: `sec-us-gaap-v4`;
- pregătirea: `canonical-preparation-v7`, adică v6 cu regula emisiunii zero a băncilor aplicată pe v4.

Amprenta manifestului este `64061259…e0ac`, iar revizia de înghețare este `model_1_8_0`.

### Verificările

- **Fixture-ul:** aceleași rânduri pregătite ca la 1.7.0 dau aceleași rezultate, iar certificarea trece.
- **Publicațiile existente:** documentele publicațiilor `950bea6b` (1.6.0) și `c8a1f026` (1.7.0) se
  reproduc identic cu noul cod.
- **Pilotul:** `historical_scores build --model 1.8.0` a construit cele 60 de luni
  (`local-backups/p4/scores/pilot-1.8.0-20261215`). În toate, raportul este identic cu cel al
  experimentului v4 pe 1.7.0, în afară de versiune și de amprenta manifestului.

### Starea

1.8.0 este un candidat pentru cercetare. Nu este înregistrat în bază și comanda lunară nu îl alege,
deci publicația din decembrie rămâne pe 1.7.0. Trecerea producției pe 1.8.0 cere:
1. acordul utilizatorului;
2. v4 în colector (`FilingFacts.SEC_MAPPINGS`) și în `publication/inputs.py`;
3. o colectare SEC pe v4;
4. o migrare care înregistrează modelul și îl adaugă la modelele flexibile;
5. 1.8.0 în `SUPPORTED`.

## Evaluarea pilotului pe partiția de dezvoltare (2026-12-15)

Pasul 7 al pilotului: modelul 1.8.0, prin `quant_research.validation --partition development`, cu
pragurile fixate dinainte. Panoul are aceeași amprentă ca panoul v4 (`6eece05c…`). Partiția are 36 de
luni (2017-01 – 2019-12) și 17.867 de rânduri, fără bănci. Partițiile de validare (2020) și finală
(2021) nu au fost evaluate. Cifrele complete sunt în
[pilot-evaluation-20261215.json](pilot-evaluation-20261215.json).

### Rezultatul

**Modelul nu trece niciun prag de performanță.** Trece doar cel de acoperire.

| Verificare | Prag | Rezultat |
|---|---|---|
| IC de rang pe 6 luni | ≥ 0,02 | −0,017 |
| t al IC (HAC) | ≥ 2 | −0,59 (31 de luni) |
| t al diferenței Q1 − Q5, la 10 bps | ≥ 2 | −0,33 |
| Quintile în ordine descrescătoare | da | nu; Q4 este cea mai bună |
| Top 20 față de ponderarea egală, la 10 bps | > 0 | −0,61% pe lună |
| Information ratio top 20 | > 0 | −1,20 |
| Câștig la 25 bps | > 0 | negativ |
| Acoperirea membrilor | ≥ 90% | trece |

IC-ul și diferența Q1 − Q5 nu se deosebesc statistic de zero. Pe această perioadă, modelul nu arată
nici putere predictivă, nici o inversare dovedită.

### Verificarea independentă

[pilot_diagnostics.py](pilot_diagnostics.py) recalculează IC-ul separat de validator și obține aceeași
valoare. Scorul din panou este compozitul publicat, iar rangul 1 are cel mai mare scor în fiecare lună.

### Descompunerea (exploratorie)

A fost aleasă după ce rezultatul a fost văzut. Explică, dar nu justifică singură o schimbare.

| Familie | IC 6 luni | t | IC 1 lună | t |
|---|---|---|---|---|
| Value (50%) | −0,072 | −2,68 | −0,035 | −2,02 |
| Quality (30%) | 0,025 | 0,84 | 0,007 | 0,63 |
| Momentum (20%) | 0,022 | 1,09 | 0,007 | 0,34 |

- **Familia Value trage compozitul în jos** și are ponderea cea mai mare. Sunt numai trei ani, un
  singur regim de piață.
- **Pe ani**, IC-ul mediu pe 6 luni este 0,040 (2017), −0,075 (2018) și −0,017 (2019, 7 luni).

### Metricile care lipsesc

99,7% dintre rânduri sunt PARTIAL. În lunile verificate (2017-01, 2018-06, 2019-12), niciun scor
GENERAL nu are toate cele 7 metrici:
- `ebit_ev` și `roic` nu se normalizează la nicio companie. Cauza este aproape mereu `NOT_REPORTED`;
  la puținele companii care au valoarea, grupul este prea mic (`NO_COMPATIBLE_COHORT`);
- `book_market` lipsește la aproximativ două treimi.

Publicația de producție `c8a1f026` (1.7.0, 2026-12-08) are același tipar: 405 din 405 scoruri GENERAL
sunt PARTIAL, iar `ebit_ev` și `roic` lipsesc la toate. Deci nu este un defect al pilotului. În fapt,
Value înseamnă mai ales FCF/capitalizare, iar Quality nu conține ROIC. Pilotul măsoară modelul așa cum
rulează, nu formula completă. Cauza este în
[secțiunea următoare](#de-ce-lipsesc-ebit_ev-și-roic-2026-12-15).

### Limite

- 36 de luni și 31 de observații IC suprapuse pe 6 luni sunt prea puține pentru un verdict.
- Băncile lipsesc din pilot, iar capitalizarea există la 91% dintre rânduri.
- Starea rămâne `DIAGNOSTIC_ONLY`. Orice variantă aleasă pe aceste luni trebuie confirmată pe date
  nefolosite.

## De ce lipsesc `ebit_ev` și `roic` (2026-12-15)

Analiză numai cu citire, pe publicația `c8a1f026` (412 companii GENERAL) și pe fișierele companyfacts
din `local-backups/p4/sec/bundles-20261211`. Scripturile sunt în
`local-backups/p4/missing-components-20261215`. Modelul nu a fost schimbat.

Formulele cer fiecare componentă raportată explicit (`missing_components: NEVER_ASSUME_ZERO`).
`ebit_ev` cere 7 componente SEC, iar `roic` cere 8 plus soldurile de acum un an. Au toate componentele
2 companii din 412, sub minimul unui grup de comparație.

| Componentă | Au valoarea, producție | Cauza principală |
|---|---|---|
| `INTEREST_EXPENSE_TTM` | 77 (266 din 417 la 2019-12) | conceptul s-a schimbat |
| `COMMON_EQUITY` | 148 | depinde de acțiunile preferențiale |
| `PREFERRED_EQUITY` | 159 | linia este omisă când nu există |
| `DEBT_CURRENT` | 179 | alt concept, sau nicio datorie curentă |
| `MINORITY_INTEREST` | 198 | linia este omisă când nu există |
| `DEBT_NONCURRENT` | 230 | alt concept |

1. **Dobânda (mapare, problemă nouă în producție).** Maparea citește numai `InterestExpense`. Dintre
   cele 335 de companii fără valoare, 192 raportează la aceeași dată `InterestExpenseNonoperating`,
   36 `InterestExpenseDebt` și 18 `InterestAndDebtExpense`. În 2019-12, `InterestExpenseNonoperating`
   nu apare între alternativele frecvente.
2. **Acțiunile preferențiale și interesele minoritare (derivare).** O companie care nu le are omite
   linia, iar modelul tratează omisiunea ca lipsă.
   - Preferențiale: din 253 fără valoare, 207 nu au raportat nicio valoare din 2018 încoace, iar 25
     raportează zero acțiuni.
   - Interese minoritare: din 214 fără valoare, la 118 bilanțul se închide fără ele (datorii + capital
     = total pasiv), la 13 capitalul total este egal cu al părintelui, iar 36 nu au raportat
     niciodată conceptul. La 14 există dovezi că suma nu este zero.
3. **Datoria (mapare și definiție).** Multe companii raportează datoria împreună cu leasingul
   financiar (`LongTermDebtAndCapitalLeaseObligations…`) sau `DebtCurrent`, care include și
   împrumuturile pe termen scurt. Acestea nu sunt sinonime exacte ale conceptelor actuale.

`book_market` lipsește din cauza punctului 2: capitalul comun se derivă numai când preferențialele sunt
raportate, deși capitalul părintelui există la 385 de companii.

### Simularea acoperirii

Câte companii au toate inputurile SEC, dacă s-ar rezolva fiecare cauză (producție, 412 companii):

| Cauze rezolvate | `ebit_ev` | `roic` | Capital comun |
|---|---|---|---|
| Niciuna | 2 | 2 | 148 |
| Dobânda | 10 | 10 | 148 |
| Datoria | 6 | 6 | 148 |
| Preferențialele | 9 | 8 | 366 |
| Interesele minoritare | 5 | 4 | 148 |
| Dobânda, preferențialele și interesele minoritare | 67 | 57 | 366 |
| Toate patru | 133 | 120 | 366 |

La 2019-12-31, pentru cele 318 companii care există și în universul actual, toate patru ar duce
`ebit_ev` de la 13 la 136 și `roic` de la 11 la 118.

Simularea numără inputuri. Nu verifică valorile, taxa folosită de `roic` sau celelalte praguri. Nici
cu toate patru, două treimi dintre companii nu ar avea cele două metrici. Ce rămâne ține mai ales de
datorie și nu a fost detaliat.

## Modelul 1.9.0 (2026-12-15)

Candidatul repară trei dintre cauzele de mai sus: dobânda, acțiunile preferențiale și interesele
minoritare. Datoria nu intră, pentru că ar schimba definiția. Formulele, ponderile și pragurile sunt
cele din 1.8.0. Amprenta manifestului este `d40c63fd…6d5d`, iar revizia de înghețare `model_1_9_0`.
Regulile au fost comise înainte de a calcula performanța pe 1.9.0.

### Cum au fost alese regulile

Pe companyfacts ale companiilor GENERAL din universul actual, cu perioade de la 2018-06:

| Verificare | Rezultat | Decizie |
|---|---|---|
| `InterestExpenseNonoperating` față de `InterestExpense`, aceeași perioadă în raportări diferite | 1.225 din 1.268 egale | intră |
| `InterestExpenseDebt` față de `InterestExpense` | diferă cu peste 50% la 8 din 40 de companii | nu intră |
| `InterestAndDebtExpense` față de `InterestExpense` | doar 5 companii le au pe ambele | nu intră |
| Zero acțiuni preferențiale, dar valoare raportată nenulă | 2 din 8.476 | regula „dovedit” |
| Capital părinte = capital total, dar minoritari raportați nenul | 0 din 277 | regula „dovedit” |
| Bilanțul se închide, dar minoritari raportați nenul | 0 din 194 | regula „dovedit” |
| Nicio valoare raportată vreodată, dar cu indicii contrare | 14 (preferențiale) și 6 (minoritari) | indiciile blochează „presupus” |

### Datele

- **Backup și migrare:** `local-backups/p4-v041-20261215/`, dump de 4,21 GB cu SHA-256 verificat pe
  gazdă; V041 este aplicată local.
- **Colecția SEC v5:** `0e1cb581-8190-4625-9f8b-1c0d40729ffd`, din aceleași pachete ca v4: 44.506
  raportări și 2.939.178 de fapte.
- **Antetele:** `5a58780f-9eb1-44d5-92cd-e78b16efa73e`, arhiva existentă reambalată
  (`local-backups/p4/profiles/repackage-v5-20261215.py`); raportările sunt identice.

### Acoperirea la 2019-12-31

| Companii GENERAL cu metrica în scor | 1.8.0 | 1.9.0 |
|---|---|---|
| `ebit_ev` | 0 | 62 |
| `roic` | 0 | 46 |
| `book_market` | 139 | 284 |
| Scoruri COMPLETE | 0 | 23 |

Nicio valoare pregătită în 1.8.0 nu se schimbă și niciuna nu dispare; 1.9.0 doar adaugă. Celelalte
patru metrici au aceeași acoperire.

## Evaluarea pilotului pe 1.9.0 (2026-12-15)

Aceeași partiție de dezvoltare (2017-01 – 2019-12), aceleași praguri și același validator ca la
[1.8.0](#evaluarea-pilotului-pe-partiția-de-dezvoltare-2026-12-15). Perioada 2020–2021 are scoruri și
randamente construite, dar performanța ei nu a fost evaluată. Cifrele complete sunt în
[pilot-evaluation-1.9.0-20261215.json](pilot-evaluation-1.9.0-20261215.json).

### Verificările

- **Scorurile:** 60 de luni, fără probleme. Față de 1.8.0, nicio valoare pregătită nu se schimbă și
  niciuna nu dispare, în nicio lună.
- **Panoul:** 29.933 de rânduri, cu 31 mai multe decât la 1.8.0 (22 în partiția de dezvoltare): titluri
  care au devenit eligibile. Nicio informație de după cutoff. Rândurile comune din partiția de
  dezvoltare au aceleași randamente.
- **Placebo:** IC −0,009 (t = −1,96), chiar sub pragul de 2.
- **IC-ul** recalculat separat de validator are aceeași valoare.

### Acoperirea pe cele 36 de luni

Numărul lunar de companii GENERAL cu metrica în scor, minim–maxim, din 406–421:

| Metrică | 1.8.0 | 1.9.0 |
|---|---|---|
| `ebit_ev` | 0–27 (peste zero în 6 luni) | 54–85 |
| `roic` | 0–22 (peste zero în 5 luni) | 43–75 |
| `book_market` | 122–143 | 272–290 |
| Scoruri COMPLETE | 0–12 (peste zero în 5 luni) | 19–39 |

### Rezultatul

**Nici 1.9.0 nu trece vreun prag de performanță.** Trece doar acoperirea membrilor.

| Verificare | Prag | 1.8.0 | 1.9.0 |
|---|---|---|---|
| IC de rang pe 6 luni | ≥ 0,02 | −0,017 | −0,024 |
| t al IC (HAC, 31 de luni) | ≥ 2 | −0,59 | −0,73 |
| t al diferenței Q1 − Q5, la 10 bps | ≥ 2 | −0,33 | −0,91 |
| Quintile în ordine descrescătoare | da | nu | nu |
| Top 20 față de ponderarea egală, la 10 bps | > 0 | −0,61% pe lună | −0,28% pe lună |
| Information ratio top 20 | > 0 | −1,20 | −0,55 |
| Câștig la 25 bps | > 0 | negativ | negativ |

**Între cele două modele nu se vede o diferență dovedită.** Pe aceleași titluri, IC-ul lunar al 1.9.0
minus cel al 1.8.0 este −0,007 pe 6 luni (t = −0,90) și +0,002 pe o lună (t = 0,41). Top 20 pierde mai
puțin, dar Q1 − Q5 este mai slab. Scorurile rămân apropiate: corelația medie a rangurilor este 0,90, iar
în medie 15 din 20 de titluri sunt comune în top 20.

### Descompunerea (exploratorie)

| Familie | IC 6 luni 1.8.0 | t | IC 6 luni 1.9.0 | t |
|---|---|---|---|---|
| Value (50%) | −0,072 | −2,68 | −0,079 | −3,17 |
| Quality (30%) | 0,025 | 0,84 | 0,026 | 0,88 |
| Momentum (20%) | 0,022 | 1,09 | 0,022 | 1,09 |

- **Reparația datelor nu schimbă semnul familiei Value.** Metricile care lipseau nu explică deci
  rezultatul slab, cel puțin la acoperirea atinsă acum.
- **Pe ani**, IC-ul pe 6 luni este 0,049 (2017), −0,099 (2018) și −0,021 (2019, 7 luni).
- **Scorurile COMPLETE** au IC 0,087 (t = 1,96), dar numai în 17 luni care au cel puțin 30 de
  asemenea titluri. Grupul este mic, lunile nu sunt consecutive și tăietura a fost văzută după rezultat.
  Nu este o dovadă că formula completă funcționează.

### Limite

- 94,3% dintre rânduri rămân PARTIAL. `ebit_ev` și `roic` există la cel mult o cincime din companii, în
  principal din cauza datoriei: la 2019-12, ea lipsește la 262 din cele 352 de companii fără `ebit_ev`,
  iar dobânda la 150. Formula completă rămâne deci netestată.
- Este a doua evaluare pe aceeași partiție. Fiecare variantă nouă încercată aici crește șansa unui
  rezultat bun din întâmplare, de aceea 2020–2021 rămâne închisă.
- Rămân valabile limitele evaluării 1.8.0: 36 de luni, fără bănci, stare `DIAGNOSTIC_ONLY`.

## Datoria raportată sub alte concepte (2026-12-15)

Analiză numai cu citire, făcută după evaluarea 1.9.0, fără niciun randament. Modelul nu a fost schimbat.
Scripturile sunt `debt_concepts.py`, `debt_rules.py` și `debt_rules_strict.py` din
`local-backups/p4/missing-components-20261215`.

Modelul folosește numai suma `DEBT_CURRENT + DEBT_NONCURRENT`, adică datoria pe termen lung
(`LongTermDebtCurrent` și `LongTermDebtNoncurrent`). Împrumuturile pe termen scurt nu intră. În producție,
158 din 412 companii GENERAL au ambele părți, 72 doar partea necurentă, 21 doar pe cea curentă și 161
niciuna. Dintre cele 161, 93 raportează `LongTermDebtAndCapitalLeaseObligations`, care include leasingul
financiar.

### Cât de corecte sunt alternativele

Pe perioadele de la 2018-06 în care aceeași companie raportează și alternativa, și conceptele actuale.
„Apropiat” înseamnă egal (toleranță 0,5%) sau o diferență de cel mult 1% din active.

| Alternativa | Companii | Perioade | Egal | Apropiat | Concluzie |
|---|---|---|---|---|---|
| Totalul `LongTermDebt`, când depășește partea necurentă | 186 | 2.655 | 87% | 96% | bună; păstrează definiția |
| Totalul `LongTermDebt`, când este egal cu partea necurentă | 90 | 449 | 83% | 86% | nu dovedește datorie curentă zero: contrazis în 80 de cazuri |
| Liniile cu leasing financiar, însumate | 47 | 283 | 71% | 85% | utilizabilă, dar schimbă definiția |
| Partea necurentă + `DebtCurrent` | 74 | 715 | 56% | 73% | slabă: include împrumuturi pe termen scurt |
| Scadențele pe 12 luni egale cu zero, ca dovadă de datorie curentă zero | – | 264 | 67% | – | slabă |

- **Leasingul este mic:** în linia necurentă comună are mediana de 1%, iar percentila 90 de 5% (108
  companii, 1.300 de perioade).
- **Scăderea leasingului nu ajută:** pe aceleași perioade, egalitatea scade de la 74% la 34%. Unele
  companii folosesc conceptul comun fără să includă leasingul.
- **Limita testului:** companiile care raportează ambele concepte pot diferi de cele care îl raportează
  doar pe cel alternativ.

### Acoperirea simulată

Companii cu toate inputurile SEC. Producția (412) este simulată cu regulile 1.9.0; pentru 2019-12 sunt
cele 318 companii existente și în universul actual. Ca mai sus, se numără inputuri, nu scoruri.

| Reguli, cumulate | `ebit_ev` producție | `roic` producție | `ebit_ev` 2019-12 | `roic` 2019-12 |
|---|---|---|---|---|
| 1.9.0 | 57 | 49 | 53 | 44 |
| + partea lipsă din totalul `LongTermDebt` | 65 | 57 | 58 | 45 |
| + liniile cu leasing financiar | 99 | 89 | 84 | 67 |
| + `LongTermDebt` singur și `DebtCurrent` | 122 | 110 | 107 | 91 |
| Plafon, cu datoria cunoscută la toate | 154 | 149 | 139 | 123 |

Nici cu datoria rezolvată complet, `ebit_ev` nu ar trece de 37% din companiile de producție. Restul se
pierde la celelalte componente.

### Recomandarea

Un eventual candidat ar lua primele două reguli: partea lipsă din totalul `LongTermDebt`, numai când
totalul depășește partea cunoscută, apoi liniile cu leasing financiar. A doua schimbă definiția în
„datorie pe termen lung, cu leasing financiar acolo unde compania le raportează împreună” și ar cere o
limitare afișată la scor. `DebtCurrent` și zerourile presupuse ar rămâne afară. Decizia este a
utilizatorului.

Separat: dintre cele 158 de companii de producție cu datoria completă, 49 au și împrumuturi pe termen scurt
pe care modelul nu le numără, iar la 18 acestea trec de 10% din datoria totală. Includerea lor este o
schimbare de formulă.

## Modelul 1.10.0 (2026-12-15)

Candidatul completează datoria pe termen lung cu regulile recomandate mai sus. Formulele, ponderile și
pragurile sunt cele din 1.9.0. Amprenta manifestului este `4fcdffa7…f450`, iar revizia de înghețare
`model_1_10_0`. **Performanța lui nu fusese calculată la acea dată.** Regulile au fost alese pe corectitudine și
acoperire, dar după ce rezultatul lui 1.9.0 pe partiția de dezvoltare era cunoscut.

### Regulile

Se aplică numai părții care nu are nicio valoare raportată la data activelor totale:
1. **Din total:** `LongTermDebt` minus partea raportată, numai când totalul este mai mare. Față de analiză,
   modelul cere în plus ca ambele valori să vină din aceeași raportare.
2. **Din linia cu leasing financiar**, cu `LIMITATION:DEBT_MAY_INCLUDE_FINANCE_LEASES` pe scor.

O verificare în plus (`debt_double_count.py`) a arătat că linia necurentă cu leasing este uneori întreaga
datorie: în 28 din 388 de perioade, la 3 companii. Adunată cu partea curentă, ar număra-o de două ori. De
aceea nu se folosește când este egală cu totalul `LongTermDebt` și există datorie curentă. Când compania
nu raportează totalul, cazul rămâne nedetectat.

### Datele

- **Backup și migrare:** `local-backups/p4-v042-20261215/`, dump de 4,37 GB cu SHA-256 verificat pe gazdă;
  V042 este aplicată local.
- **Colecția SEC v6:** `1a917f93-d6ee-4855-a6f0-5eb44ae185fc`, din aceleași pachete ca v5: 44.506 raportări
  și 3.007.693 de fapte.
- **Antetele:** `4420eb70-416d-4d0c-91e0-3d362a76fb90`, arhiva existentă reambalată; raportările sunt
  identice.

### Acoperirea la 2019-12-31

| Companii GENERAL (414 eligibile) | 1.9.0 | 1.10.0 |
|---|---|---|
| Datoria completă | 152 | 243 |
| `ebit_ev` | 62 | 97 |
| `roic` | 46 | 69 |
| Scoruri COMPLETE | 23 | 28 |

- Celelalte cinci metrici au aceeași acoperire. Nicio valoare pregătită în 1.9.0 nu se schimbă și niciuna
  nu dispare, iar profilurile în afară de GENERAL nu primesc valori noi.
- 125 de scoruri poartă limitarea pentru leasing. Din total vin 14 valori la data curentă.
- **Recalcularea separată** (`check_v110.py`), direct din companyfacts: toate cele 388 de valori completate,
  curente și din anul anterior, sunt egale. Datoria completată nu depășește datoriile totale (sau activele,
  când datoriile nu sunt raportate) la nicio companie.
- La data certificării era construită numai această lună. Toate cele 60 au fost verificate pe 2026-12-16,
  în [evaluarea pilotului](#evaluarea-pilotului-pe-1100-2026-12-16).

## Evaluarea pilotului pe 1.10.0 (2026-12-16)

Aceeași partiție de dezvoltare (2017-01 – 2019-12), aceleași praguri și același validator ca la
[1.9.0](#evaluarea-pilotului-pe-190-2026-12-15). **Este a treia evaluare pe aceiași ani**, aprobată de
utilizator pe 2026-12-15 și rulată o singură dată. Performanța modelelor pe 2020–2021 nu a fost evaluată.
Cifrele complete sunt în
[pilot-evaluation-1.10.0-20261216.json](pilot-evaluation-1.10.0-20261216.json).

### Verificările

- **Scorurile:** 60 de luni, fără probleme. Față de 1.9.0, nicio valoare pregătită nu se schimbă și
  niciuna nu dispare. Se adaugă numai părți de datorie, numai la profilul GENERAL, iar eligibilitatea
  este identică în toate lunile.
- **Panoul:** 29.933 de rânduri, câte are și 1.9.0. În partiția de dezvoltare, titlurile și randamentele
  sunt identice. Nicio informație de după cutoff.
- **Placebo:** IC −0,009 (t = −1,96), ca la 1.9.0, pentru că rândurile sunt aceleași.
- **IC-ul** recalculat separat de validator are aceeași valoare.

### Acoperirea pe cele 36 de luni

Numărul lunar de companii GENERAL, minim–maxim, din 406–421:

| | 1.9.0 | 1.10.0 |
|---|---|---|
| Datoria completă | 140–168 | 224–280 |
| `ebit_ev` | 54–85 | 87–141 |
| `roic` | 43–75 | 68–121 |
| `book_market` | 272–290 | 272–290 |
| Scoruri COMPLETE | 19–39 | 23–53 |
| Limitarea pentru leasing | 0 | 113–129 |

### Rezultatul

**Nici 1.10.0 nu trece vreun prag de performanță.** Trece doar acoperirea membrilor.

| Verificare | Prag | 1.9.0 | 1.10.0 |
|---|---|---|---|
| IC de rang pe 6 luni | ≥ 0,02 | −0,024 | −0,020 |
| t al IC (HAC, 31 de luni) | ≥ 2 | −0,73 | −0,58 |
| t al diferenței Q1 − Q5, la 10 bps | ≥ 2 | −0,91 | −0,88 |
| Quintile în ordine descrescătoare | da | nu | nu |
| Top 20 față de ponderarea egală, la 10 bps | > 0 | −0,28% pe lună | −0,25% pe lună |
| Information ratio top 20 | > 0 | −0,55 | −0,51 |
| Câștig la 25 bps | > 0 | negativ | negativ |

**Diferența dintre cele două modele nu este dovedită.** IC-ul lunar al 1.10.0 minus cel al 1.9.0 este
+0,004 pe 6 luni (t = 1,23) și +0,001 pe o lună (t = 0,66). Scorurile sunt aproape aceleași: 22,5% dintre
ele se schimbă, corelația medie a rangurilor este 0,98, iar în medie 19 din 20 de titluri sunt comune în
top 20.

### Descompunerea (exploratorie)

| Familie | IC 6 luni 1.9.0 | t | IC 6 luni 1.10.0 | t |
|---|---|---|---|---|
| Value (50%) | −0,079 | −3,17 | −0,077 | −3,05 |
| Quality (30%) | 0,026 | 0,88 | 0,029 | 0,97 |
| Momentum (20%) | 0,022 | 1,09 | 0,022 | 1,09 |

- **Value rămâne negativă** și după completarea datoriei. Completarea datelor făcută până acum nu a
  schimbat semnul ei.
- **Pe ani**, IC-ul pe 6 luni este 0,059 (2017), −0,099 (2018) și −0,021 (2019, 7 luni).
- **Scorurile COMPLETE** au IC 0,020 (t = 0,30), în 27 de luni cu cel puțin 30 de asemenea titluri. La
  1.9.0, grupul avea 0,087 (t = 1,96) în 17 luni. Indiciul de atunci nu s-a păstrat când grupul a crescut.

### Limite

- 92,4% dintre rânduri rămân PARTIAL, deci formula completă este în continuare netestată pe majoritatea
  companiilor.
- Regulile lui 1.10.0 au fost alese după ce rezultatul lui 1.9.0 era cunoscut, iar cele trei evaluări
  folosesc aceiași ani. Un rezultat pozitiv ar fi avut deci valoare redusă.
- Rămân valabile limitele evaluării 1.8.0: 36 de luni, fără bănci, stare `DIAGNOSTIC_ONLY`. Perioada este
  prea scurtă și ca să arate că modelul nu funcționează pe termen lung.

### Recomandarea

Nicio altă variantă de model nu ar trebui evaluată pe 2017–2019: fiecare încercare în plus crește șansa
unui rezultat bun din întâmplare. Următorul pas util este istoricul mai lung, inclusiv FR Y-9C pentru
bănci. Decizia este a utilizatorului.

## Protocolul evaluării pe 2017-2022 (2026-12-16)

Scris și pus în Git înainte ca performanța vreunui model pe 2020–2022 să fie calculată. Utilizatorul a
aprobat partițiile, candidatul și excluderea băncilor pe 2026-12-16.

### Ce se evaluează

- **Modelul:** 1.10.0, neschimbat. Un singur candidat, o singură rulare.
- **Datele:** aceleași colecții ca în pilot; 2022 se adaugă la cele 60 de luni deja construite.
- **Universul:** S&P 500 și Nasdaq-100 la fiecare dată, fără profilul BANK (lipsește FR Y-9C istoric).

### Partițiile

Politica `P4_CALENDAR_V1` din `quant_research.validation` le fixează după data scorului. Împărțirea veche,
60/20/20 din lunile existente în panou, s-ar fi mutat la fiecare extindere.

| Partiție | Data scorului | Luni | Starea |
|---|---|---|---|
| Dezvoltare | 2017–2022 | 72 | se evaluează acum |
| Validare | 2023–2024 | 24 | închisă |
| Test final | 2025–2026 | 24 | închis |

Randamentele care trec de sfârșitul partiției se elimină din IC-ul pe 6 luni, ca în pilot. Rămân deci 67 de
luni, ultima fiind 2022-07.

### Cum se citește rezultatul

1. **Rezultatul principal:** pragurile existente ale validatorului, pe toate cele 72 de luni.
2. **Dovada nouă:** aceleași cifre separat pe 2020–2022, ani în care nu a fost evaluat niciun model. Anii
   2017–2019 au fost deja evaluați de trei ori și se raportează separat.
3. **Dacă trece:** 1.10.0 merge la validarea pe 2023–2024 numai dacă IC-ul pe 2020–2022 este și el
   pozitiv. Altfel rezultatul vine din anii deja văzuți și nu este confirmat.
4. **Dacă nu trece:** 1.10.0 nu merge la validare, iar 2023–2026 rămân închiși. O schimbare de model cere o
   ipoteză scrisă și o versiune nouă, nu ajustarea ponderilor după aceste cifre.
5. **Descompunerea** pe familii și pe ani este exploratorie: explică, nu decide.

### Ieșirile noi din tranzacționare

Regula nouă `FAILURE`: o companie închisă de autorități se evaluează la zero, nu la ultima închidere de la
bursă, care este dinaintea falimentului. Se aplică la Signature (SBNY) și First Republic (FRC). Ele au profil
necunoscut, pentru că nu raportează la SEC, și sunt în panou cu scor numai din Momentum. SVB are profilul BANK
și este exclusă. Falimentele intră doar în randamentele pe 6 luni ale scorurilor din 2022-09 – 2022-12, care
nu se folosesc în IC-ul pe dezvoltare. Vor conta la validare.

Abiomed (ABMD) este singura fuziune nouă fără acțiune la Alpaca. Termenii ei și datele despre First Republic au
fost citite în rezultatele unei căutări web, fără descărcarea documentelor. Revizuirile o spun explicit.

## Evaluarea pe 2017-2022 cu 1.10.0 (2026-12-16)

Rulată o singură dată, după [protocolul](#protocolul-evaluării-pe-2017-2022-2026-12-16) din commitul
`0e31e7a`. Anii 2023–2026 rămân închiși. Cifrele complete sunt în
[development-evaluation-1.10.0-20261216.json](development-evaluation-1.10.0-20261216.json).

### Verificările

- **Scorurile:** 72 de luni, fără probleme, din aceleași colecții și același cod ca în pilot.
- **Panoul:** 35.980 de rânduri; cele 29.933 ale lunilor din pilot sunt identice. Acoperirea lunară este de cel
  puțin 98,8% din membrii care nu sunt bănci. Nicio informație de după cutoff.
- **Ieșirile:** 62, toate dovedite. Șapte sunt noi: CTXS, DRE, NLSN și TWTR cu acțiune Alpaca, ABMD, SBNY și
  FRC cu revizuire.
- **Placebo:** IC −0,001 (t = −0,32).
- **IC-ul** recalculat separat de validator are aceleași valori, și pe total, și pe subperioade.

### Rezultatul

**1.10.0 nu trece.** Din 8 verificări, 5 pică, inclusiv toate cele care măsoară clasamentul.

| Verificare | Prag | 2017–2022 | 2017–2019 (văzut) | 2020–2022 (nou) |
|---|---|---|---|---|
| IC de rang pe 6 luni | ≥ 0,02 | −0,031 | −0,020 | −0,042 |
| t al IC | ≥ 2 | −1,62 | −0,58 | −2,03 |
| t al diferenței Q1 − Q5, la 10 bps | ≥ 2 | −1,69 | −0,88 | −1,55 |
| Quintile în ordine descrescătoare | da | nu | nu | nu |
| Top 20 față de ponderarea egală, la 10 bps | > 0 | +0,02% pe lună | −0,25% | +0,29% |
| Information ratio top 20 | > 0 | 0,03 | −0,51 | 0,37 |
| Câștig la 25 bps (top 20 și Q1 − Q5) | > 0 | nu | nu | nu |
| Acoperirea membrilor | ≥ 90% | da | da | da |

- **Anii noi nu confirmă modelul.** Pe 2020–2022, IC-ul este negativ, cu t = −2,03: scorurile mari au avut în
  medie randamente ceva mai slabe. Corelația este însă mică.
- **Avantajul din top 20 nu este o dovadă.** Pe toată perioada este practic zero și dispare la 25 bps. Pe
  2020–2022, excesul brut are t = 1,02 și vine din trei luni (scorurile din 2020-02, 2020-07 și 2022-02);
  fără ele este −0,04% pe lună.
- **Conform protocolului**, 1.10.0 nu merge la validare.

### Descompunerea (exploratorie)

IC pe 6 luni, cu t în paranteză:

| Familie | 2017–2019 | 2020–2022 | 2017–2022 |
|---|---|---|---|
| Value (50%) | −0,077 (−3,05) | +0,042 (0,85) | −0,033 (−0,90) |
| Quality (30%) | +0,029 (0,97) | −0,004 (−0,13) | +0,017 (0,85) |
| Momentum (20%) | +0,022 (1,09) | −0,080 (−1,30) | −0,017 (−0,44) |

- **Semnele se inversează între perioade.** Value, cea mai slabă familie în 2017–2019, este cea mai bună în
  2020–2022. Reducerea ponderii ei după pilot ar fi fost o greșeală. Nicio familie nu are un efect
  dovedit pe toți cei șase ani.
- **Scorurile numai din Momentum** (REIT, asigurători, profil necunoscut) sunt 18% din total, dar 28% din cea mai
  bună cincime și 31% din cea mai slabă: un singur indicator dă scoruri mai extreme decât o medie de trei.
  Fără ele, IC-ul rămâne negativ (−0,030), deci nu explică singure rezultatul.
- **Scorurile COMPLETE** au IC +0,065 (t = 1,46), în 56 de luni cu cel puțin 30 de asemenea titluri. Este o
  ipoteză, nu un rezultat: grupul este mic, iar tăietura a fost văzută în pilot.

[development_breakdown.py](development_breakdown.py) produce descompunerea.

### Limite

- 92,8% dintre scoruri sunt PARTIAL, deci evaluarea măsoară modelul așa cum poate fi calculat, nu formula
  completă.
- Șase ani, fără bănci, cu o criză (2020) și o schimbare bruscă a dobânzilor (2022). Stare `DIAGNOSTIC_ONLY`.
- Producția publică 1.7.0, cu aceleași formule și ponderi, dar cu mai puține date. Versiunea ei nu a fost
  evaluată separat, însă nu există motiv să fie considerată mai bună.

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
  licențiat; termenii Alpaca pentru această utilizare rămân de verificat.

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

Rămâne de verificat: termenii Alpaca pentru folosirea datelor în cercetarea istorică.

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
`6cd1cd75…990d`.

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
| Intervale de membru (din 2016-01-01) | 780 (770 de simboluri) | 215 (204 simboluri) |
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
- **Urmează legarea foștilor membri de CIK/CUSIP.** 266 de intervale S&P și 108 Nasdaq-100 au
  numai articolul Wikipedia sau tickerul. Tickerele cu mai multe companii (CZR, DOW, Q, SNDK) cer
  identitatea pe interval, nu pe simbol. Un model numai cu tickere nu poate ține doi membri cu
  același simbol în aceeași zi, ca CB în ianuarie 2016.
- **Importul în baza de date cere o migrare nouă.** `import_mode` permite azi numai
  `CURRENT_SNAPSHOT_FORWARD`, `CURRENT_CONSTITUENTS_BACKTEST` și `ETF_HOLDINGS_PROXY`. Datele
  derivate din Wikipedia păstrează atribuirea și licența CC BY-SA 4.0.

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
completare). Raportul `bars-check.json` are `8fd3cd97…344d`.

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
| Intervale verificate | 995 |
| Fără semnalări | 992 |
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
21st Century Fox la Fox Corporation, fără un rând în tabel. Asta rămâne pentru legarea intervalelor
de CIK/CUSIP.

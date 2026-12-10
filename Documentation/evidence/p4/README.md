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

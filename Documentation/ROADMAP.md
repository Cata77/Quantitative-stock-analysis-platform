# Plan de îmbunătățire a platformei

Actualizat: 2026-12-17. Document de lucru, reordonat pe măsură ce discutăm cerințele.
Taskurile deschise sunt planificate; documentul nu reprezintă implementarea lor. Detaliile
etapelor încheiate sunt în rapoartele și dovezile legate din fiecare secțiune.

## Obiective

- Afișarea întregului univers, cu scoruri și motive explicite pentru lipsa lor.
- Creșterea acoperirii prin îmbunătățirea datelor și a profilurilor suportate.
- Expunerea datelor financiare și a indicatorilor care explică scorurile.
- Interfață web pentru explorarea universului, explicarea scorurilor și dețineri.
- Evaluarea unei formule mai flexibile pe dovezi reproductibile.
- Extinderea în Europa după validarea colectării și calculului actual.

## Situația verificată

Ultima publicație verificată, din 2026-12-09: run `c8a1f026-5dd1-40ec-b060-76ea434ef115`,
model 1.7.0, pregătire `canonical-preparation-v6`, data economică 2026-12-08, cutoff
`2026-12-09T10:48:00Z` ([dovezi](evidence/p3/README.md)). Valorile descriu această publicație,
nu o verificare live ulterioară.

- Univers: reuniunea S&P 500 și Nasdaq-100, 518 instrumente unice.
- Rezultate: 511 scoruri complete sau parțiale și 7 excluderi: WBD (delistat), HONA, SPCX și
  FDXF (fără metrici normalizate valide), AES, KVUE și TECH (lipsesc prețurile sesiunii). Cauza
  a fost găsită în P4 (2026-12-09): toate trei au ieșit din S&P 500 și nu se mai tranzacționează
  (KVUE după 30.10, AES după 01.12, TECH după 02.12), iar universul este instantaneul din 26.09
  ([dovezi](evidence/p4/README.md#legătura-cu-datele-noastre)).
- Profiluri scorate cu Value/Quality: GENERAL și BANK (19 bănci, FR Y-9C). Asigurătorii și
  REIT-urile sunt scorate numai pe momentum.
- Modelul are statut de cercetare (`FROZEN_RESEARCH_HYPOTHESIS`); validarea predictivă rămâne în P5.
- Arhitectura după P2s: PostgreSQL/Timescale, migrări, colector Java, backend web Java și UI;
  modelul și publicarea există numai în Python.

Punctul de plecare a fost publicația din 2026-10-01 (model 1.2.0): 49 eligibile și 469 excluse
([raportul P0](P0-EXCLUSION-AUDIT.md)).

## Ordinea de lucru

### Etape încheiate

| Etapă | Încheiată | Rezultat | Dovezi |
|---|---|---|---|
| P0 — Diagnostic reproductibil al excluderilor | 2026-10-22 | 518 instrumente reconciliate, 469 de excluderi explicate, intervențiile cu impact maxim identificate | [P0-EXCLUSION-AUDIT](P0-EXCLUSION-AUDIT.md) |
| P1 — Universul complet în listă și export | 2026-10-22 | listă HTML și CSV cu toate instrumentele, rang sau motiv explicit, pe același `runId` | [UNIVERSE-EXPORT](UNIVERSE-EXPORT.md) |
| P2 — Colectarea și pregătirea datelor, model flexibil | 2026-11-02 | pregătirea v3–v4, modelele 1.3–1.5; publicația `bead056b`: 515 scoruri + 3 excluderi documentate | [publicația de închidere](evidence/p2/closeout-final/publication-20261102/README.md) |
| P2b — Endpoint financiar și explicarea scorului | 2026-11-05 | `GET /screener/instruments/{id}/financials?runId=`, cu proveniență, RSI și EBITDA informative | [P2b](evidence/p2b/README.md), [ENDPOINTS](ENDPOINTS.md) |
| P2b.1 — Comparații pe sector | 2026-11-24 | audit, comparația în sector în API și UI, rang și percentilă în sector | [P2b.1](evidence/p2b1/README.md) |
| P2s — Simplificarea arhitecturii | 2026-11-06 | 4 containere în loc de 17; fără Kafka/Elasticsearch; modelul numai în Python | [P2s](evidence/p2s/README.md) |
| P2c — Interfață web, prima versiune | 2026-11-24 | React/Vite pe aceeași origine: clasament, companie, sectoare, portofoliu, export CSV | [WEB-UI](WEB-UI.md) |

Decizii ale utilizatorului care rămân valabile:

- Instrumentele dispărute de la tranzacționare pot avea excluderi economice documentate (WBD).
  Instrumentele active cu probleme de colectare, mapare, identitate sau suport rămân de remediat.
- Clasele secundare (GOOG, FOX, NWS) primesc scor din raportările emitentului, cu prețul și
  lichiditatea proprii; certificatele de depozit cer suport versionat (raport ADR/acțiune, monedă).
- Listările recente fără 10-K (HONA, SPCX) sunt excluse și se reevaluează la primul raport anual.
- Python calculează și publică modelul; Java păstrează colectarea și backend-ul web. Publicațiile
  existente rămân reproductibile din arhivele lor (`research-engine/fixtures/*-archive`).
- Lipsurile reale la sursă rămân documentate, nu se înlocuiesc cu zero (de exemplu `InterestExpense`
  la AAPL după 2023). O mapare nouă schimbă inputurile modelului și cere versionare.

Limite cunoscute ale etapelor încheiate:

- Începutul perioadei TTM nu se păstrează separat în lineage (TTM = 12 luni încheiate la `periodEnd`).
- EBITDA lipsește la ~100 de instrumente fără un concept standard acceptat pe aceleași perioade;
  sumele de componente cer o regulă nouă, versionată.
- Layoutul UI pe mobil nu a fost verificat într-un browser real.
- Extensii de discutat: istoricul paginat al raportărilor, date recente independente de run, seria
  istorică RSI, grafice de istoric și pagina de backtesting (după P4/P5), filtre europene (cu P6).

### M — Publicarea lunară (prioritate 1)

Scopul principal al aplicației este un rezultat nou pentru fiecare lună (decizia utilizatorului,
2026-12-09). Publicarea lunară automată a fost scoasă în P2s (2026-11-05) și amânată în P7, iar
nimic nu a ținut loc de pas manual: **luna noiembrie 2026 nu a fost publicată**. Golul este
permanent, pentru că datele de după 30.11 au fost colectate după termen, iar `available_at` nu se
antedatează. Publicațiile vecine sunt `bead056b` (30.10) și `950bea6b` (04.12).

Politica lunară: un instantaneu curent (`CURRENT_SNAPSHOT_V1`) pe ultima sesiune XNYS a lunii, ca
publicația din octombrie. Cutoff-ul este după colectare și înaintea închiderii sesiunii următoare;
istoricul ajustat se colectează în aceeași zi (ora New York) cu publicarea. Politica strictă
`NEXT_OPEN_MINUS_30M_V1` cere acoperire zilnică completă și ar fi blocată de lipsurile confirmate
ale furnizorului (AES, KVUE, TECH, WBD).

- [x] O singură comandă pentru publicarea lunii (implementată 2026-12-09,
  [utilizare](SCORE-PUBLICATION.md#publicarea-lunară)): `plan` (data lunii, termen, starea datelor),
  colectarea SEC, prețurile brute ale ultimelor sesiuni, istoricul ajustat cu vintage-ul zilei,
  publicarea cu modelul curent, reproducerea și compararea, cu starea păstrată local. Pașii sunt
  reluabili, iar lipsurile diferite de `MISSING_SESSION` opresc publicarea. Verificat: `plan` și
  `--dry-run` pe date reale, regulile de rezultat pe rulările din 09.12 și testele unitare; rularea
  completă se validează la prima utilizare.
- [ ] Prima utilizare: decembrie 2026. Fereastra este 31.12 21:16 UTC – 04.01.2027 21:00 UTC;
  recomandat 01–03.01 (fără sesiuni).
- [ ] Imediat după publicația din decembrie, și apoi în fiecare lună: salvarea clasamentului formulei de numerar, cu o
  comandă separată care nu atinge publicația ([reguli și comenzi](evidence/p5/cash-tracking.md)). Termenul este același cu
  al publicației, 04.01.2027 21:00 UTC; după el, luna nu se mai urmărește.
- [x] Memento până există un server: decizia utilizatorului (2026-12-09) este numai avertizarea
  agentului la începutul sesiunilor de lucru, fără sarcină programată. Rularea rămâne pornită
  manual de utilizator.
- [ ] Un termen ratat se documentează imediat în ROADMAP, cu motivul.
- [ ] **Componența indicilor actualizată înaintea fiecărei publicații lunare.** Implementat
  2026-12-09: pasul `universe` al comenzii lunare descarcă componența în fereastră, oprește la
  membrii doar din Nasdaq-100 fără sector revizuit și importă instantaneele datate la sfârșitul lunii
  ([utilizare](SCORE-PUBLICATION.md#publicarea-lunară)). Testat: logica de sectoare și diferențe,
  comanda de import (reimportul identic al instantaneului din 26.09 este recunoscut, fără scrieri) și
  o descărcare de probă la 09.12 (503 / 101 membri; față de 26.09 au intrat OKTA, RKT, SN, TWLO, SKYD,
  VYLR în S&P 500 și MRNA în Nasdaq-100, au ieșit AES, CTVA, KVUE, PSKY, TECH, WBD; SKYD este PSKY
  redenumit). Pasul `raw` colectează acum cu componența de la sfârșitul lunii, ca istoricul ajustat
  (altfel membrii noi nu aveau fereastra de lichiditate). Rămâne prima rulare reală, cu publicația
  din decembrie (02–04.01.2027), după reconstituirea anuală Nasdaq-100 din decembrie.
- [x] **Continuitatea identității membrilor noi** (implementat 2026-12-10,
  [utilizare](SCORE-PUBLICATION.md#publicarea-lunară)). Un instrument nou primea la import
  `valid_from` = sfârșitul lunii. Din acest motiv, sesiunile anterioare nu aveau simbol efectiv
  (colectorul le respingea barele), acțiunile din raportările SEC nu se legau de instrument, iar
  membrii noi ar fi fost excluși pe motiv de istoric insuficient. Politica aprobată de utilizator
  (2026-12-10): `validFrom = max(2025-08-01, sesiunea de listare)`, câte o revizuire cu dovezi pentru
  fiecare instrument, în [`local-identity-reviews.json`](../infrastructure/reference-data/local-identity-reviews.json).
  Pasul nou `identity`, între `universe` și `sec`, se oprește cu propuneri dacă lipsește o revizuire,
  iar `sec`, `raw` și `adjusted` refuză să ruleze înainte de aplicare. Testat: regula de propunere,
  acceptarea, aplicarea pe o bază de test (o singură tranzacție, reluare fără efecte duble, refuzul
  suprapunerilor) și o probă pe date reale la 2026-12-10. Proba a găsit 7 membri noi față de
  instantaneul din 26.09; toți au revizuiri acceptate:
  - BE, OKTA, RKT, TWLO: valide de la 2025-08-01;
  - VYLR: spin-off Corteva, valid de la 2026-10-01;
  - P: Pure Storage, cu simbolul PSTG până la 17.04.2026;
  - SN: SharkNinja, listat la 2023-07-31, deși Alpaca îi atribuie și istoricul Sanchez Energy.

  Membrii intrați până la 31.12 primesc propuneri la rularea din ianuarie sau la o probă după
  21.12, data reconstituirii Nasdaq-100.
- [x] Raport lunar de randament al publicațiilor (implementat 2026-12-09,
  [utilizare](SCORE-PUBLICATION.md#randamentul-publicațiilor-lunare)): pentru fiecare publicație de
  sfârșit de lună, randamentul primelor și ultimelor 20% din clasament și al tuturor acțiunilor
  clasate în luna următoare, plus IC-ul de rang și totalul cumulat. Este o observație a
  clasamentelor publicate, nu o validare: concluziile cer ani de luni (vezi P4/P5). Prima rulare:
  două luni complete (30.09 pe modelul 1.2.0 cu 49 de acțiuni, 30.10 pe 1.5.0); se rulează după
  fiecare publicație lunară. Calculul este funcția SQL `research.monthly_performance()` (V034), comună
  raportului Python, endpointului `GET /screener/performance/monthly` și paginii **Randament** din UI.

Schimbările de model (P3 rămas, P5) continuă până la încheierea celor planificate; abia apoi se
îngheață o versiune finală și începe monitorizarea ei constantă (decizia utilizatorului,
2026-12-09). Publicațiile lunare continuă și în acest timp, cu modelul curent. Pagina Randament
arată modelul fiecărei luni; lunile pe versiuni diferite nu formează un istoric comparabil.

Criteriu de finalizare: trei luni consecutive publicate cu comanda, fiecare reprodusă identic.

### P4 — Istoric și infrastructură pentru backtesting

Constatare: auditul publicației verifică o fereastră de 253 observații ajustate pentru Momentum și
20 de sesiuni pentru lichiditate; nu este un inventar al întregii baze. Configurarea colectorilor
nu dovedește că istoricul a fost descărcat. Validatorul cere cel puțin 120 de luni complete (decizia
din 2026-12-10, înainte 180) și rămâne `DIAGNOSTIC_ONLY`.

Se face înaintea restului din P3 (decizia utilizatorului, 2026-12-09): istoricul este singura cale
de a evalua modelul fără a aștepta ani de publicații lunare.

- [x] **Punct de decizie la început:** se pot obține, la un cost acceptabil, componența istorică a
  S&P 500 și Nasdaq-100 (cu datele intrărilor și ieșirilor) și prețurile ajustate ale companiilor
  delistate? Răspuns (2026-12-10, [dovezi](evidence/p4/README.md#decizii-2026-12-10)): da, fără
  costuri de date. Raportările vin de la SEC, cu data publicării. Prețurile și acțiunile corporative,
  inclusiv pentru delistate, vin de la Alpaca, din ianuarie 2016. Componența vine din Wikipedia, cu
  validare cantitativă (decizia utilizatorului; Norgate nu se cumpără). Pragul proiectului devine
  aproximativ 10 ani (120 de luni), iar validatorul acceptă componența reconstituită numai cu raportul
  de validare.
- [x] Inventar real al datelor (2026-12-09, [dovezi](evidence/p4/README.md)): prețuri din
  2025-08 (ajustate ~260 de sesiuni pe vintage), raportări SEC depuse din 2022 (setare locală;
  implicit 2010), FR Y-9C pe 5 trimestre, acțiuni corporative din 2025-06, componența indicilor
  numai curentă, calendar din 2025-08. Lipsuri curente: 6 instrumente cu sesiuni lipsă, 10 fără
  raportări SEC v3 (7 emitenți străini; BLDR, TAP și TTD au ieșit din S&P 500 în septembrie).
- [x] Evaluare a surselor istorice, licențelor și costurilor pentru prețuri, raportări
  originale/revizuite, componențe datate, delistări și acțiuni corporative
  ([dovezi](evidence/p4/README.md#sursele-pentru-componența-istorică-2026-12-09)). Sursele alese
  sunt cele de mai sus.
- [x] Verificarea termenilor Alpaca pentru folosirea datelor în cercetarea istorică (2026-12-10,
  [dovezi](evidence/p4/README.md#termenii-alpaca-pentru-cercetarea-istorică-2026-12-10)).
  Cercetarea locală este permisă ca uz personal, necomercial, cu datele stocate local, iar
  rezultatele agregate (Customer Output) se pot păstra și folosi. Sunt interzise:
  - redistribuirea, inclusiv afișarea către alte persoane și valorile din care se poate recalcula
    prețul;
  - punerea datelor la dispoziția instrumentelor AI care le pot păstra sau folosi;
  - indicii și benchmarkurile.

  La încetarea accesului, datele de piață stocate se șterg. Depozitul public conținea prețuri și
  valori derivate din capitalizare, în 13 fișiere de dovezi și date de referință. La 2026-12-10
  au fost scoase din tot istoricul publicat
  ([curățarea](evidence/p4/README.md#curățarea-depozitului-public-2026-12-10)): istoric rescris de la
  `8112502`, cu [harta commiturilor](evidence/p4/commit-map-20261210.tsv), iar un test blochează
  prețurile noi.
  - [x] Ultima excepție, fixture-ul `preparation-v4/canonical.json` (6 valori), a ieșit din depozit și
    din înghețare odată cu modelul 1.8.0 (2026-12-15). Rămâne în istoricul Git deja publicat.
- [ ] **Componența istorică din Wikipedia**, cu proveniență (revizia paginii, SHA-256) și raport de
  validare. Raportul compară numărul de membri la fiecare dată, potrivirea cu instantaneele
  0827/0926 și cu cele lunare, delistările observate la Alpaca și rândurile ambigue (un singur
  simbol, simboluri refolosite). Identitatea se leagă de CIK/CUSIP, nu numai de simbol: Alpaca
  lipește istoricul tickerelor refolosite (SN = Sanchez Energy + SharkNinja,
  [dovezi](evidence/p4/README.md#simboluri-refolosite-în-istoricul-alpaca-2026-12-10)).
  Progres (2026-12-10, [dovezi](evidence/p4/README.md#componența-istorică-din-wikipedia--prima-reconstituire-2026-12-10)):
  `quant_research.membership_history` reconstituie ambii indici din 2016 din revizii fixate.
  Rezultatul nu are anomalii și coincide exact cu instantaneele 0827/0926. Are 500 de companii
  (S&P 500) și 100 (Nasdaq-100) în afara ferestrelor explicate automat (spin-off, înlocuire
  întârziată) sau revizuite. Corecturile revizuite stau în
  `infrastructure/reference-data/membership-history-reviews.json`.
  Verificarea cu barele Alpaca (2026-12-10, `quant_research.membership_bars`,
  [dovezi](evidence/p4/README.md#verificarea-intervalelor-cu-barele-alpaca-2026-12-10)) a fost făcută
  pe toate cele 995 de intervale (998 după împărțirile de mai jos). Fiecare are tranzacții sub tickerul zilei de la început până la
  sfârșit, după 22 de schimbări de simbol revizuite (lipsă la Alpaca înainte de 2019-10) și 3
  corecturi de rând. Au rămas 3 salturi de preț, toate revizuite. Constatări pentru prețurile
  istorice:
  - barele de după delistare au volum 0;
  - unele spin-off-uri sunt înregistrate ca reverse split, deci ajustarea furnizorului trebuie
    verificată.

  Legarea de emitenți (2026-12-10, `quant_research.membership_identity`,
  [dovezi](evidence/p4/README.md#legarea-intervalelor-de-emitenți-cik-și-cusip-2026-12-10)) dă
  fiecărui interval CIK-ul emitentului, din lista S&P, harta SEC, Wikidata, lanțurile de schimbări
  de simbol și 85 de revizuiri. Toate cele 998 de intervale au CIK. 15 intervale sunt împărțite unde
  tickerul a trecut la alt emitent: reorganizări de holding (CI, DIS, XRX, APA, BG, BLK, XOM, MRVL,
  WRK, AVGO), fuziuni (FTI, JCI) și FOXA/FOX pe Nasdaq. Nu rămân semnalări neexplicate. Numărul de
  companii pe CIK e explicat peste tot. CUSIP-ul vine de pe coperta rapoartelor Schedule 13G/13D
  (un singur CUSIP pentru 728 din 794 de perioade S&P și 191 din 220 Nasdaq; restul păstrează
  linia de timp observată: CUSIP schimbat, mai multe clase, fără coperte).

  Importul (2026-12-10, `quant_research.membership_import`, migrarea V035,
  [dovezi](evidence/p4/README.md#importul-în-baza-de-date-v035-2026-12-10)) scrie perioadele în
  tabele separate de cercetare (`research.membership_reconstructions`, `research.membership_periods`),
  numai după ce trec rapoartele de validare. Reconstituirile sunt imuabile și păstrează SHA-256 al
  fiecărui fișier de dovezi. `reference.universe_snapshots` și `import_mode` rămân neschimbate:
  colectorul ar începe altfel colectarea din 2016, iar foștii membri nu au încă instrumente.
  Aplicat pe baza locală la 2026-12-10, după backup verificat: reconstituirile `0cf7c383` (S&P 500)
  și `f83c0925` (Nasdaq-100). Datele scrise reproduc numărul de titluri și de companii la fiecare
  sfârșit de lună și instantaneele 0827/0926.

  Rămâne comparația cu instantaneele lunare: primul vine din publicarea din decembrie
  (2027-01-02/03). Schimbările de după ancoră (2026-12-07 pentru S&P 500, 2026-10-24 pentru
  Nasdaq-100) intră cu o reconstituire nouă.
- [ ] **Pilot de 3–5 ani** pentru verificarea fluxului, apoi istoricul disponibil din 2016
  (aproximativ 10 ani) pentru evaluare, condiționat de date verificabile. Pilotul nu aprobă modelul.
  Deciziile utilizatorului (2026-12-11):
  - **Arhitectura:** un pipeline Python de cercetare, separat de producție. Datele se descarcă
    local, cu SHA-256, și se importă în tabele `research.*`. Colectorul Java, instrumentele din
    `reference.*` și tabelele `fundamentals.*` rămân neschimbate.
  - **Disponibilitatea istorică:** vezi punctul despre politica de disponibilitate de mai jos.
  - **Sectoarele:** coloana GICS din reviziile Wikipedia ale listelor S&P 500 și Nasdaq-100,
    valabile la fiecare sfârșit de lună. Golurile se completează prin revizuiri locale.
  - **Perioada pilotului:** 2017-01 – 2021-12 (60 de luni). Este în întregime în partiția de
    dezvoltare. Testul final, ultimele ~24 de luni ale istoricului, rămâne închis.

  Pașii pilotului:
  1. [x] Istoricul SEC al tuturor CIK-urilor din componența reconstituită (773), din 2010: un port
     Python al regulilor colectorului (`quant_research.sec_canonical`), verificat la paritate cu
     faptele Java, plus descărcarea și importul în V036 (`quant_research.sec_history`).
     Gata pe 2026-12-11, colecția `28244023…`:
     - **Volum:** 44.506 raportări și 2,5 milioane de fapte.
     - **Excluderi:** 44 de raportări inconsistente din 2010–2021, la 38 de CIK-uri, sunt excluse
       individual.
     - **Comparația cu producția:** fereastra ei se regăsește integral; 50 de raportări diferă
       doar prin marcajul SEC `frame`.

     Detalii în [dovezi](evidence/p4/README.md#istoricul-sec-al-membrilor-2026-12-11).
  2. [x] Prețurile brute și acțiunile corporative Alpaca pentru fiecare interval (din 2016), cu
     ajustarea calculată la fiecare dată (`quant_research.price_history`, V037). Gata pe
     2026-12-11, colecția `e3a8f3fd…`:
     - **Volum:** 779 de linii de preț pentru cele 1.014 perioade, 1,5 milioane de bare zilnice
       SIP și 19.000 de acțiuni corporative.
     - **Verificarea:** factorii se calculează local. Fiecare pas se compară cu ajustarea Alpaca,
       iar salturile de peste 1,5× ale închiderii ajustate devin semnalări.
     - **Revizii:** 97, toate cu dovadă:
       - spin-off-urile înregistrate ca reverse split;
       - dividendele listate de două ori;
       - distribuirile lipsă (Under Armour, Liberty Media, nVent);
       - schimbările de simbol dinainte de 2020;
       - reorganizările în holding;
       - 47 de salturi reale de piață.
     - **Rămas pentru pasul 6:** 67 de ieșiri fără acțiune terminală la Alpaca, mai ales fuziuni
       dinainte de 2020.

     Detalii în [dovezi](evidence/p4/README.md#prețurile-istorice-ale-membrilor-2026-12-11).
  3. [x] Sectoarele la fiecare sfârșit de lună, din reviziile Wikipedia. Gata pe 2026-12-14
     (`quant_research.sector_history`, V039), colecția `7a2163fb…`:
     - **Acoperirea:** 67.831 de luni-membru (2016-01 – 2026-11), toate cu sector. 98,4% vin din
       revizia listei S&P sau a articolului Nasdaq-100 valabilă în acea lună.
     - **Revizuiri:** 69 de revizuiri locale cu dovadă, acceptate de utilizator, acoperă restul:
       membri doar din Nasdaq-100 înainte de 2020-12 sau din perioada ICB (din 2025-10) și membri
       S&P adăugați chiar la sfârșit de lună. 5 dintre ele corectează erori de editare din lista
       S&P (2018-05, 2019-03). SBA rămâne fără sector în 2016-01 – 2016-08.
     - **Comparația cu producția:** coincide cu instantaneele din 2026-08 și 2026-09 la toate cele
       503 companii.

     Detalii în [dovezi](evidence/p4/README.md#sectoarele-istorice-ale-membrilor-2026-12-14).
  4. [x] Profilurile: SIC SEC și `sec-sic-profiles-v2`. Pentru bănci, FR Y-9C istoric (FFIEC) sau
     o excludere explicită în pilot. Gata pe 2026-12-14 (`quant_research.sec_profiles`, V038),
     colecția `e3a5a8d7…`:
     - **Sursa:** antetul EDGAR al fiecăreia dintre cele 44.506 raportări dă SIC-ul din ziua
       acceptării. SIC-ul de azi ar fi informație din viitor: 1.334 de raportări au alt SIC.
     - **Schimbări:** 58 de schimbări de SIC la 54 de CIK-uri, dintre care 13 schimbă profilul
       (Weyerhaeuser, companiile de turnuri, Equinix și Iron Mountain devin REIT; SPAC-urile devin GENERAL).
     - **Pilotul:** 31.070 de luni-membru, dintre care 1.341 BANK și 467 fără nicio raportare
       cunoscută.

     Detalii în [dovezi](evidence/p4/README.md#profilurile-istorice-ale-membrilor-2026-12-14).
     - **Decizia pentru bănci** (utilizatorul, 2026-12-11): sunt excluse explicit din pilot.
       Rândurile BANK rămân nescorate, cu `MISSING_REGULATORY_ANCHOR`, și apar separat în raportul
       de acoperire.
     - [ ] FR Y-9C istoric, descărcat manual din FFIEC NIC, se adaugă înaintea evaluării pe 10 ani.
  5. [x] Secțiunea transversală istorică pentru fiecare lună, în formatul inputurilor de producție,
     sub politica de disponibilitate, scorată cu pregătirea v6 și modelul 1.7.0. Gata pe 2026-12-14
     (`quant_research.historical_scores`). Documentele au prețuri și sunt în `local-backups/p4/scores`.
     - **Verificarea:** pe 2026-12-08, secțiunea reconstruită din colecțiile de cercetare se potrivește
       cu publicația 1.7.0 din producție: corelația rangurilor este 0,995 pe companiile GENERAL.
       Diferențele au cauze cunoscute: componența mai nouă, băncile fără Y-9C, spin-off-urile și
       raportările colectate după 2026-12-02.
     - **Pilotul:** 60 de luni, 31.417 luni-titlu, 169 de excluderi. Băncile au doar Momentum
       (`MISSING_REGULATORY_ANCHOR` e soft), deci evaluarea trebuie să excludă profilul BANK.
     - **Maparea v4 (V040):** `sec-us-gaap-v3` nu are trei concepte folosite înainte de 2018. În
       2017, cu v3, doar 50% dintre companiile GENERAL scorate au toate trei familiile.
       `sec-us-gaap-v4` adaugă conceptele ca rezervă și urcă ponderea la 68% în 2017 (71–72% în
       2021). Construcția v4 este doar în cercetare.
     - [x] **Decizia pentru v4** (utilizatorul, 2026-12-15): pilotul se evaluează cu v4, prin modelul
       1.8.0 (aceleași formule, pregătirea v7, fixture, certificare;
       [dovezi](evidence/p4/README.md#modelul-180-2026-12-15)).
     - [ ] Decizia utilizatorului, după publicația din decembrie pe 1.7.0: dacă producția trece la
       1.8.0. Ar cere v4 în colector, o colectare SEC nouă și o migrare care înregistrează modelul.

     Detalii în [dovezi](evidence/p4/README.md#secțiunea-transversală-istorică-2026-12-14).
  6. [x] Randamentele ulterioare (execuție la deschiderea următoare, dividende, delistări), panoul
     pentru `quant_research.validation` și raportul de acoperire. Gata pe 2026-12-15
     (`quant_research.historical_returns`). Panourile v3 și v4 sunt în `local-backups/p4/returns`.
     - **Panoul:** 29.902 de luni-titlu în 60 de luni. Sunt excluse și numărate 1.341 de luni-titlu
       BANK, 169 nescorate și 5 care nu se mai tranzacționau la execuție. Acoperirea lunară este
       98,6–100% din membrii care nu sunt bănci.
     - **Ieșirile:** 55 de titluri ies din tranzacționare în intervalele panoului. 14 au acțiune
       terminală la Alpaca, iar 41 au o revizuire cu 8-K-ul emitentului
       (`infrastructure/reference-data/historical-exit-reviews.json`).
     - **Integritatea temporală:** niciun fapt și niciun preț de după cutofful lunii lui.
     - **Fluxul validatorului:** rulează cap-coadă pe scoruri placebo. Performanța modelului nu a
       fost calculată, ca decizia despre v4 să se ia pe acoperire, nu pe rezultat.

     Detalii în [dovezi](evidence/p4/README.md#randamentele-ulterioare-și-panoul-2026-12-15).
  7. [x] Evaluarea pilotului pe partiția de dezvoltare (2017-01 – 2019-12), cu modelul 1.8.0. Gata pe
     2026-12-15. **Niciun prag de performanță nu este trecut:** IC pe 6 luni −0,017 (t = −0,59), iar
     top 20 este sub ponderarea egală cu 0,61% pe lună. Validarea și testul final nu au fost evaluate.
     - **Descompunerea exploratorie:** familia Value are IC −0,072 (t = −2,68); Quality și Momentum au
       0,02, nesemnificativ.
     - **Metrici lipsă:** `ebit_ev` și `roic` nu intră practic în niciun scor GENERAL, nici în pilot,
       nici în publicația `c8a1f026`. Pe toate cele 36 de luni, `ebit_ev` apare în 6 și `roic` în 5,
       la cel mult 27 de companii.
     - [x] Cauza (2026-12-15,
       [dovezi](evidence/p4/README.md#de-ce-lipsesc-ebit_ev-și-roic-2026-12-15)): conceptul de dobândă
       s-a schimbat (77 din 412 companii îl mai au), preferențialele și interesele minoritare omise nu
       sunt tratate ca zero, iar datoria apare sub alte concepte. `book_market` lipsește din aceeași
       cauză a preferențialelor.
     - [x] **Modelul candidat 1.9.0** (decizia utilizatorului, 2026-12-15;
       [dovezi](evidence/p4/README.md#modelul-190-2026-12-15)): maparea v5 (V041) și pregătirea v8, cu
       dobânda sub conceptul nou și zero pentru preferențialele și interesele minoritare omise. La
       2019-12, `ebit_ev` trece de la 0 la 62 de companii, `roic` de la 0 la 46, iar `book_market` de
       la 139 la 284. Nu se publică.
     - [x] Evaluarea pilotului pe 1.9.0, pe aceeași partiție de dezvoltare (2026-12-15,
       [dovezi](evidence/p4/README.md#evaluarea-pilotului-pe-190-2026-12-15)). **Nici 1.9.0 nu trece vreun
       prag de performanță:** IC pe 6 luni −0,024 (t = −0,73), iar top 20 este sub ponderarea egală cu
       0,28% pe lună. Diferența de IC față de 1.8.0 nu este semnificativă (t = −0,90), iar Value rămâne
       negativă (t = −3,17). Validarea și testul final nu au fost evaluate.
     - [x] Analiza datoriei raportate sub alte concepte (2026-12-15,
       [dovezi](evidence/p4/README.md#datoria-raportată-sub-alte-concepte-2026-12-15)), fără model și fără
       performanță. Cu totalul `LongTermDebt` și liniile cu leasing financiar, `ebit_ev` ar avea
       inputurile la 99 de companii de producție în loc de 57, iar `roic` la 89 în loc de 49.
     - [x] **Modelul candidat 1.10.0** (decizia utilizatorului, 2026-12-15;
       [dovezi](evidence/p4/README.md#modelul-1100-2026-12-15)): maparea v6 (V042) și pregătirea v9, cu
       cele două reguli. La 2019-12, `ebit_ev` trece de la 62 la 97 de companii, iar `roic` de la 46 la
       69. Nu se publică.
     - [x] Evaluarea pilotului pe 1.10.0, a treia pe această partiție de dezvoltare
       (aprobată de utilizator pe 2026-12-15, rulată o singură dată pe 2026-12-16;
       [dovezi](evidence/p4/README.md#evaluarea-pilotului-pe-1100-2026-12-16)). **Nici 1.10.0 nu trece vreun prag
       de performanță:** IC pe 6 luni −0,020 (t = −0,58), iar top 20 este sub ponderarea egală cu 0,25%
       pe lună. Diferența de IC față de 1.9.0 nu este semnificativă (t = 1,23), iar Value rămâne
       negativă (t = −3,05). Validarea și testul final nu au fost evaluate.
     - [x] Decizia utilizatorului (2026-12-16): P4 continuă cu extinderea istoricului spre ~10 ani (mai
       jos), nu cu alte variante pe 2017–2019.

     Detalii în [dovezi](evidence/p4/README.md#evaluarea-pilotului-pe-partiția-de-dezvoltare-2026-12-15).
- [ ] **Extinderea la ~10 ani** (aprobată de utilizator pe 2026-12-16;
  [protocolul](evidence/p4/README.md#protocolul-evaluării-pe-2017-2022-2026-12-16)).
  Prețurile, raportările SEC, componența și sectoarele sunt colectate din 2016 până în 2026-12.
  - **Partițiile, fixate pe data scorului:** dezvoltare 2017–2022 (72 de luni), validare 2023–2024 (24),
    test final 2025–2026 (24). Anii 2020–2021, neevaluați în pilot, intră în dezvoltare.
  - **Candidatul:** 1.10.0, neschimbat. **Băncile** rămân excluse, ca în pilot: sunt circa 4% din
    lunile-membru, iar FR Y-9C istoric cere 42 de descărcări manuale.
  - **Calendarul:** prima lună posibilă este 2017-01 (Momentum cere 253 de sesiuni, iar prețurile încep la
    2016-01-04). Randamentul pe 6 luni al lunii 2026-12 există abia după 2027-07-01; cu prețurile de
    azi, seria completă se oprește la 2026-05 (113 luni).
  - Pașii:
    1. [x] Protocolul și partițiile fixe în validator (`P4_CALENDAR_V1`), înaintea oricărui rezultat
       (2026-12-16).
    2. [x] Scorurile pentru 2022, ieșirile noi din tranzacționare și panoul 2017–2022 (2026-12-16): 72 de
       luni, 35.980 de rânduri, 62 de ieșiri dovedite.
    3. [x] O singură evaluare pe dezvoltare, cu 2020–2022 raportat separat (2026-12-16,
       [dovezi](evidence/p4/README.md#evaluarea-pe-2017-2022-cu-1100-2026-12-16)). **1.10.0 nu trece:**
       IC pe 6 luni −0,031 (t = −1,62), iar pe anii noi −0,042 (t = −2,03). Semnele familiilor se
       inversează între 2017–2019 și 2020–2022. Conform protocolului, modelul nu merge la validare.
    4. [x] Direcția după acest rezultat (decizia utilizatorului, 2026-12-16): formula și ponderile nu se
       ajustează după aceste cifre, iar publicațiile lunare continuă. Aplicația spune acum că testul pe
       istoric nu a arătat putere predictivă. Modelul următor pornește de la o ipoteză scrisă înainte (P5).
    5. [ ] Scorurile pentru 2023–2026-05, numai pentru un model care trece de dezvoltare.
    6. [ ] Validarea pe 2023–2024, o singură dată, numai pentru un model înghețat care trece pragurile pe
       dezvoltare. Testul final, după 2027-07-01, cu deschidere explicită. El nu este complet neatins:
       lunile publicate din 2026 au randamentele afișate în pagina Randament.
  - [ ] **FR Y-9C istoric pentru bănci** (opțional, după evaluare): 23 de holdinguri BANK din 2017 încoace,
    adică cele 19 actuale plus Comerica, SunTrust, SVB și Zions. Cere fișierele `BHCFaaaallzz.ZIP` de pe
    [NIC](https://www.ffiec.gov/npw/FinancialReport/FinancialDataDownload) pentru fiecare trimestru
    2015-09-30 – 2026-06-30, fără 2025-09-30 și 2025-12-31, care există (42 de fișiere); o regulă pentru
    momentul în care un raport devine cunoscut (propus: termenul oficial plus 15 zile) și verificarea codurilor
    în formularele vechi. Fișierele pot conține valori corectate ulterior.
- [ ] Date anterioare începutului evaluării pentru inițializarea indicatorilor (aproximativ un an
  de prețuri pentru Momentum, plus istoricul financiar pentru bilanțurile comparative).
- [ ] Reconstrucția universului la fiecare dată, inclusiv companiile eliminate sau delistate; nu se
  folosesc cele 518 instrumente actuale ca univers fix.
- [x] **Politică explicită de disponibilitate istorică** (decizia utilizatorului, 2026-12-11). Data
  publicării și data descărcării rămân distincte. Importul de azi nu face nimic cunoscut în trecut, iar
  timestampurile nu se modifică. Regulile, pe surse:
  - **SEC:** o valoare este cunoscută din momentul în care EDGAR a acceptat raportarea care a adus-o
    (`acceptanceDateTime`). O raportare ulterioară, ca un amendament sau o valoare comparativă, o
    înlocuiește de la propria acceptare.
  - **Prețurile:** bara sesiunii d este cunoscută la închidere + 16 minute.
  - **Acțiunile corporative:** se aplică de la ex-date.
  - **Componența:** contează de la data efectivă.
  - **Sectorul:** este cel din revizia listei valabile la acea dată.

  Momentul descărcării (`retrieved_at`) se păstrează separat. Implementarea vine cu pașii pilotului.
- [ ] Scoruri lunare reproductibile și randamente ulterioare, cu reguli explicite pentru selecție,
  ponderare, rebalansare, execuție, dividende, splituri, delistări, comisioane și slippage.
- [ ] Evaluarea rankingului (corelația rang–randament, grupe superioare/inferioare) separat de
  portofoliu (randament, volatilitate, drawdown, turnover, benchmarkuri compatibile).
- [ ] Partiționare cronologică 60/20/20, ferestre walk-forward și separarea observațiilor care
  traversează granițele; testul final rămâne închis până la fixarea modelului.
- [ ] Raport de acoperire pe lună/profil/sector și teste de integritate temporală. Există pentru
  pilot (pasul 6, 2026-12-15); rămâne istoricul de ~10 ani.

Criteriu de finalizare: pilot reproductibil, inventar de lipsuri și apoi istoric extins cu
proveniență și evaluare în afara perioadei de dezvoltare. Durata singură nu aprobă modelul; pragul
de aproximativ 10 ani este o cerință a proiectului, nu o garanție statistică.

Referință metodologică: [QuantConnect Research Guide](https://www.quantconnect.com/docs/v2/writing-algorithms/key-concepts/research-guide).

### P3 — Acoperirea profilurilor financiare și REIT

Se reia după P4 (decizia utilizatorului, 2026-12-09).

Gata:

- [x] Audit al clasificărilor și mapare explicită a profilurilor (2026-11-24): V027 cu
  `sec-sic-profiles-v1`, apoi `sec-sic-profiles-v2` (V029) pentru BANK.
  ([dovezi](evidence/p3/README.md)). Trecerea burselor, administratorilor de active, brokerilor de
  asigurări sau managed care la GENERAL rămâne o schimbare de model pentru P5.
- [x] Inventarul XBRL (2026-11-24): niciun profil nu se poate activa numai din SEC
  ([dovezi](evidence/p3/README.md#inventarul-datelor-pentru-bănci-asigurători-și-reit-2026-11-24)).
- [x] Bănci, modelul 1.6.0 (2026-12-07): capitalul CET1 din FR Y-9C (V028), maparea SEC
  `sec-us-gaap-v3` (V030), pregătirea v5, V031. Prima publicație `950bea6b` (04.12) se reproduce
  identic, iar `validate_banks.py` confirmă metricile, inputurile SEC și faptele Y-9C.
- [x] Bănci, modelul 1.7.0 (2026-12-09): datele contabile ale băncilor din FR Y-9C (`ffiec-y9c-v2`,
  V032), pregătirea v6, V033. Băncile COMPLETE cresc de la 6 la 16 din 19; non-băncile au compozitul
  identic. Publicația `c8a1f026` (08.12) se reproduce identic. Rămân PARTIAL: KEY și HBAN
  (răscumpărări SEC indisponibile la data Y-9C) și C (`STALE_SHARES`).

Deschis:

- [ ] **Colectarea SEC pentru rapoartele combinate cu un co-registrant.** 9 REIT-uri (BXP, DLR, ESS,
  FRT, KIM, MAA, PLD, REG, VMRK) au ultimul raport stocat la 31.03 sau 30.06, deși au depus 10-Q
  pentru 30.09. Pentru PLD, verificat pe EDGAR: SEC companyfacts atribuie faptele din 10-Q-urile
  combinate CIK-ului parteneriatului operațional, nu celui colectat
  ([dovezi](evidence/p3/README.md#inventarul-reit-pe-datele-sec-v3-2026-12-09-numai-citire)).
  - **Afectează și scorurile publicate (constatat 2026-12-16):** din iulie 2026 lipsesc și rapoarte a 21 de companii
    generale, 20 de utilități și WMB. 14 utilități sunt clasate acum numai pe momentum, trei dintre ele în top 50
    ([dovezi](evidence/p3/README.md#rapoartele-combinate-lipsesc-din-fluxul-sec-din-iulie-2026-2026-12-16)). Blochează și
    formula REIT.
  - **Necesită decizia utilizatorului** asupra corecturii: citirea CIK-ului co-registrantului, păstrând numai faptele din
    rapoartele emitentului listat, apoi teste și o colectare SEC nouă. Propunere: după publicația din decembrie și
    înaintea celei din ianuarie, ca să nu riște publicația.
- [ ] **REIT: formula.** Contractul 1.2 (AFFO, NOI same-store, ocupare, reconcilierea FFO/AFFO) nu se
  poate alimenta din SEC XBRL. Un FFO simplificat (profit comun + D&A − câștiguri + deprecieri) are
  bazele la 27/28, cu limite: D&A total include amortizarea non-imobiliară, absența câștigurilor și
  deprecierilor nu dovedește zero, iar ajustările JV/interese minoritare lipsesc. Decizie necesară:
  FFO simplificat (model nou, validat față de FFO-ul raportat) sau o sursă externă pentru FFO/AFFO.
- [ ] **Asigurători:** ancora RBC nu există în surse publice (date NAIC licențiate). Decizie
  necesară: licența datelor sau o ancoră alternativă (schimbare de model).
- [ ] Validarea pe exemple reale a profilurilor asigurători și REIT, la activarea lor.

Criteriu de finalizare: fiecare profil activat are date, formule și cazuri verificate; profilurile
încă nesuportate sunt vizibile și explicate.

### P5 — Evaluarea modelului și a politicii pentru metricile lipsă

Formula flexibilă a fost implementată în P2 (modelele 1.3–1.11). P5 păstrează evaluarea istorică și
compararea variantelor; creșterea acoperirii nu demonstrează singură performanța predictivă.
Depinde de infrastructura din P4.

- [x] **Ipoteza pentru modelul următor** (2026-12-16, [dovezi](evidence/p5/README.md)), scrisă fără
  randamente: ponderea unei componente lipsă nu se mai redistribuie. Azi, scorurile numai din Momentum sunt
  18% din total, dar 45% din top 20 pe 2017–2022; în publicația `c8a1f026` sunt 5 din 20.
- [x] Candidatul 1.11.0 este implementat (2026-12-16, decizia utilizatorului), fără publicare.
- [x] Testul lui 1.11.0 pe 2017–2022, o singură dată (2026-12-16,
  [dovezi](evidence/p5/README.md#testul-lui-1110-pe-20172022-2026-12-16)). **Ipoteza nu este susținută:**
  diferența de IC față de 1.10.0 este +0,0016 (t = 0,40), iar 7 din 8 praguri pică. 1.11.0 nu merge la
  validare, 2023–2026 rămân închiși și nu se mai încearcă variante de combinare pe 2017–2022.
- [ ] Decizia utilizatorului, după publicația din decembrie: dacă regula din 1.11.0 se adoptă în producție
  numai pentru comparabilitate, fără pretenția de performanță.
- [x] Direcția următoare (2026-12-16): cercetare în literatura academică și a fondurilor cantitative, pentru indicatori
  noi pe care îi putem calcula. A ieșit o singură propunere, **formula de numerar**
  ([ipoteză și protocol](evidence/p5/cash-formula.md)): numerarul produs și creșterea redusă a capitalului, în interiorul
  sectorului. Se calculează pentru 98% din companiile generale.
- [x] Formula de numerar (candidat 2.0.0) este implementată ca modul de cercetare și testată o singură dată pe 2017–2022
  (2026-12-16, [rezultat](evidence/p5/cash-formula.md#rezultatul-testului-2026-12-16)). **Rezultat: nedecis.** Cea mai bună
  cincime a depășit-o pe cea mai slabă cu 0,12% pe lună după costuri, dar t = 0,54, sub pragul de 2. Producția nu se
  schimbă, formula rămâne înghețată, iar 2023–2026 rămân închiși.
- [x] Decizia utilizatorului (2026-12-16): deocamdată nu se cumpără date. Testul aceleiași formule pe companiile medii, cu
  date Sharadar, este amânat.
- [x] **Urmărirea lunară a formulei de numerar**, în paralel cu formula publicată (decizia utilizatorului, implementată
  2026-12-16). Clasamentul ei se salvează după fiecare publicație, din date deja colectate, fără să apară în aplicație și
  fără bani reali. Măsura și regula de înlocuire sunt fixate înainte de prima lună ([reguli](evidence/p5/cash-tracking.md)).
  Prima lună: decembrie 2026.
- [x] Verificarea de fezabilitate pentru testul pe **companiile medii, 2017–2022, din surse gratuite** (2026-12-17,
  [raport](evidence/p5/midcap-feasibility.md)). Testul este posibil numai pe S&P 400, cu ~300 de companii generale pe lună.
  Locurile 501–1500 nu se pot reconstitui gratuit, iar lista S&P 600 de pe Wikipedia este greșită înainte de 2021-03.
  Componența S&P 400 de pe Wikipedia nu este point-in-time: lista a rămas în urmă luni întregi, iar din tabelul schimbărilor
  lipsesc ieșiri. Ea cere o reconstituire cu revizuiri, ca în P4, pentru ~570 de emitenți noi. Prețurile Alpaca există pentru
  toate cele 40 de titluri ieșite din eșantion; 3 au identitatea de verificat. Șansa de a trece t ≥ 2: ~10–50% înainte de
  costuri, după mărimea efectului.
- [ ] Decizia utilizatorului, după publicația din decembrie: testul pe S&P 400, cu protocol scris înainte și efort comparabil
  cu pilotul P4, sau numai urmărirea lunară (28% șanse în cinci ani, dacă efectul este cel publicat).
- [ ] Compararea modelului actual cu variante explicite: metrici alternative pe profil, scoruri parțiale
  etichetate separat de cele complete.
- [ ] Efectul asupra rangurilor, sectoarelor, grupurilor de normalizare și companiilor cu date
  puține; analiză de sensibilitate la lipsuri.
- [ ] Separarea indicatorului de acoperire de o eventuală măsură de încredere.
- [ ] Normalizarea pe sector comparată cu cea pe industrie, unde există clasificări și date
  suficiente (din P2b.1): acoperire, stabilitatea rangurilor și performanță istorică.
- [ ] Profilurile din intervalul SIC 60–69 (burse, administratori de active, brokeri de asigurări,
  managed care) mutate la GENERAL, ca variantă de model (din P3).
- [ ] Validare istorică pe date disponibile la momentul evaluat, inclusiv costuri.
- [ ] Dacă adoptăm o variantă: versiune nouă de model, manifest, fixture-uri și comparație
  documentată cu modelul publicat.

Criteriu de finalizare: alegerea formulei are dovezi privind acoperirea și comparabilitatea. Mai
multe rânduri cu scor nu sunt singurul criteriu de succes.

### P6 — Pilot european

Decizie condiționată de performanța modelului (decizia utilizatorului, 2026-12-09): pilotul începe
numai dacă evaluarea din P4/P5 și monitorizarea arată că modelul merită extins.

- [ ] Alegerea universului pilot după verificarea surselor, licențelor, costurilor și acoperirii
  istorice; indicele exact rămâne de stabilit.
- [ ] Extinderea identificatorilor, burselor, calendarelor și listărilor multiple; reguli explicite
  pentru clasa/listarea principală.
- [ ] Furnizori și mapări pentru raportări europene/IFRS și prețuri ajustate.
- [ ] Moneda raportării, moneda prețului și conversii FX datate; eliminarea presupunerilor USD.
- [ ] Filtre regiune/țară/bursă/monedă și clasamente regionale inițiale.
- [ ] Validarea comparabilității înaintea unui clasament global.

Criteriu de finalizare: pilot cu identitate, date și calcule verificate cap-coadă, raport de
acoperire și reguli explicite de comparație SUA–Europa.

### P7 — Rulare continuă, resurse și alegerea serverului

Decizie condiționată de performanța modelului (decizia utilizatorului, 2026-12-09): serverul și
rularea automată se aleg numai dacă modelul merită rulat continuu. Până atunci, publicarea lunară
din M rămâne manuală, pe mașina locală.

Etapă de final, după problemele de date, acoperirea profilurilor și evaluarea modelului. Nu
presupune publicarea imediată a API-ului. Colectorul are moduri `catch-up-and-serve`/`sync-and-exit`,
checkpointuri persistente și outbox în PostgreSQL; publicarea Python rulează acum la cerere.

Constatări din rulările locale (P3): istoricul ajustat cere o recolectare completă (~260 de sesiuni,
~3 ore) pentru fiecare vintage, iar mașina locală rămâne fără memorie în aceste rulări.

- [ ] Verificarea configurației reale: colectori activați, calendar, snapshoturi de univers,
  dataseturi; înlocuirea override-urilor manuale din rulările one-off cu configurații numite.
- [ ] Separarea backfillului inițial de actualizările zilnice; auditul volumului de recolectare a
  seriilor ajustate, al cotelor furnizorilor și al duratei până la cutoff.
- [ ] Programarea prețurilor după disponibilitatea sesiunii, colectarea periodică a raportărilor
  (SEC, FR Y-9C trimestrial) și actualizarea calendarului și componenței indicilor.
- [ ] Rularea automată pe server a comenzii lunare din M, cu publicare atomică și păstrarea
  ultimei publicații complete în timpul sincronizării.
- [ ] Stări operaționale explicite (sincronizare, date restante, pregătit, publicat, blocat, cutoff
  ratat) și politică pentru cutoff ratat, fără schimbarea `observed_at`.
- [ ] Evitarea retry-urilor fără rezultat; alertare și reluare auditată.
- [ ] Măsurarea RAM, CPU, disc și I/O pe serviciu și pe stack, în repaus, colectare, backfill și
  publicare; estimarea creșterii stocării (istoric, surse brute, backupuri) cu retenție explicită.
- [ ] Raport înainte de închiriere: configurație minimă și recomandată, cost lunar, criterii de
  redimensionare.
- [ ] Deployment privat: volume persistente, secrete separate, restart automat, migrare controlată,
  monitorizarea restanțelor și a ultimei publicații; backup în afara mașinii și probă de restaurare.
- [ ] Expunerea publică a backend-ului web/UI, ca etapă separată, cu TLS și controlul accesului.
  Termenii Alpaca nu permit afișarea prețurilor, sau a valorilor din care se pot recalcula, altor
  persoane fără licență ([termeni](evidence/p4/README.md#termenii-alpaca-pentru-cercetarea-istorică-2026-12-10)):
  e nevoie de o licență de afișare sau de scoaterea acestor câmpuri.

Criteriu de finalizare: cicluri zilnice automate și o publicație lunară verificată cap-coadă, plus
o probă de oprire/repornire cu recuperare și alertare la cutoff ratat.

## Pas extra — Refactorizare și simplificarea codului

Etapă transversală, executată incremental împreună cu taskurile funcționale. Refactorizările
păstrează comportamentul, contractele și rezultatele numerice; schimbările de reguli se fac
separat, cu versionare. Câștigurile de performanță se raportează numai după măsurare.

- [x] DTO-uri/record-uri în locul `Map<String, Object>` în `web-backend`, începând cu `RankingPage`
  și `RankingQueryRepository`, păstrând numele JSON, precizia și semantica valorilor lipsă (2026-12-17).
  Clasamentul (`RankingRun`, `RankingRow`, cu factorii și excluderile) și căutarea (`CompanySearchItem.Score`) au
  acum record-uri explicite. Factorii și excluderile se construiesc din coloane numite, nu cu `to_jsonb`, ca o coloană
  nouă să nu apară singură în API. Verificat: răspunsurile vechi și noi sunt identice ca nume, valori și text numeric
  pe fixture-ul de test (9 cereri), pe toate cele 10 publicații locale (5.180 de rânduri) și pe 48 de pagini de
  căutare. Se schimbă numai ordinea cheilor în obiecte, fără efect pentru clienții JSON. Timestampurile rămân textul
  ISO-8601 generat de PostgreSQL. `FinancialsService` citește încă documentele stocate ale modelului (contract,
  perioade) ca `Map`, intern; răspunsul lui era deja tipizat.
- [ ] Separarea planificării, execuției colectorilor și verificării acoperirii din
  `IngestionCoordinator`; extragerea identității, simbolurilor și clasificărilor din
  `UniverseSnapshotImporter`, păstrând tranzacțiile și idempotența.
- [ ] Motive de eroare distincte pentru furnizor, validare, date lipsă și cutoff ratat, fără secrete;
  o schimbare a politicii de retry se verifică separat.
- [ ] Performanța normalizării în Python înaintea backtestingului extins din P4, cu comparație
  înainte/după pentru timp, memorie și rezultate.
- [ ] Curățare legacy: proiecția `market_bars`/`fundamental_snapshots` din colector, rolurile DB fără
  granturi (`quant_auth`, `quant_portfolio`, `quant_screener`); eliminarea numai după verificarea
  dependențelor, cu migrări noi pentru schemă.

Criteriu de finalizare pentru fiecare intervenție: teste relevante și contracte compatibile; pentru
model, reproducerea publicațiilor existente; pentru ingestie, verificarea reluărilor, deduplicării
și rollbackului.

## Reguli pentru actualizarea planului

P0–P2c sunt încheiate. Prioritatea 1 este M: publicarea fiecărei luni, înaintea oricărui alt task.
Urmează P4 (decizia utilizatorului, 2026-12-09); punctul de decizie asupra datelor istorice este
închis (2026-12-10). Componența istorică este importată (V035), iar lucrul continuă cu pilotul
2017–2021 (deciziile din 2026-12-11). Apoi P3 (corectura colectării pentru co-registranți, deciziile pentru REIT și asigurători)
și P5, care depinde de infrastructura de backtesting. După schimbările de model planificate se
îngheață versiunea finală și începe monitorizarea ei constantă. P6 și P7 se decid în funcție de
performanța modelului; până atunci publicarea lunară rămâne manuală, pe mașina locală.
Noile cerințe discutate se adaugă cu dependențe și criterii de finalizare.

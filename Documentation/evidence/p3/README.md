# P3 — audit al profilurilor contabile, 2026-11-24

> Valorile brute ale metricilor derivate din capitalizare (`earnings_yield`, `tangible_book`,
> `net_payout`, `fcf_yield`, `book_market`) din fișierele JSON de comparație au fost înlocuite cu
> `"REDACTED"` la 2026-12-10 (termenii Alpaca, [curățarea](../p4/README.md#curățarea-depozitului-public-2026-12-10)).
> Scorurile normalizate, rangurile și datele SEC au rămas.

Primul punct P3: auditul clasificărilor GENERAL, FINANCIAL, INSURER, EQUITY_REIT și UNKNOWN pe
publicația reală `bead056b-eb58-4e18-aa5b-6e7815d6f8e9` (model 1.5.0, data scorului 2026-10-30,
cutoff 2026-11-01T20:00Z). Auditul a citit numai baza de date (tranzacții `READ ONLY`). Nu am
schimbat modelul, publicația sau datele. Singura modificare de cod este corecția colectorului
descrisă la constatarea 1.

- Interogarea: [profiles-query.sql](profiles-query.sql). Pentru fiecare instrument non-GENERAL
  sau din sectoarele Financials și Real Estate, extrage profilul publicat, SIC-ul ultimului raport
  SEC înainte de cutoff, sectorul, motivul ultimei observații de profil și emitentul.
- Rezultatul: [bead056b-profiles.psv](bead056b-profiles.psv), 121 de rânduri.

## Regula actuală

`FundamentalDataStore` atribuie profilul din SIC-ul fiecărui raport SEC acceptat:

| SIC | Profil | Motiv stocat |
|---|---|---|
| 6798 | `EQUITY_REIT` | `NO_VALIDATED_FFO_AFFO_RECONCILIATION` |
| 6300–6399 | `INSURER` | `NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS` |
| restul 6000–6999 | `FINANCIAL` | `REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR` |
| lipsă, sau stare de colectare diferită de `COLLECTED`/`NOT_APPLICABLE` | `UNKNOWN` | starea colectării |
| oricare altul | `GENERAL` | — |

Pregătirea datelor (`scoring-inputs.sql`) folosește ultima observație de profil disponibilă
înainte de cutoff. Toate profilurile diferite de GENERAL sunt scorate numai pe momentum.

Pe `bead056b`: GENERAL 411, FINANCIAL 49, EQUITY_REIT 27, INSURER 23, UNKNOWN 8.

## Constatări

### 1. AutoZone (AZO) scorată greșit ca UNKNOWN — defect corectat

AZO are SIC 5531 (magazine de piese auto) și 36 de rapoarte 10-K/10-Q acceptate, toate cu profil
GENERAL. Colectarea SEC din 2026-10-24 (`fe858bc1`) a fost incrementală: configurația jobului avea
`startDate` = 2026-07-01. Anul fiscal AutoZone se încheie la sfârșitul lui august, deci ultimul
raport era din 2026-06-12, iar 10-K-ul urma abia după 2026-10-24. Fereastra nu conținea niciun
raport, colectorul a emis `NO_SUPPORTED_FILINGS`, iar acesta a scris o observație de profil
`UNKNOWN`, mai nouă decât cele GENERAL. În `bead056b`, AZO a fost scorată numai pe momentum.
Pachetul SEC primit era complet (8,1 MB, 34 de rapoarte periodice în catalog), deci problema nu
a venit de la sursă.

Singurul emitent afectat este AZO. Ceilalți 7 cu `NO_SUPPORTED_FILINGS` nu au avut niciodată
rapoarte acceptate.

**Corecție** (`market-data-producer`, `FundamentalDataStore`): `NO_SUPPORTED_FILINGS` nu mai scrie
`UNKNOWN` când emitentul are deja rapoarte disponibile la momentul observației. O fereastră
incrementală goală nu spune nimic despre natura afacerii. Starea rămâne în jurnalul de observații.
`NO_CIK` și emitenții fără niciun raport primesc în continuare `UNKNOWN`. Testul
`emptyIncrementalWindowKeepsTheProfileDerivedFromEarlierFilings` acoperă ambele cazuri.

Observația greșită din 2026-10-24 rămâne în jurnal, care este imuabil, la fel ca publicația
`bead056b`. Profilul AZO se corectează la următoarea colectare care preia 10-K-ul AZO, pentru că
observația GENERAL rezultată va fi mai nouă. Până atunci, o publicație nouă ar repeta eroarea.

### 2. UNKNOWN amestecă două situații diferite

Cei 7 emitenți rămași (ARM, ASML, CCEP, FER, NBIS, PDD, TRI) sunt emitenți privați străini care
depun 20-F/40-F și 6-K, nu 10-K/10-Q. Afacerea lor nu este necunoscută: toți sunt companii
operaționale de tip GENERAL. Lipsește suportul pentru formularele străine (IFRS sau US GAAP în
20-F). Propunere: o stare explicită, de exemplu `FOREIGN_FILER_FORMS_UNSUPPORTED`, separată de
„clasificare lipsă”, cu colectarea 20-F/40-F legată de P6.

### 3. Intervalul SIC 6000–6999 (FINANCIAL) este eterogen

Cele 49 de instrumente FINANCIAL au modele de afaceri care cer tratamente diferite:

| Grup | Instrumente | SIC | Formulele GENERAL se potrivesc? |
|---|---|---|---|
| Bănci și emitenți de carduri | BAC, C, COF, HBAN, JPM, KEY, PNC, RF, TFC, USB, WFC, BNY, CFG, FITB, MTB, NTRS, STT, AXP, SYF | 6021, 6022, 6199 | Nu: EV, FCF și profitul brut nu au sens pentru o bancă. Necesită model bancar (P/B, ROE, capital) cu date de reglementare (colectorul FFIEC există deja). |
| Brokeri și bănci de investiții | GS, MS, SCHW, IBKR, HOOD, RJF | 6211 | Nu: bilanț de tip bancar. |
| Burse | CME, ICE, NDAQ, CBOE | 6200 | Probabil da, pentru că sunt afaceri pe comisioane. Atenție: depozitele membrilor caselor de compensare umflă activele și numerarul. |
| Administratori tradiționali de active | BLK, TROW, BEN, IVZ | 6211, 6282 | Probabil da (comisioane). |
| Administratori alternativi | APO, KKR, BX, ARES, AMP | 6282 | Incert: APO și KKR consolidează asigurători (Athene, Global Atlantic), BX și ARES consolidează fonduri, iar AMP are bancă și anuități. |
| Brokeri de asigurări | AJG, AON, BRO, MRSH, WTW, ERIE | 6411 | Probabil da: sunt firme de servicii, nu își asumă risc de asigurare. Atenție: numerarul fiduciar umflă activele. |
| Cripto | COIN, MSTR | 6199 | MSTR are sectorul Information Technology, dar valoarea ei este dominată de deținerile de bitcoin. Nu se potrivesc formulele standard. |
| Imobiliare non-REIT | CBRE | 6500 | Da: servicii imobiliare. |
| REIT cu alt SIC | INVH | 6510 | INVH este REIT (locuințe unifamiliale), dar SIC-ul 6510 o pune la FINANCIAL. Ar trebui să fie `EQUITY_REIT`. |
| Redevențe din terenuri | TPL | 6792 | Probabil da. Sectorul ei este Energy. |

### 4. INSURER include afaceri de alt tip

- Managed care (UNH, ELV, CI, CNC, HUM, SIC 6324), în sectorul Health Care: sunt companii
  operaționale, iar EBIT și FCF au sens. Profitul brut nu este raportat ca atare. Sunt candidate
  la formulele GENERAL, cu verificarea metricilor Quality.
- Conglomerate cu activitate de asigurare: BRK.B și L (Loews, prin CNA). Nu se potrivesc nici
  formulele de asigurător, nici cele GENERAL fără ajustări.
- Asigurători propriu-ziși: P&C (ACGL, AIG, ALL, CB, CINF, EG, HIG, PGR, TRV, WRB, AIZ) și
  viață/sănătate (GL, MET, PRU, AFL, PFG). Au nevoie de un model de asigurător (P/B, ROE,
  rezultat tehnic).

### 5. Alte anomalii de date

- **BNY**: CIK-ul `0001390777` este corect (Bank of New York Mellon), dar numele legal din
  `reference.issuers` este „BLACKROCK NEW YORK MUNICIPAL INCOME TRUST”, adică alt emitent, care a
  folosit în trecut simbolul BNY. Căutarea după nume în UI nu găsește banca. Sursa numelui trebuie
  urmărită și corectată, cu proveniență.
- **VMRK** (CIK `0000906107`, Equity Residential) și **MRSH** (CIK `0000062709`, Marsh &
  McLennan): CIK-urile corespund emitenților, dar simbolurile diferă de cele pe care le cunosc
  (EQR, MMC). Nu am verificat dacă simbolurile s-au schimbat recent.
- **Motivul afișat** pentru unele REIT-uri (DLR, FRT, MAA, PLD, REG, UDR, WELL), pentru C, HBAN,
  CB, HUM, PFG și pentru SPGI, PYPL, V este `NO_MAPPED_FACTS`. Vine din ultima observație de
  profil, adică dintr-un raport fără fapte mapate, și ascunde motivul real (de exemplu,
  `NO_VALIDATED_FFO_AFFO_RECONCILIATION` pentru un REIT). Profilul este corect, doar diagnosticul
  e înșelător.

## Impact estimat al unei mapări revizuite (propunere, neimplementată)

Dacă bursele, administratorii tradiționali, brokerii de asigurări, CBRE, TPL și managed care ar
trece la formulele GENERAL (21 de instrumente), grupul de normalizare Financials ar crește de la
13 la 27 de companii, peste pragul de eșantion mic (20). Health Care ar câștiga 5 companii.
INVH ar trece la `EQUITY_REIT`.

Este o schimbare de model: cere o versiune nouă de model și de pregătire, manifest, fixture-uri,
reproducere și compararea rangurilor (P5). Nu o adopt fără validare. Corecția AZO nu schimbă
modelul, ci doar oprește o observație de profil greșită la sursă.

## Maparea explicită, versiunea `sec-sic-profiles-v1` (2026-11-24)

Al doilea punct P3. Intervalele SIC fixate în cod devin o politică versionată în bază
(migrația V027), aleasă de cererea de publicare:

- `reference.profile_mapping_rules` conține reguli pe emitent (CIK) sau pe un interval SIC
  inclusiv. Prioritatea: regula de emitent, apoi intervalul cel mai îngust. Fiecare regulă are
  `model_profile` (ce vede modelul: GENERAL, FINANCIAL, INSURER sau EQUITY_REIT), un
  `business_profile` explicativ (BANK, MARKET_INFRASTRUCTURE, ASSET_MANAGER, INSURANCE_BROKER,
  MANAGED_CARE, PROPERTY_CASUALTY_INSURER etc.), motivul nesuportării și justificarea.
  Versiunea are suma de control a regulilor.
- **v1 păstrează tratamentul din model.** Cele 26 de reguli reproduc intervalele vechi. Singura
  corectură de profil este INVH → EQUITY_REIT. Nicio companie nu trece la formulele GENERAL;
  candidații sunt marcați în justificare și rămân pentru P5.
- Pregătirea (`scoring-inputs.sql`) aplică maparea numai când cererea are `profileMapping`.
  Atunci SIC-ul vine din ultimul raport acceptat înainte de cutoff, iar stările de colectare nu
  mai suprascriu profilul. Pentru GENERAL, starea faptelor vine tot din observația raportului.
  Fără mapare, interogarea dă exact rezultatul anterior.
- `scoring-inputs.sql` este un artefact înghețat: `freeze.json` înregistrează actualizarea
  (`implementation_revision.input_query_update`). Versiunea veche și freeze-ul anterior sunt în
  [model-v1.5-p3-profile-mapping-archive](../../../research-engine/fixtures/model-v1.5-p3-profile-mapping-archive).
  Modelul, manifestul, pregătirea și fixture-urile nu se schimbă.

### Validare pe date reale

[validate_mapping.py](validate_mapping.py) rulează totul într-o singură tranzacție pe baza
locală, anulată la final: aplică V027, reconstruiește documentul `bead056b` cu noua interogare,
apoi încarcă aceeași cerere cu maparea. Rezultat: [mapping-v1-validation.json](mapping-v1-validation.json).

- **Reproducere identică:** SHA-256 `94200f16f86ea33dcf5f15b5c8ed56204a242e6891a9e7071f1b759883164d1c`
  pentru documentul stocat și pentru cel reconstruit, cu fusul original `Europe/Bucharest`.
- **Cu maparea se schimbă 14 instrumente, toate intenționat:**
  - AZO: UNKNOWN → GENERAL (formulele contabile, sectorul Consumer Discretionary);
  - INVH: FINANCIAL → EQUITY_REIT;
  - C, CB, DLR, FRT, HBAN, HUM, MAA, PFG, PLD, REG, UDR, WELL: motivul `NO_MAPPED_FACTS` devine
    motivul real al profilului.

  Profiluri: GENERAL 411 → 412, EQUITY_REIT 27 → 28, FINANCIAL 49 → 48, UNKNOWN 8 → 7, INSURER 23.

Teste: `test_profile_mapping_follows_the_filing_sic_not_a_later_collection_status` (bază reală
migrată, cazurile AZO, REIT și regula de emitent INVH) și
`test_profile_mapping_is_optional_and_absent_from_former_requests`.

**Aplicare pe baza locală (2026-11-24):** după backupul verificat
`local-backups/p3-v027-20261124/` (dump 2,47 GB, `pg_restore --list`, SHA-256 verificat după
copiere; fără restaurare de probă completă), serviciul `database-migrations` a aplicat V027 ca
`quant_migrator`. Versiunea `sec-sic-profiles-v1` are id-ul
`864a49b3-1818-457b-bcc1-ed0f68f4caec`, 26 de reguli și suma de control
`3275ee733bc189bfa810ba99d09f6b7aa573af2f8643fd722f46ba2b7c276c5d`, identică cu cea din
validare. Rolurile `quant_scoring`, `quant_research`, `quant_web` și `quant_ingestion` au
drept de citire. Nu s-a publicat încă niciun run cu maparea.

## Inventarul datelor pentru bănci, asigurători și REIT (2026-11-24)

Începutul punctului P3.3. Formulele acestor profiluri există în motorul înghețat 1.2
(`research-engine/src/quant_research/model/engine.py`, contractele din `manifest.json`). Modelul
publicat 1.5 le scorează însă numai pe momentum. Întrebarea este dacă datele cerute de formule
există. [xbrl-inventory.sql](xbrl-inventory.sql) caută, numai citire, în cel mai recent răspuns
SEC stocat al fiecărui emitent din `bead056b` conceptele `us-gaap` relevante. Rezultatul
complet: [xbrl-inventory.psv](xbrl-inventory.psv). „Recent” înseamnă o valoare cu perioada
încheiată după 2025-06-30.

| Profil (emitenți) | Ce cer formulele 1.2 | Ce raportează SEC în XBRL | Concluzie |
|---|---|---|---|
| BANK (19: bănci 6021/6022, AXP, SYF) | Value: profit către acționarii comuni, capital tangibil, dividende și răscumpărări. Quality: ROA, CET1/RWA, credite neperformante. Ancoră: CET1 față de cerința de capital, la nivelul grupului listat (`PUBLIC_PARENT`). | Capitaluri proprii, goodwill și profit pentru acționarii comuni: 19/19. Răscumpărări: 18/19. Dividende: 12/19 cu `PaymentsOfDividendsCommonStock`. CET1: 3–4/19 recent. Indicatori ponderați la risc: 4–6/19 recent. Credite neperformante: 7/19 recent. | Partea Value se poate calcula din SEC. Capitalul (ancora) **nu**: necesită FR Y-9C (FFIEC/NIC, public). Importul FFIEC existent acceptă doar Call Report, la nivel de bancă subsidiară, și are 0 fapte încărcate. |
| PC_INSURER (10) și LIFE_INSURER (5) | Value ca la bănci. Quality: ROE operațional, combined ratio sau ROA operațional, stabilitate pe 12 trimestre. Ancoră: RBC statutar. | Prime câștigate: 10/10 și 5/5. Daune: 9/10 și 5/5. Capital statutar: 5/10 recent. Raportul RBC: absent. | Ancora RBC **nu există** în surse publice prelucrabile (date NAIC, licențiate). Fie se licențiază datele, fie se schimbă ancora, ceea ce e o schimbare de model. |
| EQUITY_REIT (28, inclusiv INVH) | FFO, AFFO (capex de întreținere, îmbunătățiri pentru chiriași, comisioane), EBITDAre, NOI same-store, reconcilierea FFO/AFFO. | Amortizarea imobiliară (Schedule III): 21/28 recent. Depreciere: 11/28. Dobândă plătită: 28/28. Datorie: 22/28. Componentele AFFO și NOI same-store sunt non-GAAP: practic absente. | Contractul 1.2 (AFFO, same-store) **nu se poate alimenta** din XBRL. Un FFO aproximat NAREIT din XBRL ar fi o formulă nouă, de versionat și validat. |

Niciun profil nu poate fi activat doar cu date noi mapate din SEC fără o decizie:

- **Bănci:** o sursă nouă (FR Y-9C), cu colector sau import, mapare pe emitent (RSSD ↔ CIK)
  și disponibilitate în timp. Formula rămâne cea din contractul 1.2.
- **Asigurători:** o licență de date sau o ancoră alternativă (schimbare de model).
- **REIT:** o formulă simplificată, cu FFO din XBRL (schimbare de model).

## Bănci: import FR Y-9C, etapa datelor (2026-11-24)

Decizia utilizatorului: băncile se activează prin FR Y-9C. Etapa aceasta pregătește doar
**importul datelor**. Inputurile BANK din pregătire și versiunea de model cu contractul BANK
urmează după ce datele reale sunt încărcate și verificate.

### Verificarea codurilor în sursa oficială

Sursa: formularul curent FR Y-9C al Federal Reserve (OMB 7100-0128, „Approval expires
December 31, 2028”, 73 de pagini), descărcat de pe
[pagina FR Y-9C](https://www.federalreserve.gov/apps/reportingforms/Report/Index/FR_Y-9C)
(linkul „Current” al formularului; SHA-256
`f80f4d4734a67976906f8249f9e9ed713b8336085564914fa61f04aaff4e253a`). Prefixul de coloană vine
din antetul fiecărei secțiuni: BHCA pentru coloana A (abordarea standardizată), BHCW pentru
coloana B (abordarea avansată, numai holdingurile care au ieșit din parallel run) și BHCK pentru
sumele consolidate.

| Cod | Formular | Metrică | Unitate sursă → canonică |
|---|---|---|---|
| BHCAP859 / BHCWP859 | HC-R I item 19, col. A / B | `CET1_CAPITAL` / `_ADVANCED` | mii USD → USD |
| BHCAA223 / BHCWA223 | HC-R I item 46.a / 46.b | `RISK_WEIGHTED_ASSETS` / `_ADVANCED` | mii USD → USD |
| BHCAP793 / BHCWP793 | HC-R I item 47, col. A / B | `CET1_RATIO` / `_ADVANCED` | procent → fracție |
| BHCA7204 | HC-R I item 31 | `TIER1_LEVERAGE_RATIO` | procent → fracție |
| BHCALE85/86/87, BHCWLE85/86/87 | HC-R I item 60.a/b/c (holdingurile sub capital plan rule) | `STRESS_CAPITAL_BUFFER`, `GSIB_SURCHARGE`, `COUNTERCYCLICAL_BUFFER` (+ `_ADVANCED`) | procent → fracție |
| BHCK1406 / 1407 / 1403 | HC-N item 9 (Total loans and leases), col. A / B / C | `PAST_DUE_30_89_LOANS`, `PAST_DUE_90_LOANS`, `NONACCRUAL_LOANS` | mii USD → USD |
| BHCK2122 | HC-C item 12 | `GROSS_LOANS` | mii USD → USD |

Formularul cere explicit raportarea fiecărui raport și buffer „as a percentage, rounded to four
decimal places, e.g., 12.3456”. Sumele sunt „Dollar Amounts in Thousands”.

Formatul fișierului, confirmat pe fișierul real `BHCF20260930.txt` (descărcat manual de
utilizator; pagina NIC întoarce 403 clienților automați): text separat prin `^`, terminații
CRLF, un singur rând de antet (fără rând de descriere), 2.247 de coloane unice, 456 de
holdinguri, toate cu `RSSD9999` = 20260930. **Fișierul nu este UTF-8** (octetul `0xD4` într-un
câmp text), așa că formatul Y-9C se citește ca ISO-8859-1, o decodare fără pierderi.

### Implementare

- `RegulatoryReport` (ingestion-contract) acceptă versiunea de mapare `ffiec-y9c-v1`.
- `FfiecBulkCollector` alege formatul din manifest (`"report": "FR_Y9C"`; implicit Call
  Report, neschimbat). Pentru Y-9C cere sursa `https://www.ffiec.gov/npw/`, separatorul `^`,
  identificatorul `RSSD9001` și refuză orice rând al cărui `RSSD9999` diferă de trimestrul din
  manifest. Valorile rămân cum sunt raportate; conversia unităților aparține mapării.
- `FundamentalDataStore.regulatory()` scrie unitatea sursă din mapare (înainte era fixată
  `pure`, greșit pentru sume).
- Migrația V028 adaugă cele 15 metrici și cele 17 mapări `ffiec-y9c-v1`.
- Teste: parserul (formatul, proveniența, trimestrul greșit, formatul necunoscut) și persistența
  reală (conversia mii USD → USD și procent → fracție, unitățile sursă, disponibilitatea la
  cutoff).

### Constatare: maparea Call Report existentă

Maparea `ffiec-call-v1` (V010) tratează `RCOAP793` și celelalte rapoarte CET1 ca fracții
(multiplicator 1, „Reported ratio as a fraction”). Formularele FFIEC raportează însă rapoartele
în procente. Nu există niciun fapt Call Report încărcat, deci nimic nu e afectat. Corecția ar
trebui făcută printr-o versiune nouă (`ffiec-call-v2`) înainte de orice import Call Report.

### Importul trimestrului 2026-09-30 (2026-11-24)

- Fișierul: `BHCF20260930.ZIP` (SHA-256 `a55f435d…094f`), cu un singur fișier text, extras într-un
  director separat. Originalul rămâne în `local-backups/y9c/`, ignorat de Git.
- Manifestul ([y9c-20260930/manifest.json](y9c-20260930/manifest.json)) leagă cele 19 CIK-uri de
  holdingul de vârf: numele legal NIC (`RSSD9017`) și orașul corespund emitentului SEC.
  Holdingurile intermediare din aceleași grupuri sunt excluse (JPMorgan Chase Holdings LLC, PNC
  Bancorp, Fifth Third Financial Corp., American Express Travel Related Services). La BNY numele
  SEC stocat este greșit (constatarea 5), dar CIK-ul `0001390777` corespunde BNY Mellon.
  `availableAt` = 2026-11-24T14:27:35Z, momentul în care fișierul a fost salvat local.
- O rulare de probă a parserului real (`realBulkFileParsesWithItsReviewedManifest`, activată
  numai cu `FFIEC_DRY_RUN_FILE`) a citit cele 19 rapoarte înainte de orice scriere.
- V028 aplicată, apoi colectorul a rulat o singură dată (`sync-and-exit`), numai cu importul
  FFIEC activ (SEC, prețuri și acțiuni corporative dezactivate pentru această rulare; `.env`
  neschimbat). Rularea `6161f19f-814a-4b71-868f-042365a9d3d0`: COMPLETE, 518/518 acceptate.
- Rezultat ([verification.txt](y9c-20260930/verification.txt)): 231 de fapte `VALID`
  (121 de sume în `USD_THOUSANDS`, 110 rapoarte/buffere în `percent`), 19 entități, 19 legături.
  Rata CET1 raportată este egală, la toate cele 19 bănci, cu capitalul CET1 / activele ponderate
  la risc recalculat din fapte. Asta confirmă conversia unităților și semantica coloanelor.

Observații pentru etapa de model:

- Holdingurile pe abordarea avansată (JPM, BAC, C, WFC, BNY, NTRS, STT) raportează capitalul
  CET1 numai în coloana B (`CET1_CAPITAL_ADVANCED`). Formularul cere asta: rata standardizată
  folosește „item 19, column A or B, as applicable”. Capitalul CET1 = coloana aplicabilă.
- Cerința CET1 = minimul de 4,5% plus bufferul de stres, suprataxa GSIB și bufferul anticiclic
  raportate (item 60). Minimul este o regulă, nu un fapt raportat, și trebuie versionat în model.
- `regulatory()` a scris 19 observații de profil BANK. Cu maparea `sec-sic-profiles-v1` profilul
  rămâne cel din SIC; fără mapare, eticheta publicată devine BANK, fără efect asupra scorului.

### Inputurile BANK și modelul 1.6.0 (2026-11-24, candidat nepublicat)

Deciziile utilizatorului: cohorta BANK = toate băncile eligibile, minimum 10; emitenții BANK = cei
19 (inclusiv AXP și SYF); cerința CET1 = minimul de 4,5% plus bufferele raportate (fără buffere
raportate: 4,5% + 2,5% buffer de conservare); 1.6.0 se lansează ca candidat comparat cu 1.5.0
înaintea oricărei publicări.

- **Maparea `sec-sic-profiles-v2`** (V029): copiază v1, dar SIC 6020–6029, AXP și SYF devin
  `BANK` (profil cu formule). v1 rămâne neschimbată.
- **Interogarea de intrare**: cu o mapare, rândurile BANK primesc blocul `regulatory` (faptele
  Y-9C ale holdingului listat, disponibile la cutoff, prin `regulatory_facts_as_of`). Fără fapte,
  rândul rămâne `MODEL_NOT_SUPPORTED:MISSING_REGULATORY_ANCHOR`. Celelalte rânduri și cererile
  fără mapare produc același document.
- **Pregătirea `canonical-preparation-v5`** (`model/bank.py`) = v4 plus, pentru BANK: capitalul
  CET1 (coloana A, altfel B), activele ponderate la risc standardizate, creditele neperformante,
  restante 90+ și totale, componentele cerinței CET1 cu fereastră de 180 de zile, perimetrul
  `PUBLIC_PARENT` și capitalul propriu comun derivat ca la GENERAL. Trimestrul de reglementare
  urmează data bilanțului SEC. Politica e repetată în manifest și verificată de un test.
- **Modelul 1.6.0** (`flexible_v16`): 1.5.0 plus formulele BANK din contractul 1.2.0 (Value:
  earnings yield, tangible book, net payout; Quality: ROA, CET1/RWA, calitatea creditului).
  Cohorta BANK are minimum 10. Sub cerința CET1, rândul e exclus. Fără ancoră (capital sau
  cerință), banca rămâne numai pe momentum, cu `LIMITATION:PRICE_ONLY_MISSING_BANK_CAPITAL_ANCHOR`.
  Versiunile 1.3–1.5 nu se schimbă (fixture-urile lor trec neschimbate).
- **Certificare**: fixture-ul `fixtures/model-v1.6` (scriptul `build_fixture.py`, din rândurile
  1.5 cu 12 bănci sintetice: 10 scorate în `PROFILE:BANK`, una exclusă sub cerință, una numai pe
  momentum). Freeze-ul înregistrează revizia (`implementation_revision.model_1_6_0`), cu freeze-ul
  anterior și versiunile vechi în `fixtures/model-v1.6-freeze-archive`.
- **Teste**: `test_bank_model.py` (pregătirea, politica, fixture-ul și comparația cu 1.5 pe
  aceleași rânduri) și testul SQL cu bază reală pentru maparea v2 și blocul de reglementare.

**Comparația pe date reale nu se poate face încă.** În baza locală, prețurile ajung la sesiunea
2026-10-30, iar rapoartele SEC ale băncilor la trimestrul 2026-06-30 (ultima colectare SEC:
2026-10-24). Datele Y-9C sunt pentru 2026-09-30 și disponibile din 2026-11-24. O cerere cu
cutoff după 2026-11-24 are nevoie de prețuri pentru ultima sesiune, iar motorul cere ca bilanțul
de reglementare să fie în același trimestru cu cel SEC. Fără o colectare nouă (prețuri recente
și rapoartele 10-Q pentru T3), 1.6.0 ar lăsa toate băncile numai pe momentum.

**Colectarea și prima încercare de comparație (2026-11-24, după-amiaza).**

- Colectarea completă (`sync-and-exit`, SEC și prețuri brute și ajustate pentru 27.10–23.11) a
  eșuat întâi din lipsă de memorie (`Java heap space` la serializarea unui răspuns SEC; heap-ul
  local e limitat la 384 MB în `docker-compose.local.yml`). Cu `-Xmx2g`, numai pentru acea
  rulare: SEC `COMPLETE` 518/518, inclusiv 10-Q pe T3 pentru majoritatea băncilor. Prețurile pe
  20 de sesiuni au câte 1–2 elemente `MISSING_SESSION`: WBD (delistat la 06.10) și KVUE (fără bare
  de la 02.11; probabil delistată, neverificat, universul de referință nu reflectă încă asta).
- Comparația (tranzacție anulată, `compare_v16.py`) a arătat 0 eligibili atât în 1.5.0, cât și
  în 1.6.0: istoricul ajustat trebuie să aibă vintage-ul datei cutoff-ului (252 de sesiuni), iar
  colectarea a adus doar sesiunile noi. A arătat și două defecte în implementarea 1.6, corectate:
  - băncile mapate pe BANK primeau statutul observației de raport scrise de colector cu regula
    SIC veche (FINANCIAL, nesuportat). Acum statutul vine din existența ancorei; se păstrează doar
    `NO_MAPPED_FACTS`. Testul SQL acoperă cazul real;
  - regula 1.2 excludea banca (`NON_POSITIVE_TANGIBLE_COMMON_EQUITY`) și când capitalul tangibil
    **lipsea** (JPM fără fapt de acțiuni preferențiale; intangibile neunice la JPM și WFC). În 1.6,
    lipsa dezactivează doar `tangible_book`; o valoare calculată ≤ 0 exclude în continuare.
    Regula e în manifest (`bank_policy.missing_tangible_equity`) și în fixture.
- Citigroup nu are fapte mapate în rapoartele din 2026 (ultimul bilanț utilizabil: 2025-12-31),
  deci rămâne fără scor contabil până la o corecție de mapare SEC.
- Reîncărcarea istoricului ajustat (mod `backfill`, 14.11.2025–23.11.2026, numai seria ajustată)
  a fost oprită de sesiune pentru că sistemul rămăsese aproape fără memorie; containerul a fost
  oprit, rulările planificate (257) sunt reluabile.

Publicarea 1.6.0 mai cere: înregistrarea versiunii de model în `research.model_versions`,
acceptarea ei în `publish.py` și alegerea pregătirii v5 pentru ea. Acestea se fac după comparație.

### Ce rămâne (reluare din 2026-11-25)

1. ~~Făcut la 2026-11-26, vezi secțiunea următoare.~~ Reîncărcarea istoricului ajustat cu vintage-ul zilei (mod `backfill`, numai seria ajustată,
   sfârșit = ultima sesiune închisă), cu heap ~1 GB, apoi comparația 1.5.0 vs 1.6.0 cu
   [compare_v16.py](compare_v16.py) (tranzacție anulată; aplică V029 numai în tranzacție),
   cu un cutoff după reîncărcare și înainte de închiderea pieței din acea zi.
2. Dacă rezultatul e acceptat: activarea publicării 1.6.0.
3. Trimestrele următoare: același import, cu un fișier și un manifest nou pe trimestru.

Notă: `regulatory()` scrie și o observație de profil BANK (`MODEL_NOT_SUPPORTED`). Cu maparea
`sec-sic-profiles-v1` profilul rămâne cel din SIC; fără mapare, eticheta publicată devine BANK.
Scorul nu se schimbă, pentru că ambele profiluri primesc numai momentum.

### Comparația 1.5.0 vs 1.6.0 pe date reale (2026-11-26)

**Colectare.** Istoricul ajustat cu vintage 2026-11-26 (mod `backfill`, 18.11.2025–25.11.2026,
257 de sesiuni, univers la 2026-11-25, numai seria ajustată; logurile în `local-backups/`):
132.797 itemi COMPLETE și 329 de absențe explicite `MISSING_SESSION`, fără erori terminale.
Absențele: FDXF și HONA înainte de listare, WBD după 06.10, KVUE de la 02.11. Prima pornire a fost
oprită de sesiune din lipsă de memorie și reluată pe aceleași rulări. Prețurile brute și acțiunile
corporative pentru 24–25.11 s-au colectat separat (516/518 pe sesiune; lipsesc WBD și KVUE).
Colectarea acțiunilor corporative a lăsat 69 de itemi `STAGED` pe fiecare zi, iar colectorul a rămas
în bucla de reconciliere. Am oprit colectorul. Aceeași stare există pe rularea de acțiuni corporative
din 2026-09-26 (448/518), deci nu e un defect nou; rămâne de investigat separat.

**Rulare.** [compare_v16.py](compare_v16.py) (tranzacție anulată), cutoff `2026-11-26T10:16:23Z`,
data scorului 2026-11-25, acoperire `CURRENT_COLLECTION_OUTCOMES_V1`. Rezultatul complet:
[comparison-20261126.json](comparison-20261126.json). Scriptul a fost corectat: pregătirea
trebuie recitită ca JSON, ca în `publish.py`. Altfel prețurile rămâneau `Decimal` și erau tratate
ca lipsă (prima rulare dădea 0 eligibili).

| | 1.5.0 | 1.6.0 |
|---|---|---|
| Eligibili / excluși | 513 / 5 | 513 / 5 |
| Profiluri | FINANCIAL 48 | BANK 19, FINANCIAL 29 |
| Non-bancari eligibili în ambele | 494 | compozit identic la toți 494, Spearman 1,0 |
| Deplasarea rangului non-bancar | — | mediană 2, maximum 3 (doar din reinserția băncilor) |

Toate cele 19 bănci sunt eligibile, cu statusul `PARTIAL`. CET1/RWA, ROA și calitatea creditului
sunt calculate pentru toate. Excepțiile: lipsește ROA la TFC și PNC, iar C are numai momentum,
pentru că ultimul bilanț SEC utilizabil e din 2025-12-31. Ranguri 1.5 → 1.6: SYF 400 → 16, COF 427 → 144,
BAC 420 → 203, WFC 424 → 269, STT 35 → 250, BNY 64 → 374, FITB 136 → 490.

**Limitări de date care afectează familia Value a băncilor:**

- `net_payout` nu se calculează la nicio bancă: `STOCK_ISSUANCE_TTM` lipsește la toate 19
  (`NO_SELECTED_CANONICAL_FACT`), iar lipsa nu e tratată ca zero. La 8 bănci lipsesc și dividendele
  comune sau răscumpărările TTM.
- `tangible_book` lipsește la 14 bănci: `INTANGIBLES` e absent sau neunic (`NO_UNIQUE_COMPARABLE_BALANCE`
  la JPM, WFC, CFG, RF, AXP), iar `COMMON_EQUITY` lipsește la JPM, BAC, USB, NTRS, STT, TFC, RF.
  La celelalte 5 bănci, cohorta nu atinge minimul de 10, deci `NO_COMPATIBLE_COHORT`.
- Ca urmare, Value pentru bănci se bazează efectiv doar pe earnings yield.
- AXP are ROA tăiat la limita +3 (emitent de carduri în cohorta BANK).

Aceste lipsuri vin din maparea SEC (`sec-us-gaap-v2`) și din regula „lipsa nu e zero”.
Corectarea cere o mapare nouă sau o decizie de formulă, deci o versiune nouă.

### Maparea SEC v3 și regula emisiunii (2026-11-26, implementat, încă nerulat pe date)

Decizia utilizatorului (2026-11-26): întâi corectăm maparea SEC, apoi refacem comparația. Lipsa
emisiunii de acțiuni la bănci se tratează ca zero printr-o regulă explicită; dividendele declarate
servesc drept rezervă. Rulările grele (recolectarea SEC și istoricul ajustat) se fac în altă zi.

**Inventar** ([bank-value-inventory.sql](bank-value-inventory.sql), numai citire, pe cel mai recent
răspuns SEC stocat; rezultat: [bank-value-inventory.psv](bank-value-inventory.psv)). Conceptele cu
valoare la 2026-09-30 în 10-Q, pe cele 18 bănci cu raport T3 (C nu are fapte în 2026):

| Metrică | v2 (prioritatea 1) | Alternative găsite | Bănci acoperite în plus |
|---|---|---|---|
| `PREFERRED_EQUITY` | `PreferredStockValue` (11) | `PreferredStockValueOutstanding` (HBAN, RF, WFC), `PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount` (COF, JPM, TFC, USB) | JPM, TFC, USB, RF primesc capitalul comun (capital total minus preferențiale). BAC, NTRS, STT nu au niciun concept de preferențiale la T3, deci rămân fără. |
| `INTANGIBLES` | `FiniteLivedIntangibleAssetsNet` (7) | `IntangibleAssetsNetExcludingGoodwill` (7, totalul fără goodwill) | AXP, BAC, BNY, KEY, RF, USB; totalul e deducerea corectă pentru capitalul tangibil. JPM nu raportează niciunul. |
| `STOCK_ISSUANCE` | `ProceedsFromStockIssuance` (0) | `ProceedsFromIssuanceOfCommonStock` (AXP, BNY, COF, KEY, USB) | 5. Celelalte 13 nu au o linie de emisiune comună. |
| `COMMON_DIVIDENDS` | `PaymentsOfDividendsCommonStock` (11) | `DividendsCommonStockCash` (declarate) | AXP, BAC, FITB, KEY, STT. JPM și BNY au doar `PaymentsOfDividends`, care include preferențialele, deci nu îl folosim. |

**Implementare.**

- **V030** — maparea `sec-us-gaap-v3`, adică v2 plus cele cinci concepte. Totalul imobilizărilor
  necorporale și emisiunea comună trec pe prioritatea 1. v1 și v2 rămân neschimbate.
- **Colector** — acceptă v3 (`FilingFacts.SEC_MAPPINGS`) și o parsează ca v2: parserul
  `sec-companyfacts-v2`, cu reconcilierea capitalului comun.
- **Pregătirea v5** — la o bancă se ia `STOCK_ISSUANCE_TTM` = 0 dacă sunt îndeplinite toate condițiile:
  - cererea folosește o mapare din `bank_policy.issuance_mappings`, adică `sec-us-gaap-v3`;
  - dividendele și răscumpărările TTM există la data bilanțului;
  - niciun fapt `STOCK_ISSUANCE` cunoscut la cutoff nu are perioada încheiată în ultimele 380 de zile.

  Proveniența păstrează sursele dividendelor și răscumpărărilor și derivarea
  `ASSUMED_ZERO_NO_COMMON_ISSUANCE_REPORTED_V1`. Restricția la v3 contează: pe datele v2, COF și USB
  ar fi primit zero, deși raportează emisiuni sub conceptul nemapat în v2.
- **Modelul 1.6.0** (tot nepublicat) adaugă `LIMITATION:ASSUMED_ZERO_STOCK_ISSUANCE`. Manifestul are
  `bank_policy.missing_stock_issuance`, `issuance_mappings`, `assumed_zero_issuance` și `sec_mapping`.
- **Fixture și freeze** — banca 8 din fixture acoperă regula. La non-bancari se schimbă doar rangul și
  percentila, pentru că se mută banca. Freeze-ul are revizia `model_1_6_0_bank_value`, iar freeze-ul
  anterior e arhivat în `model-v1.6-freeze-archive/freeze-before-bank-value.json`.
- [compare_v16.py](compare_v16.py) primește maparea SEC a lui 1.6.0 ca al patrulea argument.

**Verificat.** Comparația pe v2 cu același cutoff iese identică cu
[comparison-20261126.json](comparison-20261126.json); doar UUID-ul maparii V029, regenerat în
tranzacția anulată, diferă. Teste: Python 277 (inclusiv cele cu DB), migrații 20, colector și
contract 107, ruff.

**Pașii rămași (altă zi):**

1. Backup verificat, apoi aplicarea V030 pe baza locală.
2. Colectarea SEC cu `SEC_MAPPING_VERSION=sec-us-gaap-v3` (518 emitenți, configurație nouă de job;
   heap ~1–2 GB, cu alte aplicații închise).
3. În aceeași zi din New York: istoricul ajustat cu vintage-ul zilei și prețurile brute ale ultimelor
   sesiuni, apoi `compare_v16.py <repo> <out> <cutoff> sec-us-gaap-v3`.
4. Prezentarea comparației; publicarea 1.6.0 numai după acceptare. La publicare, cererea 1.6.0 trebuie
   să folosească `sec-us-gaap-v3`.

**Progres 2026-12-02.** Pașii 1 și 2 sunt făcuți. Backupul verificat este în `local-backups/p3-v030-20261202/`,
iar V029 și V030 sunt aplicate. Colectarea SEC pe v3 are rularea `faa6c3ae-def2-43b9-b67a-0f88dc303deb`,
COMPLETE 518/518. Pentru pasul 3 s-au colectat prețurile brute ale sesiunilor 27.11, 30.11 și 01.12,
fără acțiuni corporative: câte 516/518 pe sesiune, cu WBD și KVUE `MISSING_SESSION`. Istoricul ajustat
cu vintage 2026-12-02 (21.11.2025–01.12.2026) a fost oprit după aproximativ 101 din 257 de sesiuni,
din lipsă de memorie pe mașină. Rulările rămase `PLANNED` sunt păstrate și nu sunt folosite. Pașii 3–4
se reiau altă zi, cu un vintage nou pe toată fereastra, după închiderea altor aplicații, astfel încât
comparația să ruleze înainte de 21:00 UTC.

**Comparația pe v3 (2026-12-07, [comparison-20261207.json](comparison-20261207.json)).** Pregătirea:
- Prețurile brute pentru 02–04.12, fără acțiuni corporative: 514–515/518 pe sesiune. Pe lângă WBD și
  KVUE, apar `MISSING_SESSION` și pentru AES (02–04.12) și TECH (03–04.12); cauza nu este investigată.
- Istoricul ajustat cu vintage 2026-12-07, pentru 21.11.2025–04.12.2026 și universul din 04.12: 260 de
  sesiuni, 134.340/134.680 de elemente; cele 340 rămase sunt toate `MISSING_SESSION`.
- Pentru memoria mașinii, `shared_buffers` a fost redus temporar la 512 MB, iar cache-ul WSL a fost
  golit periodic. Setarea a revenit apoi la 1911 MB, prin `ALTER SYSTEM RESET`.

Rulare: `compare_v16.py <repo> <out> 2026-12-07T10:41:52+00:00 sec-us-gaap-v3`, cu scoreDate 2026-12-04.
1.5.0 folosește `sec-us-gaap-v2`, iar 1.6.0 folosește `sec-us-gaap-v3`.

| | 26.11 (v2/v2) | 07.12 (v2/v3) |
|---|---|---|
| Bănci COMPLETE / PARTIAL | 0 / 19 | 6 / 13 |
| `tangible_book` calculat (din 19) | 0 | 10 |
| `net_payout` calculat (din 19) | 0 | 13 |
| `earnings_yield` / `cet1` / `credit_quality` | 18 / 18 / 18 | 18 / 18 / 18 |
| `ASSUMED_ZERO_STOCK_ISSUANCE` | — | 10 |
| Non-bănci: compozit identic | 494/494 | 235/492 |
| Non-bănci: Spearman pe ranguri / deplasare maximă | 1,0 / 3 | 0,998 / 131 |
| Bănci în top 20 pentru 1.6 | SYF (16) | niciuna; SYF 38 |

Componenta Value a băncilor nu mai înseamnă doar earnings yield: valoarea contabilă tangibilă și
payout-ul net intră la majoritatea băncilor. Au rămas 8 bănci fără capital comun tangibil
(`MISSING_TANGIBLE_COMMON_EQUITY`) și 5 fără payout.

**Problemă deschisă: v3 schimbă și non-băncile.** Conceptele noi din V030 se aplică tuturor emitenților,
nu doar profilului BANK: `ProceedsFromIssuanceOfCommonStock` are acum prioritatea 1 pentru
`STOCK_ISSUANCE`, iar `DividendsCommonStockCash` devine fallback pentru dividende. Se schimbă și
`INTANGIBLES` și `PREFERRED_EQUITY`. În plus, colectarea v3 din 02.12 este mai nouă decât datele v2.

**Control: 1.5.0 și 1.6.0, ambele pe v3 (2026-12-07, [comparison-20261207-v3v3.json](comparison-20261207-v3v3.json)).**
Rularea a folosit același cutoff (10:41:52Z) și al cincilea argument nou al `compare_v16.py`
(`sec-us-gaap-v3`). Toate cele 492 de non-bănci au compozitul identic, cu Spearman 1,0 și deplasare
maximă de 5 ranguri. Deplasarea vine din reinserarea băncilor în ordine, la fel ca pe 26.11. Băncile
au aceleași rezultate ca în rularea v2/v3. Concluzie: profilurile v2 și pregătirea v5, adică modelul
1.6.0, nu modifică non-băncile. Diferența de la non-bănci vine numai din trecerea datelor SEC de la v2
la v3: conceptele noi din V030 și colectarea mai nouă din 02.12. Rularea nu separă cele două surse. La
publicarea 1.6.0 pe v3, scorurile non-băncilor se schimbă față de o publicație 1.5.0 pe v2, deci trebuie
decis dacă v3 se acceptă pentru toți emitenții sau dacă se face o mapare limitată la bănci.

**Non-băncile mutate de v3 (2026-12-07, [nonbank_v2_v3.py](nonbank_v2_v3.py),
[rezultat](nonbank-v2-v3-20261207.json)).** Rularea compară 1.5.0 pe v2 cu 1.5.0 pe v3, cu același
cutoff. Din 492 de non-bănci, 257 își schimbă compozitul:
- 160 se schimbă numai prin conceptele noi din V030;
- 19 au schimbări mixte;
- 1 are numai alte inputuri schimbate;
- 77 nu au niciun input schimbat și se mută doar prin renormalizarea cohortei.

Separarea efectelor:
- **Maparea.** `INTANGIBLES` se schimbă la 135 de emitenți, dintre care 87 nu aveau valoare înainte. v2 lua
  numai intangibilele cu viață finită. v3 ia totalul fără goodwill, deci include mărcile cu viață
  nedefinită. Exemple: STZ ×192, MNST ×30, GIS ×28, MDLZ ×21, KHC ×10. Pentru capitalul tangibil este o
  corectură.
- **Dividendele.** `COMMON_DIVIDENDS_TTM` apare la 19 emitenți prin fallback-ul `DividendsCommonStockCash`,
  adică dividende declarate. Exemple: ABBV 12,3 mld, JNJ 12,7 mld, PFE 9,8 mld, CSCO 6,6 mld USD.
- **Acțiunile preferențiale.** Prin fallback-urile `PREFERRED_EQUITY`, `COMMON_EQUITY` devine calculabil la
  8 emitenți: HSIC, EIX, NVDA, DXCM, LOW, HPE, GDDY, FICO. EIX scade de la 1645 la 83 mil. USD în filinguri.
- **Prospețimea datelor.** 13 emitenți au o perioadă SEC mai nouă în colectarea din 02.12, de exemplu LOW,
  MRVL, NTAP, COR, TGT și BDX.

Cele două probleme găsite au fost rezolvate pe 07.12:
1. **Emisiunea negativă.** `ProceedsFromIssuanceOfCommonStock` este negativ la TRMB (TTM −16,2 mil.) și COP
   (−83 mil.), pentru că emitenții raportează net de taxele reținute la decontarea pe acțiuni. O valoare
   negativă ar crește artificial payout-ul net. Decizia utilizatorului din 07.12 este plafonarea la zero.
   Detaliile sunt în secțiunea următoare.
2. **NVDA, verificat.** `DividendsCommonStockCash` are 6047 mil. în trimestrul 27.04–26.07.2026, față de
   ~243 mil. înainte. Valoarea este reală. Același 10-Q (0001045810-26-000075, depus pe 26.08.2026) are
   `CommonStockDividendsPerShareDeclared`: 0,25 USD față de 0,01 USD, iar `PaymentsOfDividends` este
   6290 mil. pe semestru. NVDA și-a mărit dividendul, iar fallback-ul raportează corect.

**Regula emisiunii negative (2026-12-07, implementată).** Pregătirea v5, folosită numai de candidatul
1.6.0, aplică regula la orice profil:
- un `STOCK_ISSUANCE_TTM` raportat negativ devine 0, cu derivarea
  `NEGATIVE_REPORTED_ISSUANCE_FLOORED_AT_ZERO_V1`;
- valoarea raportată rămâne în provenance, ca `reported_value`;
- modelul 1.6.0 adaugă `LIMITATION:NEGATIVE_STOCK_ISSUANCE_FLOORED` numai pe profilurile a căror familie
  Value folosește `net_payout`. Astăzi este doar BANK; la GENERAL emisiunea nu intră în formule.

Manifestul 1.6.0 are `bank_policy.negative_stock_issuance` și `floored_negative_issuance`. Banca 7 din
fixture acoperă regula, iar compozitele GENERAL rămân neschimbate. Freeze-ul are revizia
`model_1_6_0_negative_issuance`; cel anterior este în
`model-v1.6-freeze-archive/freeze-before-negative-issuance.json`. Pregătirea v4 și modelele 1.3.0–1.5.0
nu se schimbă.

Teste: Python 278, inclusiv cele pe DB, și ruff. Pe datele reale (cutoff 10:41:52Z) comparația este
identică cu `comparison-20261207.json`: nicio bancă nu are emisiune negativă, deci regula este acum
o protecție.

**Publicarea 1.6.0 (2026-12-07).** Utilizatorul a acceptat comparația, iar publicarea a fost conectată:
- **Codul:** V031 înregistrează modelul și îl adaugă în setul flexibil din `guard_scoring_run`.
  `publish.py` citește pregătirea din manifest și cere `sec-us-gaap-v3` plus `sec-sic-profiles-v2`.
  Reproducerea folosește `preprocessingVersion` din cererea stocată. UI-ul afișează profilul BANK și
  metricile bancare.
- **Aplicarea:** după backupul verificat `local-backups/p3-v031-20261207/` (3,68 GB, SHA-256 OK,
  `pg_restore --list`), V031 a fost aplicată local la 12:57Z.
- **Prima publicație 1.6.0:** rularea `950bea6b-b794-410c-bb66-d2c19e2e3db7`, cu scoreDate 2026-12-04 și
  același cutoff ca în comparație (10:41:52Z). Execuția este la 14:30Z; pregătirea este v5, maparea SEC
  v3 și implementarea `python-flexible-1.6.0`. Sunt 511 eligibile și 7 excluse, iar toate cele 19 bănci
  sunt eligibile.
- **Verificare:** `reproduce` reconstruiește documentul de input identic (SHA `fde38877…`, 136 MB).
  `compare` rescorează și obține toate tabelele identice (518 scoruri, 3098 factori, 1529 excluderi).
  Rangurile băncilor coincid cu `comparison-20261207.json`.

Reproducerea nu demonstrează performanța predictivă: acceptarea istorică rămâne `NOT_EVALUATED`.

### Validarea băncilor pe date reale (2026-12-07)

[`validate_banks.py`](validate_banks.py) verifică, numai prin citire, toate cele 19 bănci ale
publicației `950bea6b` ([rezultat](bank-validation-20261207.json)):

```powershell
.esearch-engine\.venv\Scripts\python.exe -I Documentation/evidence/p3/validate_banks.py . Documentation/evidence/p3/bank-validation-20261207.json 950bea6b-b794-410c-bb66-d2c19e2e3db7
```

| Verificare | Rezultat |
|---|---|
| Fiecare metrică publicată, recalculată din inputurile stocate cu formulele manifestului 1.6.0 | 93/93 |
| Inputuri SEC: fiecare fapt găsit în artefactul `companyfacts` brut (concept, perioadă, valoare, accesiune) | 135/135 |
| Inputuri SEC: TTM-uri și capitalul comun reconstruite cu aritmetică independentă; emisiunea 0 verificată ca absentă în datele brute | 135/135 |
| Inputuri FR Y-9C egale cu faptele din `fundamentals.regulatory_facts` | 90/90 |

Metricile lipsă (19 bănci × 6 = 114 posibile, 93 publicate) au cauze identificate în datele sursă,
nu în formule:
- **C:** are numai momentum. `companyfacts` SEC nu conține fapte după 10-K-ul din 2025-12-31, deși
  10-Q-urile din 2026 există; perioada SEC nu se potrivește cu Y-9C din 2026-09-30, deci blocul de
  reglementare nu se folosește.
- **Intangibile** (JPM, WFC, CFG, AXP; AXP și goodwill): concepte raportate numai în 10-K, fără un sold
  comparabil la 2026-09-30 (`NO_UNIQUE_COMPARABLE_BALANCE`). PNC raportează numai impozitul amânat.
- **Capital comun** (BAC, STT, NTRS): niciun fapt selectat la data bilanțului.
- **Venit net TTM** (PNC, TFC): PNC fără combinație compatibilă de perioade; TFC raportează numai
  `ProfitLoss`.
- **Payout net:** JPM raportează doar dividendele totale (`PaymentsOfDividends`) și pe cele preferențiale;
  BNY, STT și KEY nu au combinații TTM compatibile; HBAN are emisiuni raportate fără TTM.

Candidați pentru o mapare SEC viitoare, fiecare cu versiune nouă și comparație: dividende comune =
totale − preferențiale (JPM), `ProfitLoss` pentru venitul net (TFC), capitalul comun la BAC/STT/NTRS.
Lipsa faptelor 2026 la C este a sursei SEC.

### Inventarul pentru maparea v4 (2026-12-07, numai citire)

Uneltele [`v4-inventory/sec_concepts.py`](v4-inventory/sec_concepts.py) (fapte SEC brute pe concept) și
[`v4-inventory/y9c_items.py`](v4-inventory/y9c_items.py) (coloane din fișierul BHCF 2026-09-30 păstrat)
au verificat fiecare lipsă rămasă.

**Ce rezolvă doar o mapare SEC nouă** (rânduri noi în `source_metric_mappings`):
- **CFG:** `OtherIntangibleAssetsNet` este raportat trimestrial (100M la 30.09), iar la 31.12.2025 este egal
  cu `FiniteLivedIntangibleAssetsNet` (115M). Rezolvă `tangible_book`.
- **KEY:** nu raportează `PaymentsForRepurchaseOfCommonStock`. `TreasuryStockValueAcquiredCostMethod` din
  situația capitalurilor (1047M în 9 luni) dă TTM-ul răscumpărărilor. Conceptul poate include acțiunile
  reținute pentru taxe.
- **STT:** `DividendsCommonStock` are perioadele cumulate lipsă pentru `DividendsCommonStockCash`.
  Valorile coincid pe trimestre.

**Ce nu rezolvă o mapare SEC:**
- **Derivări** (cer pregătire nouă): dividendele comune ale JPM și BNY = totale − preferențiale (cash plătit
  amestecat cu declarat). Venitul net al PNC și TFC = `ProfitLoss` − interesul minoritar; la TFC interesul
  minoritar nu mai este raportat în 2026.
- **Lipsuri ale sursei SEC:** C (fără fapte 2026), capitalul preferențial la BAC, STT și NTRS (lipsește din
  10-Q, deci capitalul comun nu se poate deriva), intangibilele JPM, WFC și AXP (numai în 10-K), răscumpărările
  HBAN pe 2025.
- **Concept înșelător:** la STT și HBAN, `StockIssuedDuringPeriodValueNewIssues` este emisiunea de acțiuni
  **preferențiale** (STT: 743M în 2025 și 496M în T3 2026, egal cu `ProceedsFromIssuanceOfPreferredStock`).
  Nu trebuie mapat ca emisiune comună.

**Alternativa FR Y-9C.** Fișierul BHCF păstrat are, pentru toate cele 19 holdinguri (inclusiv C), capitalul
total, preferențialele perpetue, goodwill-ul, activele totale, venitul net și mișcările de capital (HI-A).
Valorile se potrivesc cu SEC acolo unde SEC există: BAC capital 296.749M; JPM capital comun 372.368 − 21.040
= 351.328M, ca derivarea SEC; JPM goodwill 52.717M; TFC venit 9 luni 3.833M = `ProfitLoss`; PNC 5.881M;
JPM dividende preferențiale 889M; răscumpărările JPM 16.212M față de 16.222M în SEC.
Semnificația codurilor HI-A și a intangibilelor (`BHCK3163`, `BHCKJF76`, `BHCK3283`, `BHCK4340`,
`BHCK4460`, `BHCK4598`, `BHCK4783`, `BHCK3579`) trebuie verificată în formularul oficial înainte de folosire.
Veniturile și mișcările sunt cumulate de la începutul anului, deci TTM-ul și media activelor cer și
fișierele Y-9C pentru 2025-09-30 și 2025-12-31. Ar fi o schimbare de definiție pentru Value-ul băncilor
(declarat în locul cash-ului plătit), deci o versiune nouă de model.

### Băncile pe FR Y-9C: maparea v2, pregătirea v6 și candidatul 1.7.0 (2026-12-07)

Decizia utilizatorului: varianta Y-9C în locul unei mapări SEC v4.

**Verificarea codurilor.** Formularul oficial FR Y-9C (OMB 7100-0128, valabil până la 31.12.2028),
descărcat de pe federalreserve.gov la 2026-12-07, și instrucțiunile lui confirmă:

| Cod | Element | Tip |
|---|---|---|
| `BHCK2170` | HC 12, active totale | sold |
| `BHCK3283` | HC 23, acțiuni preferențiale perpetue | sold |
| `BHCK3210` | HC 27.a, capitalul holdingului (fără interese minoritare, 27.b `BHCK3000`) | sold |
| `BHCK3163` | HC-M 12.b, goodwill | sold |
| `BHCKJF76` | HC-M 12.c, celelalte intangibile (fără drepturile de administrare ipotecară, 12.a) | sold |
| `BHCK4340` | HI-A 4 = HI 14, venit net atribuibil holdingului | cumulat de la începutul anului |
| `BHCK4598` | HI-A 10, dividende declarate pe acțiunile preferențiale | cumulat de la începutul anului |
| `BHCK4460` | HI-A 11, dividende declarate pe acțiunile comune | cumulat de la începutul anului |

Instrucțiunile HI-A: sumele „should represent net aggregate changes for the calendar year-to-date”.
HI-A 8 (`BHCK4783`, achiziții de acțiuni de trezorerie) cuprinde numai acțiunile răscumpărate fără
anulare. Anulările intră la 6.b (`BHCK3580`), compensate cu compensațiile în acțiuni. Pe 2026-09-30,
BAC, FITB, RF, AXP și TFC raportează 0 la HI-A 8, iar HBAN 14M față de 409M în SEC. De aceea
răscumpărările și emisiunea rămân din SEC.

**Implementare.**
- **V032:** maparea `ffiec-y9c-v2` = v1 plus cele 8 coduri, cu funcția
  `regulatory_facts_as_of(issuer, cutoff, mapping)`.
- **Colector:** importul v2 se alege cu `"mappingVersion"` în manifest. Pierderile, adică valorile
  negative la metricile de durată, sunt valide.
- **Pregătirea v6:** rândul BANK primește data ultimului raport Y-9C. Valorile pe 12 luni se calculează
  ca sumă cumulată + anul precedent − suma cumulată de anul trecut. Răscumpărările și emisiunea SEC se
  recalculează la data Y-9C.
- **Modelul 1.7.0:** scorează ca 1.6.0. Fixture-ul conține rândurile pregătite 1.6.0, iar freeze-ul are
  revizia `model_1_7_0`.
- **Teste:** `tests/test_bank_v6.py`, testul de integrare pe mapare (Python) și testele colectorului
  și migrărilor (Java).

**Date.** Trimestrul 2026-09-30 se reimportă cu manifestul v2, din același fișier. Calculul pe 12 luni
și media activelor cer și trimestrele 2025-09-30 și 2025-12-31, care se descarcă manual de pe NIC,
pentru că FFIEC refuză descărcarea automată (403).

**Aplicare locală (2026-12-07).**
- Backup verificat: `local-backups/p3-v032-20261207/` (3,70 GB, SHA-256 OK).
- V032 a fost aplicată cu Flyway.
- Importul v2 al trimestrului 2026-09-30, rularea `bde0cfe6-1844-4ad9-a9fd-1b6bf4142ab4`: COMPLETE,
  518/518. A adăugat 152 de fapte `VALID` (8 elemente × 19 bănci). Faptele v1 au rămas 231.
  JPM are capitalul holdingului 372,368 mld. USD, aceeași valoare ca înainte.

**Comparația de probă (cutoff 2026-12-07T14:18Z, numai trimestrul curent).**
- La toate cele 19 bănci, rândul 1.7.0 are data 2026-09-30. C nu mai rămâne la 2025-12-31.
- Soldurile vin din Y-9C. La JPM, capitalul comun este 351,328 mld. USD, ca în 1.6, iar intangibilele
  (2,378 mld.) apar acum.
- Toate metricile băncilor sunt `STALE_FILING`, din cauza modului de datare. Rândul v6 are data
  disponibilității raportului Y-9C, iar importul v2 a avut loc azi, după sesiunea scorată
  (2026-12-04). Motorul consideră vechime invalidă orice dată ulterioară sesiunii; regula există din
  1.6 și se aplică la fel rapoartelor SEC. Timestampurile nu se modifică.
- Consecință: comparația validă se rulează la prima sesiune încheiată după toate importurile Y-9C.
- Celelalte 492 de rânduri eligibile au compozitul identic. Rangurile se mută cu cel mult 5 locuri,
  pentru că băncile ies din clasament.

**Importul trimestrelor 2025-09-30 și 2025-12-31 (2026-12-08).**
- Fișierele `BHCF20250930.ZIP` și `BHCF20251231.ZIP` au fost descărcate manual de utilizator de pe NIC.
  Fiecare a fost extras într-un director separat; originalele rămân în `local-backups/y9c/`, ignorat de
  Git. Formatul este identic cu 2026-09-30 (`^`, CRLF, un rând de antet, 2.224 de coloane unice).
  Fișierul anual are 3.695 de holdinguri, cel din septembrie 454. Toate rândurile au `RSSD9999` egal cu
  trimestrul.
- Manifestele ([y9c-2025-v2](y9c-2025-v2/)) păstrează cele 19 identități ale manifestului 2026-09-30.
  Numele legal (`RSSD9017`) și orașul (`RSSD9130`) au fost reverificate în fiecare fișier: toate 19
  corespund. Toate cele 25 de coduri v2 există. `effectiveFrom` este începutul trimestrului
  (2025-07-01, respectiv 2025-10-01), pentru că funcția as-of cere `effective_from <= period_end`.
  `availableAt` este momentul salvării locale (2026-12-08T08:23Z), fără antedatare.
- Rularea de probă a parserului real (`FFIEC_DRY_RUN_FILE`) a trecut pe ambele fișiere înaintea
  importului.
- Importurile v2 (`sync-and-exit`, numai FFIEC): `0a985333-eef8-45a5-bf9e-ca5196df1607` (2025-09-30) și
  `18475e48-caba-4731-94c0-3dc0eb18b67e` (2025-12-31), ambele COMPLETE, 518/518.
- Rezultat ([verification.txt](y9c-2025-v2/verification.txt)): câte 383 de fapte `VALID` pe trimestru
  pentru 19 entități. Rata CET1 raportată se reconciliază cu capitalul CET1 / activele ponderate la risc
  la 19/19 bănci în fiecare dintre cele trei trimestre. `regulatory_facts_as_of(..., 'ffiec-y9c-v2')`
  întoarce toate cele trei trimestre pentru toate cele 19 bănci. Profitul pe 12 luni recalculat din
  fapte (YTD 2026-09-30 + anul 2025 − YTD 2025-09-30) este plauzibil pentru toate (de exemplu JPM
  65,98 mld. USD).
- Faptele au `available_at` = momentul importului (2026-12-08 ~08:36Z). Prima sesiune XNYS încheiată după
  import este 2026-12-08 (închidere 21:00Z). Comparația 1.6 vs 1.7 se rulează după colectarea prețurilor
  brute și ajustate ale acestei sesiuni, cu un cutoff ulterior.

**Comparația 1.6.0 vs 1.7.0 pe date reale (2026-12-09, [comparison-20261209.json](comparison-20261209.json)).**
Pregătirea:
- Prețurile brute pentru 07–08.12 (mod `backfill`, fără acțiuni corporative, univers după componența
  zilnică): câte 514/518 pe sesiune; lipsesc aceleași 4 instrumente ca la 04.12 (`MISSING_SESSION`).
- Istoricul ajustat cu vintage 2026-12-09, pentru 25.11.2025–08.12.2026 și universul din 08.12: 260 de
  sesiuni, 134.336/134.680 de elemente; cele 344 rămase sunt toate `MISSING_SESSION` (6 instrumente).
  Ieșirea cu codul 1 vine din aceste elemente, nu din erori (0 linii `ERROR` în log).

Rulare: `compare_v17.py <repo> <out> 2026-12-09T10:48:00+00:00`, scoreDate 2026-12-08 (prima sesiune
încheiată după importurile Y-9C). Ambele versiuni folosesc `sec-us-gaap-v3` și `sec-sic-profiles-v2`.

| | 1.6.0 | 1.7.0 |
|---|---|---|
| Eligibili / excluși | 511 / 7 | 511 / 7 |
| Bănci COMPLETE / PARTIAL | 6 / 13 | 16 / 3 |
| `earnings_yield` / `tangible_book` / `net_payout` (din 19) | 18 / 10 / 13 | 18 / 18 / 16 |
| `roa` / `cet1` / `credit_quality` (din 19) | 16 / 18 / 18 | 19 / 19 / 19 |

- Non-băncile: 492/492 cu compozit identic; rangul se mută cu cel mult 4 poziții, numai din cauza
  băncilor care urcă sau coboară.
- Rămân PARTIAL în 1.7.0: KEY și HBAN (`net_payout` lipsă: răscumpărările SEC TTM nu sunt disponibile la
  data Y-9C) și C (Value lipsă din cauza `STALE_SHARES`; în 1.6.0, C nu avea nicio metrică bancară, acum
  are `roa`, `cet1` și `credit_quality` din trimestrul 2026-09-30).
- Pentru băncile deja calculate în 1.6.0, inputurile Y-9C diferă de cele SEC numai prin rotunjire (de
  exemplu KEY: profit TTM 2,1207 vs 2,120 mld. USD), deci metricile rămân practic aceleași.

**Acceptare și publicare 1.7.0 (2026-12-09).** Utilizatorul a acceptat comparația.
- **V033** înregistrează 1.7.0 (manifest `7de357ea…d819`, commit sursă `654e136`, `22e5373` după
  [curățarea istoricului](../p4/README.md#curățarea-depozitului-public-2026-12-10), arborele din
  `freeze.json` revizia `model_1_7_0`) și adaugă modelul în setul flexibil al gărzii de publicare.
  S-a aplicat local după backupul verificat `local-backups/p3-v033-20261209/` (3,84 GB, SHA-256,
  `pg_restore --list` cu 528 de intrări).
- **Teste:** Python 288 (inclusiv DB, cu noul test de publicare 1.7.0 pe pregătirea v6 și refuzul
  cererii fără `ffiec-y9c-v2`), migrații (`:database-migrations:test`), ruff.
- **Publicația** `c8a1f026-5dd1-40ec-b060-76ea434ef115`: scoreDate 2026-12-08, cutoff
  2026-12-09T10:48:00Z, `canonical-preparation-v6`, `regulatoryMapping` `ffiec-y9c-v2`, implementarea
  `python-flexible-1.7.0`; 511 eligibile și 7 excluse.
- **Verificare:** `reproduce` reconstruiește documentul identic (SHA `410a1787…`, 137 MB); `compare`
  obține toate tabelele identice (518 scoruri, 3104 factori, 1519 excluderi, 12.367 de artefacte).
  Rangul și statusul celor 19 bănci coincid cu [comparison-20261209.json](comparison-20261209.json).

## Inventarul REIT pe datele SEC v3 (2026-12-09, numai citire)

[reit-inventory/reit_concepts.py](reit-inventory/reit_concepts.py) citește, pentru cele 28 de rânduri
EQUITY_REIT din publicația 1.7.0 `c8a1f026`, ultimul răspuns SEC companyfacts stocat (colectarea v3
din 02.12). Pentru fiecare componentă a contractului EQUITY_REIT, caută conceptele candidate și
numără emitenții cu valoare la data ultimului raport (soldul `Assets`): un sold la acea dată sau un TTM
construit din fapte (an, YTD + anul precedent − YTD precedent, sau patru trimestre). Rezultat:
[reit-concepts.psv](reit-inventory/reit-concepts.psv) și [reit-issuers.json](reit-inventory/reit-issuers.json).

| Componentă (contract 1.2) | Emitenți din 28 | Lipsesc |
|---|---|---|
| Profit pentru acționarii comuni | 28 | — |
| D&A total (`DepreciationAndAmortization`, `DepreciationDepletionAndAmortization` etc.) | 27 | WELL |
| Câștiguri/pierderi din vânzări de proprietăți | 16 | 12 (absența nu dovedește zero) |
| Deprecieri ale proprietăților (`ImpairmentOfRealEstate`, `AssetImpairmentCharges`) | 11 | 17 (idem) |
| Cheltuiala cu dobânda / dobânda plătită | 24 / 25 | EXR, REG, SBAC, WELL / EQIX, SPG, VTR |
| Datorie / numerar | 28 / 28 | — |
| Dividende declarate (TTM) | 17 | 11 |
| Capex de întreținere, îmbunătățiri pentru chiriași, comisioane (AFFO) | 9 | 19; conceptele amestecă dezvoltarea cu întreținerea |
| Chirie necash (straight-line, leasing sub/peste piață) | 11 | 17 |
| FFO, NOI same-store, grad de ocupare, suprafață | 0 | toate: sunt non-GAAP sau extensii proprii, absente din companyfacts (singurul concept operațional e `NumberOfRealEstateProperties`, 9) |

Concluzii:
- Contractul 1.2 (AFFO, NOI same-store, ocupare, reconcilierea FFO/AFFO) **nu se poate alimenta** din
  SEC XBRL, confirmând inventarul din 24.11.
- Un FFO simplificat (profit comun + D&A total − câștiguri + deprecieri) are bazele la 27/28, dar D&A
  total include și amortizarea non-imobiliară, iar câștigurile și deprecierile lipsesc la mulți emitenți
  fără să se poată distinge zero de neraportat. Ajustările pentru JV și interese minoritare nu se pot
  reconstitui. Ar fi o formulă nouă, de decis, versionat și validat față de FFO-ul raportat.
- **Defect de date găsit:** 9 REIT-uri (BXP, DLR, ESS, FRT, KIM, MAA, PLD, REG, VMRK) au ultimul raport
  stocat la 31.03 sau 30.06, deși au depus 10-Q pentru 30.09. Toate depun rapoarte combinate cu
  parteneriatul operațional. Pentru PLD, verificat pe EDGAR: 10-Q-urile din 29.07 și 28.10 au co-registrant
  Prologis, L.P. (CIK 1045610), iar SEC companyfacts atribuie faptele lor acelui CIK (cu `entityName`
  „Prologis, Inc.”), nu CIK-ului 1045609 pe care îl colectăm. Și în publicația 1.7.0 rândurile acestor
  REIT-uri sunt datate 31.03/30.06. Efectul asupra scorurilor actuale ale REIT-urilor este nul (sunt
  scorate numai pe momentum), dar orice formulă REIT are nevoie întâi de o corectură a colectării. La
  utilități, defectul schimbă și scorurile publicate (secțiunea următoare).

## Rapoartele combinate lipsesc din fluxul SEC din iulie 2026 (2026-12-16)

Găsit la proba [urmăririi lunare P5](../p5/cash-tracking.md). Unele companii depun un singur raport pentru ele și filialele lor.
Până în iunie 2026, SEC companyfacts dădea cifrele acestor rapoarte la compania listată. Din iulie, la multe nu le mai dă:

| Rapoarte 10-K și 10-Q ale membrilor: cu cifre / fără cifre | Ianuarie–iunie 2026 | 1 iulie – 8 decembrie 2026 |
|---|---|---|
| Combinate (mai mulți emitenți în antet) | 82 / 0 | **28 / 53** |
| Ale unui singur emitent | 922 / 3 | 906 / 4 |

Numărat pe fișierele SEC și pe antetele descărcate pentru P4 (companyfacts din 2026-12-11). Pentru PLD, cauza este verificată pe
EDGAR: cifrele apar la CIK-ul celuilalt emitent. Pentru celelalte, este dedusă din numărul de emitenți.

Efectul asupra publicației `c8a1f026` (08.12, 1.7.0):

- **14 utilități sunt clasate numai pe momentum:** AEP, CNP, D, DTE, DUK, ETR, EVRG, EXC, FE, LNT, NEE, PPL, SO și SRE. Ultimele lor
  cifre sunt din aprilie–mai, mai vechi decât limita de 180 de zile. Trei sunt în top 50: EVRG (26), D (34) și ETR (41).
- **Alte 7 companii folosesc încă trimestrul II:** AEE, CEG, CMS, ES, PCG, PEG și WMB. Fără o corectură, PCG și CMS trec de limită la
  publicația din ianuarie, iar celelalte la cea din februarie, dacă le lipsesc și rapoartele anuale.
- **9 REIT-uri:** cele de mai sus, fără efect pe scor.

După o colectare nouă, [stale_facts.py](stale_facts.py) arată dacă lipsa s-a corectat la sursă. Lista lui include și cazuri cu
altă cauză (C și LEN).

## Următorii pași P3 propuși

1. ~~Maparea explicită a profilurilor (P3.2)~~: făcută, vezi mai sus.
2. Stare separată pentru emitenții străini (constatarea 2).
3. Corectarea numelui legal BNY și verificarea simbolurilor VMRK și MRSH.
4. Modelele pentru bănci, asigurători și REIT (P3.3), după maparea explicită.

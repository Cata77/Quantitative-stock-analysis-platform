# Publicarea scorurilor (Python)

Scorurile se calculează și se publică numai din Python
([`quant_research.publication`](../research-engine/src/quant_research/publication)),
prin decizia P2s a utilizatorului din 2026-11-05. Procesul Java `scoring-service` a
fost eliminat la 2026-11-06: livrarea datelor canonice este acum în
[colector](MARKET-DATA-PRODUCER.md#procesarea-canonică-fostul-scoring-service), iar
rolul DB `quant_scoring` a rămas identitatea publicării Python (scrieri în `research`,
citirea inputurilor și revizuirile auditate din `operations.input_reviews`).
Vezi [Research Engine](RESEARCH-ENGINE.md) și [dovezile P2s](evidence/p2s/README.md).
Codul Java eliminat al modelului (1.2–1.5, `CanonicalModelInputs`, `ScoringRunService`,
`MonthEndScoringCoordinator`, testele de paritate) este păstrat în
[arhiva finală](../research-engine/fixtures/model-v1.5-java-final-archive/archive.json).
JAR-ul care a publicat `bead056b` era păstrat local în
`build/p2-psky-20261101/current-3/scoring.jar`; directorul `build/` din rădăcină a fost
șters accidental la 2026-11-06 (vezi [Database Migrations](DATABASE-MIGRATIONS.md#backup-și-restaurare)).
Sursele lui sunt în Git și în arhiva de mai sus.

## Publicarea lunară

Scopul principal al aplicației este un rezultat nou pentru fiecare lună ([ROADMAP, M](ROADMAP.md)).
Comanda `quant_research.publication.monthly` face publicarea unei luni cap-coadă:

```powershell
$env:PYTHONPATH = 'research-engine/src'
# Numai citire: ultima sesiune a lunii, fereastra, termenul și starea datelor.
.\research-engine\.venv\Scripts\python.exe -m quant_research.publication.monthly plan --month 2026-12
# Comenzile colectorului și ferestrele, fără a rula nimic.
.\research-engine\.venv\Scripts\python.exe -m quant_research.publication.monthly run --month 2026-12 --dry-run
# Toți pașii: universe, identity, sec, raw, adjusted, publish, verify (sau un subset cu --steps).
.\research-engine\.venv\Scripts\python.exe -m quant_research.publication.monthly run --month 2026-12
```

- **Politica:** instantaneu curent (`CURRENT_SNAPSHOT_V1`) pe ultima sesiune XNYS a lunii, ca publicația
  din octombrie. Fereastra începe la închiderea acelei sesiuni + 16 minute și se termină la închiderea
  sesiunii următoare. Politica strictă `NEXT_OPEN_MINUS_30M_V1` nu se folosește: cere acoperire zilnică
  completă și ar fi blocată de sesiunile lipsă confirmate de furnizor.
- **Universul (primul pas):** componența S&P 500 și Nasdaq-100 se descarcă în fereastră din sursele
  publice ([`prepare-current-snapshots.py`](../infrastructure/reference-data/prepare-current-snapshots.py))
  și se importă ca instantanee `CURRENT_SNAPSHOT_FORWARD` cu data efectivă = sfârșitul lunii și
  `observed_at` = momentul descărcării (după ultima sursă). Fișierele `sp500-/nasdaq100-<data>.csv` și
  proveniența rămân în `infrastructure/reference-data` (se comit). Manifestul descărcării se păstrează în
  directorul lunii, deci o reluare după un import eșuat importă aceleași fișiere, fără o descărcare nouă;
  dacă instantaneele lunii sunt deja importate, pasul nu face nimic. Rezultatul arată intrările și
  ieșirile față de instantaneul anterior.
- **Sectoarele:** membrii S&P 500 primesc sectorul din sursa S&P (nume GICS publice, nu clasificare
  licențiată). Membrii doar din Nasdaq-100 primesc un sector revizuit manual, după CIK, din
  [`local-sector-reviews.json`](../infrastructure/reference-data/local-sector-reviews.json)
  (`LOCAL_REVIEW:<sector>`). Un membru nou fără revizuire oprește pasul cu `SECTOR_REVIEW_REQUIRED` și
  lista companiilor: se adaugă intrarea după verificarea activității companiei și se rulează din nou.
  Clasificarea importată este versiunea din `SCORING_MODEL_CLASSIFICATION_VERSION`.
- **Identificarea clientului:** descărcările se identifică onest (`QuantPlatform/0.1 ...`); Wikimedia
  blochează User-Agent-urile care imită un browser. SEC cere o identitate cu contact: scriptul folosește
  `SEC_USER_AGENT` din `infrastructure/.env` (comanda lunară îl transmite), altfel copia publică.
- **Continuitatea membrilor noi (pasul `identity`):** importul creează un membru nou ca instrument valid
  de la sfârșitul lunii. Fără corectură, sesiunile anterioare nu au simbol efectiv (colectorul respinge
  barele), acțiunile din raportările SEC de dinainte nu se leagă de instrument, iar o companie listată de
  ani ar fi exclusă pentru istoric insuficient. Regula (decizia utilizatorului, 2026-12-10):
  `validFrom = max(2025-08-01, sesiunea de listare)`. Sesiunea de listare este prima bară Alpaca sub
  maparea simbolului de la sfârșitul lunii, iar 2025-08-01 este începutul validității locale
  (`LOCAL_ALPACA_IDENTITY_REVIEW`). Se extind numai validitatea instrumentului și istoricul simbolurilor
  (sursa `LOCAL_IDENTITY_REVIEW`). Componența rămâne datată la sfârșitul lunii, iar prețurile,
  raportările și timestampurile nu se schimbă. Fiecare instrument nou cere o intrare acceptată în
  [`local-identity-reviews.json`](../infrastructure/reference-data/local-identity-reviews.json), după
  CIK/simbol. Fără ea, pasul se oprește cu `IDENTITY_REVIEW_REQUIRED` și scrie propuneri cu dovezi în
  `identity-proposals.json` din directorul lunii. Pașii `sec`, `raw` și `adjusted` refuză să ruleze cât
  timp un membru nou nu are revizuirea aplicată.
- **Dovezile unei propuneri:** dovezile vin din SEC submissions (tickerele CIK-ului, prima raportare,
  redenumiri, formularele 8-A/10-12B/25) și din Alpaca (prima bară, barele ferestrei sub simbolul mapat și
  sub tickerul literal, acțiunile corporative). Semnalările cer o notă de cel puțin 20 de caractere la
  acceptare: tickerul nu aparține CIK-ului, bare mai vechi decât emitentul (ticker refolosit), istoric
  diferit între simbolul mapat și cel literal, acțiuni care pot schimba identitatea, înregistrări la bursă
  în fereastră, sesiuni lipsă. Nu se semnalează o fuziune în care membrul este cumpărătorul, un spin-off
  pe care îl distribuie și nici spin-off-ul care l-a creat, în ziua listării. La o schimbare de ticker,
  propunerea completează simbolurile anterioare (`priorSymbols`).
- **Revizuirea din timp:** revizuirile se pot face înaintea ferestrei, pe o descărcare de probă într-un
  director temporar:

  ```powershell
  python -I infrastructure/reference-data/prepare-current-snapshots.py --snapshot-date 2026-12-31 --output-dir <temp>
  python -m quant_research.publication.identity propose --snapshot-dir <temp> --snapshot-date 2026-12-31 --output <temp>\identity-proposals.json
  python -m quant_research.publication.identity accept --proposals <temp>\identity-proposals.json --symbols BE,OKTA
  python -m quant_research.publication.identity accept --proposals <temp>\identity-proposals.json --symbols SN --listing-session 2023-07-31 --note "..."
  ```

  La aplicare, pentru o revizuire mai veche decât sfârșitul lunii, pasul recitește acțiunile corporative
  de după fereastra dovezilor și se oprește dacă apare una care poate schimba identitatea. O schimbare de
  ticker schimbă cheia revizuirii, deci cere oricum o revizuire nouă. Aplicarea este o singură
  tranzacție, cu rolul `quant_ingestion`, și se poate relua fără efecte duble. Refuză o revizuire care nu
  se potrivește cu instrumentul importat (CIK, simbol, bursă, tip, clasă) și o extindere care se
  suprapune cu alt ciclu de viață al aceleiași clase sau cu o listare a altui instrument.
- **Limita instantaneului:** este componența observată la descărcare. Între sfârșitul lunii și fereastră
  nu există sesiuni, dar o schimbare anunțată pentru sesiunea următoare poate apărea deja în surse;
  diferențele afișate se verifică înaintea publicării.
- **Pașii de date:** colectarea SEC (`sync-and-exit`, maparea din politica BANK a modelului), prețurile brute pentru
  ultimele 25 de sesiuni (cu componența de la sfârșitul lunii, ca istoricul ajustat: un membru intrat
  atunci are nevoie de fereastra de lichiditate de 20 de sesiuni), istoricul ajustat pentru 260 de sesiuni cu vintage-ul zilei (aproximativ 3 ore),
  publicarea cu modelul cel mai nou suportat (`--model-version` pentru altul) și `reproduce`/`compare`.
  Setările colectorului se dau ca override-uri; `infrastructure/.env` rămâne neschimbat.
- **Reguli:** un pas de colectare eșuează la orice element eșuat diferit de `MISSING_SESSION` sau
  neterminat; rularea lui din nou reia aceleași rulări. Publicarea cere ca istoricul ajustat să fie din
  aceeași zi (ora New York) cu cutoff-ul și refuză după termen. Cutoff-ul se salvează înaintea primei
  scrieri și se reutilizează la reluare.
- **Stare și loguri:** `local-backups/monthly/<YYYY-MM>/` (`state.json`, câte un log pe pas). Pentru alt
  vintage al istoricului ajustat, se șterge `steps.publish` din `state.json` numai dacă runul nu a fost
  încă publicat.
- **După publicare, formula de numerar:** `python -m quant_research.cash_tracking save --month 2026-12` salvează
  clasamentul ei pentru aceleași companii, numai pentru comparație. Este o comandă separată, care doar citește baza, deci nu
  poate opri publicația. Are același termen ([reguli](evidence/p5/cash-tracking.md)).
- **Condiții:** containerul bazei pornit, imaginea colectorului reconstruită după schimbările din
  `market-data-producer`, conexiunea din `QUANT_DB_DSN` sau din `infrastructure/.env`. Pe mașina locală,
  istoricul ajustat se rulează cu alte aplicații închise (limita de memorie). Datele FR Y-9C se importă
  manual, trimestrial (vezi [dovezile P3](evidence/p3/README.md)); `plan` arată ultimul trimestru.

## Randamentul publicațiilor lunare

`quant_research.publication.performance` (numai citire) arată cum s-au comportat clasamentele
publicate. Calculul este funcția `research.monthly_performance()` (V034), aceeași pe care o afișează
pagina **Randament** din UI (`GET /screener/performance/monthly`):

```powershell
$env:PYTHONPATH = 'research-engine/src'
.\research-engine\.venv\Scripts\python.exe -m quant_research.publication.performance --out <raport.json>
```

- **Ce publicații:** pentru fiecare sfârșit de lună, publicația finală (ultimul cutoff) de pe ultima
  sesiune XNYS a lunii.
- **Perioada:** de la închiderea primei sesiuni de după cutoff (când clasamentul putea fi folosit) până la
  închiderea ultimei sesiuni din luna următoare. O lună neterminată apare `PARTIAL`, până la ultima
  sesiune colectată, și nu intră în total.
- **Prețuri:** închideri ajustate pentru splituri și dividende, dintr-un singur vintage: cel mai recent
  care acoperă ambele date.
- **Măsuri:** randamentul egal ponderat al primelor 20%, al ultimelor 20% și al tuturor acțiunilor clasate,
  diferențele dintre ele și IC-ul de rang (corelația Spearman dintre rang și randament); totalul cumulat
  pe lunile complete. Randamentele sunt brute, fără costuri.
- **Limite:** o acțiune fără preț la intrare sau la ieșire (de exemplu una delistată, ca KVUE după 30.10)
  este numărată și scoasă din toate grupele, deci randamentul ei final lipsește. Versiunea modelului
  poate diferi între luni, iar „toate” înseamnă acțiunile clasate în acea publicație (49 la 30.09 pe 1.2.0).
  Câteva luni nu demonstrează calitatea modelului; validarea cere istoricul din P4/P5.

Prima rulare (2026-12-09, vintage 2026-12-09):

| Data scorului | Model | Perioada | Primele 20% | Toate | Ultimele 20% | IC |
|---|---|---|---|---|---|---|
| 2026-09-30 | 1.2.0 | 01.10 → 30.10 | +6,77% | +4,30% | +0,20% | +0,055 |
| 2026-10-30 | 1.5.0 | 02.11 → 30.11 | −2,01% | −1,31% | −0,51% | −0,055 |

Pe 30.10, media celor 514 acțiuni și a grupelor a fost verificată independent în SQL.

## Ciclul unei publicații

Un run trece prin `PENDING → RUNNING → PUBLISHED` sau `FAILED`. Reluările folosesc
inputurile deja capturate. O publicație completă este imuabilă: numărul așteptat
trebuie să fie egal cu eligibili + excluși, cu minimum doi eligibili. Triggerele DB
(V012–V023, V031, V033) verifică lineage-ul, cutoffurile, contribuțiile și certificarea.

```powershell
$env:QUANT_DB_DSN = '<dsn quant_scoring>'   # numai în mediul procesului
.\research-engine\.venv\Scripts\python.exe -m quant_research.publication.cli current --score-date 2026-10-30 --cutoff 2026-11-01T20:00:00Z --raw-dataset <uuid> --adjusted-dataset <uuid> --classification <uuid> --mapping-version sec-us-gaap-v2
```

UUID-urile sunt cele din `infrastructure/.env` (`SCORING_MODEL_RAW_DATASET`,
`SCORING_MODEL_ADJUSTED_DATASET`, `SCORING_MODEL_CLASSIFICATION_VERSION`,
`SCORING_MODEL_MAPPING_VERSION`). Implicit, Python publică modelul **1.5.0**
([politica titlurilor](P2-MODEL-1.5.md)) peste `canonical-preparation-v4`.
Publicațiile 1.2–1.4 rămân reproductibile din documentele stocate
(`quant_research.publication_audit`).

`--model-version 1.6.0` publică modelul P3 cu profilul BANK, ancorat pe capitalul FR Y-9C.
Modelul a fost înregistrat de V031 după acceptarea comparației din 07.12.2026
([dovezi P3](evidence/p3/README.md)).
- **Pregătirea:** se citește din manifest. 1.6.0 folosește `canonical-preparation-v5`; versiunea
  este scrisă în cererea runului (`preprocessingVersion`) și în `preprocessing_version`.
- **Reproducerea:** reconstruiește documentul cu versiunea de pregătire din cererea stocată.
- **Mapările cerute:** `--mapping-version sec-us-gaap-v3` și `--profile-mapping` cu ID-ul versiunii
  `sec-sic-profiles-v2`, ambele fixate în `bank_policy` din manifest. Altă combinație este refuzată
  înainte de înregistrarea runului.
- **Maparea FR Y-9C:** 1.6.0 citește `ffiec-y9c-v1`. Modelul 1.7.0 (înregistrat de V033 după
  acceptarea comparației din 09.12.2026) cere `ffiec-y9c-v2` din `bank_policy.regulatory_mapping` și
  pregătirea `canonical-preparation-v6`. CLI-ul pune maparea în cerere (`regulatoryMapping`), iar o
  cerere cu altă mapare este refuzată. Se publică la fel, cu `--model-version 1.7.0`.
- **Efectul v3:** maparea v3 schimbă și inputurile non-băncilor față de v2, iar analiza arată mai
  ales corecturi. Prin urmare, o publicație 1.6.0 nu se compară direct cu una 1.5.0 pe v2.

```powershell
.\research-engine\.venv\Scripts\python.exe -m quant_research.publication.cli current --score-date <data> --cutoff <instant> --raw-dataset <uuid> --adjusted-dataset <uuid> --classification <uuid> --mapping-version sec-us-gaap-v3 --profile-mapping <uuid sec-sic-profiles-v2> --model-version 1.6.0
```

`--profile-mapping <uuid>` (opțional, P3) alege o versiune din
`reference.profile_mapping_versions` (V027; prima: `sec-sic-profiles-v1`). Profilul contabil
urmează atunci SIC-ul ultimului raport SEC acceptat înainte de cutoff, cu reguli explicite pe
emitent și pe intervale SIC, iar o stare de colectare ulterioară nu îl mai suprascrie. Versiunea
este scrisă în cererea runului (`profileMapping`). Fără argument, regula rămâne cea veche
(ultima observație de profil), iar cererile stocate fără câmp se reproduc identic
([dovezi P3](evidence/p3/README.md)).

`CURRENT_SNAPSHOT_V1` cere ultima sesiune închisă la cutoff și aceeași dată New York
pentru întreaga istorie ajustată; cutofful este reutilizat la retry. Acceptă absența
unei sesiuni confirmată prin tentativa, checkpointul și răspunsul furnizorului păstrate
înainte de cutoff (`CURRENT_COLLECTION_OUTCOMES_V1`), înghețată în
`input_document.collectionCoverage`. Politica lunară `NEXT_OPEN_MINUS_30M_V1`
(`month_end_request`) fixează decizia cu 30 de minute înaintea următoarei deschideri și
cere acoperire completă. Nu există încă un scheduler: publicarea lunară automată
aparține P7.

## Rezultatul local păstrat

La **2026-12-09** s-a publicat și verificat runul P3 `c8a1f026-5dd1-40ec-b060-76ea434ef115`: model
**1.7.0**, data economică **2026-12-08**, cutoff **2026-12-09T10:48:00Z**, vintage ajustat 2026-12-09,
**518** instrumente, **511** scoruri și **7** excluderi; `reproduce` și `compare` ies identice
([dovezi P3](evidence/p3/README.md)). Runul 1.6.0 `950bea6b…` (2026-12-04) rămâne imuabil.

La **2026-11-02** s-a publicat și verificat runul de închidere P2
`bead056b-eb58-4e18-aa5b-6e7815d6f8e9`: model **1.5.0**, data economică
**2026-10-30**, cutoff explicit **2026-11-01T20:00:00Z**, vintage ajustat
2026-11-01, **518** instrumente, **515** scoruri și **3** excluderi documentate.
Dovezile sunt în [publicația de închidere](evidence/p2/closeout-final/publication-20261102/README.md).

La **2026-10-25** s-a publicat și verificat runul P2
`76e93093-54e7-4fa8-9b44-760857d69ae1`: data economică **2026-10-23**, cutoff
**2026-10-24T23:59:59Z**, pregătire `canonical-preparation-v3`, **518** instrumente,
**49** eligibile și **469** excluse. Dovezile sunt în
[raportul P2](P2-DATA-PREPARATION.md) și `build/p2-close-20261025/publication/`.
Publicația anterioară de mai jos rămâne imuabilă și accesibilă prin `runId`.

La **2026-10-01** s-a publicat runul `c2cf1551-a8fb-47ff-95eb-c4cb186778c9`:
data economică **2026-09-30**, cutoff **2026-10-01T19:07:09Z**,
**518** instrumente, **49** eligibile și **469** excluse.
Este `CURRENT_RESEARCH_SNAPSHOT`; aprobarea modelului rămâne
`FROZEN_RESEARCH_HYPOTHESIS`, iar acceptarea istorică `NOT_EVALUATED`.
Evidențele locale sunt în `build/local-step5/current-20261001/`.

Tabelele `research.scoring_runs`, `stock_scores`, `factor_observations`,
`score_exclusions` și `score_lineage` păstrează rezultatul și explicațiile.
[Manifestul](../research-engine/src/quant_research/model/manifest.json) definește formulele;
[validarea platformei](../.github/workflows/scoring-parity.yml) rulează testele Python,
inclusiv cele DB (`QUANT_DB_TESTS=1`).
Vezi [Research Engine](RESEARCH-ENGINE.md) și [flow-ul general](Application.md).

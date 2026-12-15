# Database Migrations

## Maparea profilurilor contabile (V027, P3)

V027 adaugă `reference.profile_mapping_versions` și `reference.profile_mapping_rules`:
politici versionate SIC/emitent → profil (`model_profile` pentru model, `business_profile`
explicativ, motivul nesuportării) și versiunea `sec-sic-profiles-v1` cu suma de control a
regulilor. Tabelele sunt numai pentru citire pentru rolurile aplicației; o versiune nouă se
adaugă printr-o migrație nouă, nu prin modificarea uneia existente. Instalările ale căror
migrații au fost aplicate de administrator folosesc `infrastructure/repair-migration-ownership.sql`,
care acoperă și aceste tabele. Pe baza locală, V027 s-a aplicat la 2026-11-24, după backupul
verificat `local-backups/p3-v027-20261124/` ([dovezi](evidence/p3/README.md)).

## Maparea FR Y-9C (V028, P3)

V028 adaugă 15 metrici de reglementare (capital CET1, active ponderate la risc, rata de levier,
bufferele de capital, credite restante, neperformante și totale) și maparea `ffiec-y9c-v1`
pentru codurile FR Y-9C (mii USD → USD, procente → fracții). Pe baza locală s-a aplicat la
2026-11-24, după V027 și în aceeași zi cu backupul `p3-v027-20261124`.

## Maparea SEC pentru Value la bănci (V030, P3)

V030 adaugă maparea `sec-us-gaap-v3`: copia lui `sec-us-gaap-v2` plus concepte us-gaap standard
pentru inputurile Value ale băncilor, găsite în rapoartele 10-Q din 2026-09-30:
`IntangibleAssetsNetExcludingGoodwill` (prioritatea 1; `FiniteLivedIntangibleAssetsNet` trece pe 2),
`PreferredStockValueOutstanding` și `PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount`
(rezerve pentru `PREFERRED_EQUITY`), `ProceedsFromIssuanceOfCommonStock` (prioritatea 1;
`ProceedsFromStockIssuance` trece pe 2) și `DividendsCommonStockCash` (rezervă: dividende declarate,
nu plătite). v1 și v2 nu se schimbă. Faptele v3 apar numai după o colectare SEC cu
`SEC_MAPPING_VERSION=sec-us-gaap-v3`. Pe baza locală, V029 și V030 sunt aplicate din 2026-12-02,
după backupul `p3-v030-20261202` ([dovezi](evidence/p3/README.md)).

## Modelul 1.6.0 (V031, P3)

V031 înregistrează modelul 1.6.0 în `research.model_versions`, cu manifestul canonic și hash-ul
`34027687…59d9`. Sursa este hash-ul arborelui din `freeze.json` (revizia
`model_1_6_0_negative_issuance`). Migrarea reface `research.guard_scoring_run` cu același corp ca în
V023, iar 1.6.0 intră în setul modelelor flexibile verificate la publicare. Publicațiile și modelele
existente nu se schimbă. Manifestul înregistrat este definitiv: o corectură a modelului cere
o versiune nouă și o migrare nouă.

## Maparea FR Y-9C v2 pentru contabilitatea băncilor (V032, P3)

V032 adaugă maparea `ffiec-y9c-v2`: copia lui `ffiec-y9c-v1` plus opt metrici noi.
- **Solduri:** activele totale (HC 12), capitalul holdingului (HC 27.a), acțiunile preferențiale
  perpetue (HC 23), goodwill-ul (HC-M 12.b) și celelalte intangibile (HC-M 12.c).
- **Sume cumulate de la începutul anului:** venitul net al holdingului (HI-A 4) și dividendele
  declarate pe acțiunile preferențiale (HI-A 10) și comune (HI-A 11).

Codurile sunt verificate în formularul oficial (OMB 7100-0128, valabil până în 2028) și în instrucțiunile
lui. Achizițiile de acțiuni de trezorerie (HI-A 8) nu se mapează: nu includ răscumpărările anulate.

V032 adaugă și funcția `fundamentals.regulatory_facts_as_of(issuer, cutoff, mapping)`, care citește
faptele unei singure mapări, cu `EXECUTE` dat explicit rolurilor de colectare, scorare și cercetare.
Funcția cu două argumente rămâne neschimbată. Scriitorul canonic acceptă valori negative numai la
metricile de durată, de exemplu o pierdere.

## Modelul 1.7.0 (V033, P3)

V033 înregistrează modelul 1.7.0 (contabilitatea băncilor din FR Y-9C `ffiec-y9c-v2`, pregătirea v6),
cu manifestul canonic și hash-ul `7de357ea…d819`. Sursa este commitul `654e136` (`22e5373` după
curățarea istoricului din 2026-12-10, vezi [harta](evidence/p4/commit-map-20261210.tsv)) și hash-ul arborelui
din `freeze.json` (revizia `model_1_7_0`). Ca V031, migrarea reface `research.guard_scoring_run` cu
același corp, iar 1.7.0 intră în setul modelelor flexibile. Modelele și publicațiile existente nu se
schimbă. Pe baza locală s-a aplicat la 2026-12-09, după backupul verificat `p3-v033-20261209`
([dovezi](evidence/p3/README.md)).

## Randamentul publicațiilor lunare (V034, M)

V034 adaugă funcția `research.monthly_performance()` (numai citire, `STABLE`): randamentul în luna
următoare al fiecărei publicații de sfârșit de lună (primele și ultimele 20% după rang, toate clasate,
IC de rang, cumulat pe lunile complete). Este singura implementare a calculului: o citesc raportul
Python și `GET /screener/performance/monthly`. Execuția este acordată `quant_web`, `quant_scoring` și
`quant_research`; funcția este în `infrastructure/repair-migration-ownership.sql`. Nu schimbă date.
Pe baza locală s-a aplicat la 2026-12-09.

## Componența istorică reconstituită (V035, P4)

V035 adaugă `research.membership_reconstructions` și `research.membership_periods`: componența
S&P 500 și Nasdaq-100 reconstituită din Wikipedia (CC BY-SA 4.0) și legată de emitenți prin CIK și
CUSIP. Le scrie numai `quant_research.membership_import`, după ce trec rapoartele de validare
([Research Engine](RESEARCH-ENGINE.md)).

- O reconstituire acoperă un univers și un set de fișiere de dovezi, identificat prin
  `evidence_sha256`. Pentru fiecare reconstituire se păstrează reviziile Wikipedia, licențele,
  atribuirea, SHA-256 al fiecărui fișier și un rezumat al validării.
- O reconstituire este imuabilă. Actualizările și ștergerile sunt refuzate. La commit, numărul de
  perioade trebuie să fie exact `period_count`, deci nici o perioadă adăugată mai târziu nu trece. O
  corectură se importă ca reconstituire nouă.
- O perioadă este intervalul semideschis `[period_from, period_to)` al unui ticker sub un emitent.
  `NULL` la sfârșit înseamnă membru la `anchor_date`, data reviziei listei curente.
  `from_history_start` marchează intervalele deja deschise la începutul istoricului: membri cel
  puțin de atunci, nu adăugați în acea zi.
- `sources_retrieved_at` este momentul descărcării surselor, iar schema refuză o ancoră de după el.
  Importul nu face componența cunoscută mai devreme.
- Scrie `quant_scoring` (`SELECT`, `INSERT`), citește `quant_research`. `quant_web` nu are acces:
  `R__security_grants` îl exclude după grantul pe toată schema `research`.

Colectorul, publicarea lunară și backend-ul web citesc în continuare `reference.universe_snapshots`,
pe care V035 nu le schimbă. Comanda lunară pornește colectorul cu `--no-deps`, deci nu aplică
migrările. Pe baza locală s-a aplicat la 2026-12-10, după backupul verificat
`local-backups/p4-v035-20261210/` (3,87 GB, SHA-256, `pg_restore --list` cu 530 de intrări), apoi
s-au importat cele două reconstituiri ([dovezi](evidence/p4/README.md#aplicarea-pe-baza-locală-2026-12-10)).

## Raportările SEC istorice (V036, P4)

V036 adaugă `research.sec_collections`, `research.sec_filings` și `research.sec_facts`. Ele conțin
raportările SEC (10-K, 10-Q și amendamentele lor, din 2010) ale tuturor CIK-urilor din componența
reconstituită (V035), pentru scorurile istorice. Le scrie numai `quant_research.sec_history import`.
Faptele sunt parsate în Python cu regulile colectorului (`quant_research.sec_canonical`), verificate
la paritate cu faptele Java ([Research Engine](RESEARCH-ENGINE.md)). Decizia utilizatorului
(2026-12-11): un pipeline de cercetare separat; `fundamentals.*` și `reference.*` nu se schimbă.

- O colecție corespunde unei descărcări și unei versiuni de mapare. Se identifică prin
  `evidence_sha256`, calculat din SHA-256 al fiecărei arhive, rândurile mapării și codul parserului.
  Pentru fiecare colecție se păstrează manifestul, problemele per CIK și comparația cu colectarea de
  producție a aceleiași mapări. Problemele sunt: fără companyfacts, fără raportări suportate, CIK
  respins de parser sau raportări excluse, cu motivul lor.
- `accepted_at` este momentul acceptării în EDGAR, iar `retrieved_at` cel al descărcării. Schema
  refuză o raportare acceptată după descărcare. Scorurile istorice citesc `accepted_at`, sub politica
  aprobată de utilizator ([ROADMAP](ROADMAP.md), P4).
- `sic` este SIC-ul dat de API-ul submissions la descărcare, același pe toate raportările unui CIK.
  Pentru profilul la o dată trecută se folosește SIC-ul din antetul raportării (V038).
- O colecție este imuabilă. Actualizările, ștergerile și `TRUNCATE` sunt refuzate. Raportările și
  faptele intră numai în tranzacția care creează colecția. Verificarea se face o dată pe instrucțiune
  (un `COPY` de milioane de fapte), nu pe rând. La commit, numărul de raportări și de fapte trebuie
  să fie cel declarat.
- Scrie `quant_scoring` (`SELECT`, `INSERT`), citește `quant_research`. `quant_web` și
  `quant_ingestion` nu au acces.

## Prețurile istorice (V037, P4)

V037 adaugă `research.price_collections`, `price_sessions`, `price_lines`, `price_line_periods`,
`price_bars` și `price_actions`. Ele conțin barele zilnice brute SIP Alpaca și acțiunile corporative
ale membrilor componenței reconstituite (V035), din 2016, pentru scorurile istorice și randamentele
ulterioare. Le scrie numai `quant_research.price_history import`
([Research Engine](RESEARCH-ENGINE.md)). `market_data.*` și `reference.*` nu se schimbă. Termenii
Alpaca interzic redistribuirea prețurilor: ele rămân în baza locală, iar depozitul public păstrează
numai date calendaristice, numere și semnalări.

- O linie este un titlu, pe datele de care au nevoie perioadele lui din componență: un an înainte,
  pentru Momentum, și câteva luni după, pentru randamentele ulterioare. Linia trece peste
  schimbările de simbol. `price_line_periods` leagă perioadele de linii, cu intervalul servit; o
  perioadă al cărei ticker a trecut la alt titlu în interiorul ei (UA în S&P 500) are două linii.
- Ajustarea se calculează în pipeline, nu se ia de la Alpaca. Fiecare acțiune aplicată are un
  factor de preț, iar fiecare bară produsul factorilor acțiunilor cu ex-date ulterioară
  (`adjustment_factor`). Închiderea ajustată la data d este `close * adjustment_factor / factorul
  barei din d`, deci numără numai acțiunile până la d. `price_actions` păstrează și acțiunile
  neaplicate (cu motivul), fuziunile și eliminările care închid un titlu. O acțiune care lipsește
  la Alpaca și e adăugată prin revizie are `action_id` `review:<tip>:<simbol>:<dată>`.
- `available_at` este închiderea sesiunii + 16 minute, politica aprobată de utilizator
  ([ROADMAP](ROADMAP.md), P4). Schema refuză orice altă valoare. Calendarul colecției (cu
  închiderile devreme) este în `price_sessions`, iar momentul descărcării în colecție.
- O colecție este imuabilă, cu aceleași reguli ca V036: fără actualizări, ștergeri sau `TRUNCATE`,
  rânduri numai în tranzacția care creează colecția și numărul declarat de rânduri verificat la
  commit.
- Scrie `quant_scoring` (`SELECT`, `INSERT`), citește `quant_research`. `quant_web` și
  `quant_ingestion` nu au acces.

## Antetele raportărilor SEC istorice (V038, P4)

V038 adaugă `research.sec_header_collections` și `research.sec_filing_headers`: antetul EDGAR al
fiecărei raportări dintr-o colecție SEC (V036), pentru SIC-ul emitentului din ziua acceptării.
Le scrie numai `quant_research.sec_profiles import` ([Research Engine](RESEARCH-ENGINE.md)).

- Un rând leagă raportarea din V036 (cheie externă pe colecția SEC, CIK și accesiune) de
  `assigned_sic`, numele emitentului din antet și SHA-256 al antetului. `assigned_sic` este NULL
  când antetul nu atribuie un SIC; atunci nicio regulă nu mapează raportarea.
- Profilul unui membru la o dată este maparea (`sec-sic-profiles-v2` în pilot) aplicată SIC-ului
  ultimei raportări acceptate până atunci, ca în `scoring-inputs.sql`. Colecția păstrează maparea
  folosită la verificare și raportul ei (profilurile lunare, schimbările de SIC).
- O colecție este imuabilă, cu regulile V036. La commit trebuie să aibă câte un antet pentru fiecare
  raportare a colecției SEC, nici mai mult, nici mai puțin.
- Scrie `quant_scoring` (`SELECT`, `INSERT`), citește `quant_research`. `quant_web` și
  `quant_ingestion` nu au acces.

## Sectoarele istorice ale membrilor (V039, P4)

V039 adaugă `research.sector_collections` și `research.member_sectors`: sectorul GICS al fiecărui
membru (CIK) la fiecare sfârșit de lună, din reviziile Wikipedia ale listelor valabile atunci. Le
scrie numai `quant_research.sector_history import` ([Research Engine](RESEARCH-ENGINE.md)).

- O colecție leagă cele două reconstituiri de componență (V035) folosite și intervalul de luni.
  Păstrează manifestul descărcării, fișierul de revizuiri locale și raportul verificării.
- Un rând dintr-o listă (`SP500`, `NASDAQ100_LIST`, `NASDAQ100_ARTICLE`) are:
  - sectorul GICS și textul din listă;
  - potrivirea (`CIK` sau `SYMBOL`);
  - revizia și momentul ei (`available_at`), salvate înainte de sfârșitul zilei de sfârșit de
    lună, ora New York-ului;
  - `list_month`, când s-a folosit lista unei luni anterioare.
- Un rând `LOCAL_REVIEW` (`REVIEW` sau `CORRECTION`) nu are revizie și nici `available_at`: este
  cunoaștere de azi, nu din acea lună. Sectorul poate fi NULL numai la o revizuire fără sursă.
- Numele de sector sunt cele GICS din acea vreme, inclusiv Telecommunication Services până în
  2018-09.
- O colecție este imuabilă, cu regulile V036. La commit trebuie să aibă exact câte un rând pentru
  fiecare CIK membru la fiecare sfârșit de lună din interval, în oricare dintre cele două
  reconstituiri, și niciun alt rând.
- Scrie `quant_scoring` (`SELECT`, `INSERT`), citește `quant_research`. `quant_web` și
  `quant_ingestion` nu au acces.

## Maparea SEC v4 pentru istoric (V040, P4)

V040 adaugă maparea `sec-us-gaap-v4`: copia lui `sec-us-gaap-v3` plus trei concepte us-gaap de
rezervă, folosite de membri mai ales înainte de 2018.
- **`PRETAX_INCOME`:**
  `IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments`,
  cu prioritatea 2.
- **`COST_OF_REVENUE`:** `CostOfGoodsSold`, cu prioritatea 3.
- **`OPERATING_CASH_FLOW`:** `NetCashProvidedByUsedInOperatingActivitiesContinuingOperations`, cu
  prioritatea 2.

Un concept de rezervă se folosește numai când raportarea nu are, pentru aceeași perioadă,
conceptul din v3. V040 permite v4 și în `research.sec_collections`.

Maparea v1–v3 rămâne neschimbată. Colectorul nu acceptă v4, iar modelul 1.7.0 cere în continuare
v3. Modelul 1.8.0 citește v4, dar este un candidat neînregistrat în bază
([Research Engine](RESEARCH-ENGINE.md)). Faptele v4 există deocamdată numai în colecțiile de cercetare
([dovezi](evidence/p4/README.md#maparea-sec-v4-pentru-istoric-2026-12-14)).

## Maparea SEC v5 (V041, P4)

V041 adaugă maparea `sec-us-gaap-v5`: copia lui `sec-us-gaap-v4` plus:
- **`INTEREST_EXPENSE`:** `InterestExpenseNonoperating`, cu prioritatea 2. Multe companii au trecut la
  acest concept în locul lui `InterestExpense`.
- **Metrici de dovadă**, pe care nicio formulă nu le citește: `TOTAL_LIABILITIES`,
  `LIABILITIES_AND_EQUITY`, `TOTAL_EQUITY`, `REDEEMABLE_MINORITY_INTEREST`, `MINORITY_INCOME`,
  `PREFERRED_SHARES_ISSUED`, `PREFERRED_SHARES_OUTSTANDING` și `PREFERRED_DIVIDENDS`. Pregătirea v8
  le folosește ca să decidă dacă o linie omisă din bilanț înseamnă zero.

V041 permite v5 în `research.sec_collections`. Colectorul nu acceptă v5
([dovezi](evidence/p4/README.md#modelul-190-2026-12-15)).

## Maparea SEC v6 (V042, P4)

V042 adaugă maparea `sec-us-gaap-v6`: copia lui `sec-us-gaap-v5` plus trei concepte de datorie pe termen
lung, fiecare cu metrica lui:

| Concept | Metrică |
|---|---|
| `LongTermDebt` | `LONG_TERM_DEBT_TOTAL` |
| `LongTermDebtAndCapitalLeaseObligationsCurrent` | `DEBT_WITH_LEASES_CURRENT` |
| `LongTermDebtAndCapitalLeaseObligations` | `DEBT_WITH_LEASES_NONCURRENT` |

Nu sunt rezerve pentru `DEBT_CURRENT` și `DEBT_NONCURRENT`: regula care le folosește este în pregătirea
v9. V042 permite v6 în `research.sec_collections`. Colectorul nu acceptă v6
([dovezi](evidence/p4/README.md#modelul-1100-2026-12-15)).

## Roluri după P2s (V026, 2026-11-06)

V026 reduce identitățile aplicației la procesele rămase. Drepturile curente sunt în
`R__security_grants.sql`; V026 retrage numai ce aparținea proceselor eliminate.

| Rol | Proces | Drepturi |
|---|---|---|
| `quant_ingestion` | Colectorul, inclusiv procesarea canonică | Scrie referințe, staging, outbox, inbox, DLQ, `market_data`, `fundamentals`, acoperire, proiecția legacy `public.market_bars`/`fundamental_snapshots`; execută reconcilierea |
| `quant_scoring` | Publicarea Python | Scrie `research`, inserează revizuiri în `operations.input_reviews`, citește inputurile; fără scrieri canonice și fără reconciliere |
| `quant_web` | Backend-ul web | `public.users` (fără `DELETE`), `public.portfolios`, citirea publicațiilor, a referințelor, a barelor zilnice (RSI) și a faptelor/filingurilor/răspunsurilor SEC (EBITDA); fără componența reconstituită (V035) cu sectoarele membrilor (V039), raportările SEC istorice (V036) cu antetele lor (V038) și prețurile istorice (V037) |
| `quant_research` | Cercetare | Numai citire, neschimbat |

`quant_auth`, `quant_portfolio` și `quant_screener` nu mai au niciun grant (ca
`quant_search` după V025). Rolurile sunt la nivel de cluster, iar Flyway
(`NOCREATEROLE`) nu le poate crea sau șterge. Upgrade pe o instalare existentă:

1. backup verificat (`backup.sh`, apoi restaurare de probă într-o bază nouă);
2. ca administrator: `infrastructure/bootstrap-roles.sql` creează `quant_web`, apoi se
   provizionează separat `LOGIN` și parola (local: `local-roles.sql`);
3. Flyway ca `quant_migrator` aplică V026 și `R__security_grants`; fără pasul 2, V026
   eșuează fără să schimbe nimic;
4. după oprirea proceselor vechi și verificarea că rolurile retrase nu au sesiuni,
   administratorul le poate șterge (`DROP ROLE`).

Pe baza locală s-a aplicat la 2026-11-06: întâi pe copia restaurată
`quant_p2s_final_verify`, apoi pe `quant_platform`, după backupul verificat
`local-backups/p2s-final-20261106/` (dump 2,47 GB, SHA-256, `pg_restore --list` și
restaurare completă cu numărători identice). Drepturile efective rezultate sunt
identice pe copie și pe baza principală. Rolurile retrase nu au fost șterse încă.
Testul de roluri verifică tabelul de mai sus.

## Istoric

V025 (P2s, 2026-11-05) elimină `operations.search_rebuild_checkpoints`, checkpointul
rebuild-urilor Elasticsearch. Tabelul nu mai avea consumatori; `DROP ... RESTRICT`
refuză dependențele neașteptate. Singurul rând local, al ultimului index
`companies-read`, din 2026-11-02, cu 520 de documente, este păstrat în
[dovezile P2s](evidence/p2s/README.md). Rolul `quant_search` este la nivel de cluster,
iar Flyway rulează ca `quant_migrator` (`NOCREATEROLE`), deci nu îl poate șterge.
`R__security_grants` îi revocă toate drepturile, iar testul de roluri verifică asta.
Bootstrap-ul și rolurile locale nu îl mai creează, dar V014 îl creează în continuare pe
instalările noi. Un administrator îl poate șterge cu `DROP ROLE quant_search`. Pe baza
locală s-a aplicat după backupul verificat `build/p2s-cleanup-20261105/backup/`, iar
rolul a fost șters. Readiness-ul Screener verifică acum `research.stock_scores`.

Drepturile P2b sunt în migrarea repetabilă `R__security_grants.sql`; schema rămâne
la V024. `quant_screener` primește `USAGE` pe `market_data` și `SELECT` numai pe
`market_data.daily_bar_observations`. Dreptul este folosit pentru RSI-ul unei
publicații din endpointul financiar. Rolul nu poate scrie și nu poate citi alte
tabele `market_data`.
Testul de roluri verifică ambele limite. Pe baza locală s-a aplicat la 2026-11-02,
după backupul verificat `build/p2b-20261102/backup/` (artefact local, ignorat de Git).
La 2026-11-05, pentru `EBITDA_FROM_SOURCE_V1`, rolul a primit `USAGE` pe
`fundamentals` și `SELECT` pe `fundamentals.fundamental_facts`, `fundamentals.filings`
și `operations.source_artifacts`, fără scriere și fără alte tabele din aceste scheme.
Testul de roluri verifică și aceste limite. S-a aplicat pe baza locală după backupul
verificat `build/p2b-ebitda-20261105/backup/`.

V024 permite revizuirea `QUALITY_ISSUE` și pentru problemele `MISSING_SESSION`, numai
în două cazuri pe care triggerul le verifică în DB: simbol retras, cu un bar `VALID`
al aceluiași instrument, dataset și sesiune, ingerat după detectarea problemei
(`SYMBOL_RETIRED_SESSION_RECOVERED_UNDER_SUCCESSOR_SYMBOL`), sau sesiune anterioară
primului simbol al instrumentului, fără niciun bar valid
(`SESSION_BEFORE_INSTRUMENT_LISTING`). Orice altă lipsă de sesiune rămâne blocantă.
Problema nu se modifică și nu se rezolvă; revizuirea este vizibilă numai după
`recorded_at`. Pe baza locală s-a aplicat la 2026-11-01, după backupul verificat
`build/p2-psky-20261101/backup/` (artefact local, ignorat de Git).

V023 înregistrează [modelul 1.5.0](P2-MODEL-1.5.md) și adaugă hashul său la
verificările publicării flexibile. Pe baza locală s-a aplicat la 2026-10-31, după
backupul verificat `build/p2-v15-20261031/backup/` (artefact local, ignorat de Git).

V022 înregistrează [modelul 1.4.0](P2-MODEL-1.4.md) și adaugă explicit hashul său
la verificările publicării flexibile. Manifestele și publicațiile vechi rămân imuabile.

V021 adaugă modelul flexibil 1.3.0 și verificările de publicare pentru familii
absente, ponderi efective și contribuții. Modelele anterioare păstrează cerințele
lor de acoperire; publicațiile rămân imuabile. Vezi [raportul 1.3](P2-FLEXIBLE-MODEL.md).

Procesul central Flyway deține schema comună a aplicației. Aplică migrările și se
închide; un container cu `Exited (0)` este comportamentul normal. Nu expune HTTP.

## Flow

1. Așteaptă PostgreSQL / TimescaleDB.
2. Verifică istoricul și checksumurile migrărilor.
3. Aplică versiunile SQL noi și migrările repetabile modificate.
4. Se oprește cu succes; serviciile dependente pot porni.

Schema sursă ajunge la **V040**. V020 introduce revizuiri imuabile ale inputurilor
pentru [P2](P2-DATA-PREPARATION.md). Migrarea centrală folosește rolul `quant_migrator`;
serviciile obișnuite au permisiuni limitate pe domeniul lor.
Tabelele sunt rezumate în [Application.md](Application.md).

V019 elimină tabelele `public.tick_data`, `operations.month_end_score_jobs` și
schemele goale `identity`, `portfolio`. Refuză operația dacă tabelele conțin date;
`RESTRICT` protejează dependențele și obiectele neașteptate din scheme. Orice eroare
anulează întreaga migrare. Conturile și deținerile rămân în `public.users` și
`public.portfolios`. Tabelele legacy `market_bars`, `fundamental_snapshots` și
`factor_scores` sunt păstrate deoarece au încă utilizatori în Scoring și Python.

## Reguli de întreținere

Migrările versionate deja aplicate se păstrează; schimbările de schemă primesc
versiuni noi. Pe o bază existentă se face backup și se aplică upgrade-ul, fără
ștergerea volumului. Scripturile de bootstrap sunt destinate instalării inițiale;
nu se reaplică automat pe date existente.

Configurația folosește `DATABASE_MIGRATION_PASSWORD` și setările DB din
[Compose](../infrastructure/docker-compose.yml).
Schema și funcțiile sunt în [db/migration](../database-migrations/src/main/resources/db/migration).

Dacă view-urile/funcțiile repetabile dintr-o instalare veche au rămas deținute de
administrator, acesta aplică o singură dată
[repair-migration-ownership.sql](../infrastructure/repair-migration-ownership.sql).
Scriptul transferă view-urile și funcțiile repetabile, plus tabelul și funcția V020, tabelele V027 și obiectele V035–V039
dacă există, către `quant_migrator`; apoi se reia Flyway cu
rolul normal. Istoricul Flyway își păstrează ownerul.

## Backup și restaurare

[infrastructure/backup](../infrastructure/backup) conține `backup.sh`,
`restore.sh`, `backup-loop.sh` și scriptul rolului de backup.
[Overlay-ul de backup](../infrastructure/docker-compose.backup.yml) este opțional,
cu `BACKUP_DB_USER`, `BACKUP_DIRECTORY` și `BACKUP_PGPASS_FILE`.

Backupul include dumpul PostgreSQL, checksumul și versiunile serverului/extensiei.

**Incident 2026-11-06.** Comanda `gradlew clean` rulată din rădăcină șterge și
directorul `build/` al proiectului rădăcină. Acolo erau artefactele locale citate mai
jos și în rapoartele P2/P2b/P2s: ultimul dump complet (`build/p2s-cleanup-20261105/`),
metadatele dumpurilor mai vechi, JAR-ul care a publicat `bead056b` și rezultatele
intermediare ale auditurilor. Toate au fost pierdute; dovezile comise în
`Documentation/evidence/` și baza de date nu au fost afectate. Backupurile noi stau în
`local-backups/` (ignorat de Git și de contextul Docker), în afara oricărui director
`build/`. Căile `build/...` de mai jos sunt istorice.
Restaurarea se verifică pe o bază izolată, cu versiuni compatibile, înainte de
folosire; scriptul refuză suprascrierea unei baze deja existente.

P2s (2026-11-05): `quant_scoring` primește `UPDATE` pe `operations.outbox_events`, pentru
livrarea directă din PostgreSQL (fără Kafka). Inserarea evenimentelor rămâne numai la
`quant_ingestion`, iar testul de roluri verifică ambele limite. S-a aplicat prin serviciul
compose `database-migrations`, după backupul verificat `build/p2s-kafka-20261105/backup/`.

Curățare 2026-11-05 (decizia utilizatorului): pe disc rămâne numai dumpul complet cel
mai recent, `build/p2s-cleanup-20261105/backup/` (înainte de V025), verificat cu
`pg_restore --list`. Dumpurile din `p2b-ebitda-20261105` și `p2s-kafka-20261105` au fost
șterse ulterior.
Dumpurile anterioare, menționate mai jos și în rapoartele P2, au fost șterse.
Directoarele lor păstrează metadatele (`backup.json` sau `.sha256`) și
`DUMP-DELETED.txt`.

Backupul local din 2026-09-24 și probele restaurării se păstrează în
`build/local-upgrade-20260924/`; acestea sunt artefacte locale, ignorate de Git.
Backupul de dinaintea V019, inventarul și verificările cleanup-ului se păstrează
în `build/db-cleanup-20261003/`, cu acces local restricționat.

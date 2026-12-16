# Research Engine

Revizia [P2 1.4](P2-MODEL-1.4.md) se compară prin `quant_research.flexible_comparison`
cu `--before-version 1.3.0 --version 1.4.0`. Implicit rămâne comparația 1.2 → 1.3.
`publication_audit` reproduce automat 1.4 după versiunea runului. Sursele 1.3
sunt păstrate în `research-engine/fixtures/model-v1.3-archive/`.

Modul Python pentru formule, publicarea scorurilor, reproducerea publicațiilor și diagnosticarea
modelului. Rulează prin CLI; nu are server HTTP sau container permanent.

Decizia utilizatorului din 2026-11-05 (P2s): modelul se calculează și se publică
numai în Python. `quant_research.publication` reproduce publicațiile Java numai
prin citire (`reproduce`, `compare`). Publică runuri noi prin
`python -m quant_research.publication.cli current`, cu certificare, cu ciclul de
viață din Java și cu verificările triggerelor DB. Pentru `bead056b`, documentul de
input și toate tabelele de rezultate Java sunt reproduse identic. O publicație Python
pe o copie izolată, pe aceleași inputuri, are aceleași rezultate
([dovezi](evidence/p2s/README.md)). Conexiunea vine din `QUANT_DB_DSN`, cu rolul
`quant_scoring`.

Uneltele de audit de o singură folosință din P0/P2 (`exclusion_audit`, `source_audit`,
`p0_*`, `p2_*`, `input_review_audit`) sunt arhivate în
[`archive/p0_p2_audits`](../research-engine/archive/p0_p2_audits/README.md), cu testele lor
(51, rulate și în CI).

`python -m quant_research.universe_export` oferă [lista și exportul P1](UNIVERSE-EXPORT.md)
prin backend-ul web: univers complet, CSV, HTML local și verificări de integritate.
Nu calculează scoruri și nu necesită acces DB.

## Flow

1. Primește inputuri pregătite sau exportul canonic al inputurilor Scoring.
2. Verifică proveniența și elimină informațiile ulterioare cutoffului.
3. Calculează factorii, normalizarea, contribuțiile, rangurile și excluderile.
4. Certifică modelul pe fixture înaintea publicării; separat, poate evalua panouri de randamente.

`quant-model` folosește modelul versionat **1.2.0**.
`quant-validation` generează diagnostice istorice din CSV și dovezi de proveniență.
Comenzile vechi `quant-research` rămân exploratorii și folosesc modelul demonstrativ.

`python -m quant_research.exclusion_audit` generează diagnosticul offline al unei
publicații arhivate, cu reconciliere, proveniență și suprapunerea excluderilor.
Comanda și limitele auditului sunt în [diagnosticul P0](P0-EXCLUSION-AUDIT.md).
`quant_research.sector_audit` (P2b.1) reconciliază grupurile de normalizare pe sector ale
unei publicații cu regula modelului și produce raportul pe sector și metrică; vezi
[dovezile P2b.1](evidence/p2b1/README.md).

`quant_research.p0_sources` capturează inventarul SEC numai-citire pentru run;
`quant_research.p0_report` produce explicațiile complete și experimentele offline
cu recuperări măsurate. Studiile AAPL/PEP sunt specifice publicației auditate;
nu sunt reguli noi ale modelului de producție.

## Model și verificare

`quant_research.flexible_comparison --prepared <fișier> --output <director-nou>`
compară 1.2.0 și 1.3.0 pe aceleași date și păstrează scorurile, ponderile,
acoperirea și blocajele fiecărui instrument. [Formula flexibilă](P2-FLEXIBLE-MODEL.md)
are manifest și fixture-uri separate; `publication_audit` selectează modelul
după versiunea publicației, fără schimbarea reproducerilor 1.2.

Pregătirea P2, utilitarul de revizuire și comparația cu publicația păstrată sunt
descrise în [P2-DATA-PREPARATION.md](P2-DATA-PREPARATION.md).
`quant_research.input_review_audit` verifică selecția capitalurilor revizuite
înainte/după înregistrare, reutilizând SQL-ul Scoring; nu generează scoruri și
păstrează erorile pentru cutoffuri incompatibile.

`quant_research.publication_audit --run-id <UUID> --output <director-nou>`
verifică o publicație explicită: hash, reproducerea pregătirii și scorurilor în
Python, numerele reconciliate, sursele păstrate și cutofful provenienței prețurilor.
`quant_research.p2_snapshot_comparison --before <arhivă> --after <arhivă> --output <json>`
descrie toate schimbările dintre două publicații verificate, separat de efectul
cauzal al pregătirii. `quant_research.p2_period_audit` inventariază construcțiile
TTM și bilanțurile selectate, cu fapte și perioade. Comenzile complete și dovezile
sunt în raportul P2; comparațiile între date diferite nu înlocuiesc experimentul controlat.

Candidatul principal are ponderi **50/30/20** pentru Value/Quality/Momentum.
Candidații de cercetare sunt `primary`, `pure_value`, `value_quality`, `balanced`.
Manifestul, formulele și pragurile sunt în
[manifest.json](../research-engine/src/quant_research/model/manifest.json).

Fixture-urile active sunt în [model-v1](../research-engine/fixtures/model-v1);
`freeze.json` fixează hashurile fișierelor. Arhivele
[1.0.0](../research-engine/fixtures/model-v1.0-archive) și
[1.1.0](../research-engine/fixtures/model-v1.1-archive) păstrează fișierele
originale indicate de freeze-urile lor. Nu se modifică formula fără versionare
și regenerarea intenționată a dovezilor.

Paritatea verifică valorile nerotunjite la toleranță absolută 1e-9 și rezultatele
serializate la șase zecimale. Ea demonstrează consistența implementărilor,
nu performanța predictivă. Profilurile BANK, PC_INSURER, LIFE_INSURER și EQUITY_REIT
există pentru inputuri pregătite; adaptorul canonic activează GENERAL, iar din pregătirea
`canonical-preparation-v5` și BANK, ancorat pe capitalul FR Y-9C al holdingului listat. Modelul
1.6.0 (`flexible_v16`, înregistrat de V031 și publicat local din 2026-12-07) scorează BANK; detaliile, deciziile și
limitele sunt în [dovezile P3](evidence/p3/README.md). Pentru cererile pe maparea `sec-us-gaap-v3`,
pregătirea v5 ia `STOCK_ISSUANCE_TTM` = 0 la o bancă fără nicio emisiune raportată în ultimul an,
dacă dividendele și răscumpărările TTM există. Proveniența poartă derivarea
`ASSUMED_ZERO_NO_COMMON_ISSUANCE_REPORTED_V1`, iar rândul primește
`LIMITATION:ASSUMED_ZERO_STOCK_ISSUANCE`. O emisiune raportată care nu formează un TTM rămâne lipsă.
Pentru orice profil, pregătirea v5 transformă în 0 un `STOCK_ISSUANCE_TTM` raportat negativ. Valoarea
negativă apare când emisiunea este raportată net de taxele reținute la decontarea pe acțiuni. Derivarea
este `NEGATIVE_REPORTED_ISSUANCE_FLOORED_AT_ZERO_V1`, iar valoarea raportată rămâne în proveniență
(`reported_value`). Modelul 1.6.0 adaugă `LIMITATION:NEGATIVE_STOCK_ISSUANCE_FLOORED` pe profilurile
care folosesc `net_payout`.

Modelul 1.7.0 (`flexible_v17`, înregistrat de V033 și publicat local din 2026-12-09) scorează exact ca 1.6.0, dar folosește pregătirea
`canonical-preparation-v6`. La un rând BANK, v6 ia datele contabile din FR Y-9C (`ffiec-y9c-v2`) de la
ultima dată de raportare cunoscută la cutoff. Rândul primește data acelui raport, iar vechimea
raportului se numără de la momentul în care a devenit disponibil.
- **Din FR Y-9C:** activele, capitalul comun (capitalul holdingului − preferențialele), goodwill-ul,
  intangibilele, venitul net, venitul pentru acționarii comuni (venit − dividende preferențiale) și
  dividendele comune declarate.
- **Calculul pe 12 luni:** suma de la începutul anului + anul calendaristic precedent − suma de la
  începutul anului precedent, la aceeași dată.
- **Din SEC rămân:** răscumpărările și emisiunea, recalculate la data Y-9C, cu aceleași reguli de
  emisiune zero și plafonare. Linia de trezorerie din Y-9C nu include răscumpărările anulate.
- **Restul profilurilor** se pregătesc ca în v5.

Cererea de date poartă `regulatoryMapping` numai când este setat. Fără câmp, interogarea citește
`ffiec-y9c-v1`, deci cererile stocate se reconstruiesc identic.

Modelul 1.8.0 (`flexible_v18`, candidat din 2026-12-15) scorează exact ca 1.7.0, dar citește maparea
SEC `sec-us-gaap-v4` (v3 plus trei concepte de rezervă, V040). Pregătirea lui este
`canonical-preparation-v7`: v6, cu regula emisiunii zero a băncilor aplicată pe v4. A fost făcut
pentru pilotul P4 și **nu se publică**:
- nu este înregistrat în `research.model_versions`;
- lipsește din `SUPPORTED`, deci comanda lunară rămâne pe 1.7.0;
- colectorul și cererile de publicare nu acceptă încă v4.

Trecerea producției pe 1.8.0 este o decizie separată a utilizatorului.

Modelul 1.9.0 (`flexible_v19`, candidat din 2026-12-15, nici el publicat) are aceleași formule,
ponderi și praguri. Citește maparea `sec-us-gaap-v5` (V041) și folosește pregătirea
`canonical-preparation-v8` (`model/balances.py`). Pentru companiile GENERAL, v8 tratează o linie omisă
din bilanț, la data activelor totale:
- **Zero dovedit:** toate numerele de acțiuni preferențiale raportate sunt zero; capitalul părintelui
  este egal cu capitalul total, sau datoriile plus capitalul părintelui închid bilanțul.
- **Zero presupus:** nicio raportare vizibilă la cutoff nu arată acțiuni preferențiale sau interese
  minoritare. Scorul primește `LIMITATION:ASSUMED_ZERO_PREFERRED_EQUITY` sau
  `LIMITATION:ASSUMED_ZERO_MINORITY_INTEREST`.
- **Rămâne lipsă** dacă există indicii contrare: o sumă, acțiuni, dividende preferențiale, profit al
  minoritarilor sau un bilanț care nu se închide.
- **Capitalul comun** este capitalul părintelui când preferențialele sunt zero prin aceste reguli.

În 1.9.0 datoria rămâne neschimbată.

Evaluate pe pilotul P4, partiția de dezvoltare, 1.8.0, 1.9.0 și 1.10.0 nu trec niciun prag de performanță
([dovezi](evidence/p4/README.md#evaluarea-pilotului-pe-1100-2026-12-16)).
Nici pe 2017–2022 1.10.0 nu arată putere predictivă
([dovezi](evidence/p4/README.md#evaluarea-pe-2017-2022-cu-1100-2026-12-16)).

Modelul 1.10.0 (`flexible_v110`, candidat din 2026-12-15, nici el publicat) are aceleași formule, ponderi
și praguri ca 1.9.0. Citește maparea `sec-us-gaap-v6` (V042) și folosește pregătirea
`canonical-preparation-v9` (`model/debt.py`). Pentru companiile GENERAL, v9 completează o parte lipsă a
datoriei pe termen lung, la data activelor totale, în această ordine:
1. **Din total:** `LongTermDebt` minus partea raportată, din aceeași raportare, numai când totalul este mai
   mare.
2. **Din linia cu leasing financiar:** `LongTermDebtAndCapitalLeaseObligations` sau partea ei curentă.
   Scorul primește `LIMITATION:DEBT_MAY_INCLUDE_FINANCE_LEASES`. Linia necurentă nu se folosește când este
   egală cu totalul și există datorie curentă, ca să nu se numere de două ori.

O parte raportată nu se înlocuiește și nicio datorie nu se presupune zero. `DebtCurrent` nu intră, pentru
că include împrumuturi pe termen scurt. Evaluarea lui este în dovezile de mai sus.

Modelul 1.11.0 (`flexible_v111`, candidat din 2026-12-16, nici el publicat) citește aceleași intrări ca 1.10.0 și
schimbă numai combinarea indicatorilor disponibili (`missing_component_policy` din manifest):
- **Familie fără indicatori:** nu contribuie, iar ponderea ei nu se mai redistribuie celorlalte.
- **Value sau Quality incomplete:** ponderea familiei se înmulțește cu 0,5 pentru un indicator și cu 0,8 pentru doi.
- **Scor complet:** identic cu 1.10.0.

Suma ponderilor efective este deci sub 1 la un scor parțial. Valorile lipsă rămân lipsă, cu motivul lor.
Testat o singură dată pe 2017–2022, nu prezice mai bine decât 1.10.0 și nu trece pragurile
([dovezi P5](evidence/p5/README.md)). `historical_scores rescore` renotează
intrările unei construcții existente cu un model care are aceeași pregătire și aceeași mapare.

## Rulare din rădăcina repo-ului

```powershell
.\.venv\Scripts\uv.exe sync --project research-engine --extra dev --locked
.\research-engine\.venv\Scripts\python.exe -m quant_research.model.cli --input research-engine/fixtures/model-v1/prepared.json
.\research-engine\.venv\Scripts\python.exe -m pytest research-engine/tests
.\research-engine\.venv\Scripts\python.exe -m ruff check research-engine
```

Prima comandă presupune uv instalat în mediul virtual local al repo-ului.
[pyproject.toml](../research-engine/pyproject.toml) și `uv.lock` definesc mediul.
Accesul la DB, când este necesar, folosește `RESEARCH_DB_DSN` și rolul doar-citire
`quant_research`.

## Ce mai trebuie validat

Evaluarea istorică are nevoie de componența reală a indicilor, date cunoscute la
momentul respectiv și randamente care includ delistări/acțiuni corporative.
Se păstrează separarea 60/20/20 între dezvoltare, validare și testul final;
deschiderea testului final este explicită. Se evaluează și costurile tranzacțiilor.

Cu `--baseline`, validatorul compară lună de lună IC-ul modelului cu al unuia deja evaluat, pe aceleași titluri și
randamente (`paired_rank_ic_6m`).

Pragurile validatorului (`quant_research.validation`, decizia utilizatorului din 2026-12-10):
cel puțin 120 de luni complete, adică aproximativ 10 ani, pentru că prețurile Alpaca, inclusiv ale
companiilor delistate, încep în ianuarie 2016. Componența trebuie să fie la momentul respectiv:
licențiată (`POINT_IN_TIME_LICENSED`) sau reconstituită din schimbările publice datate (Wikipedia),
cu un raport de validare trecut, identificat prin `membership_validation_sha256`
(`POINT_IN_TIME_RECONSTRUCTED_VALIDATED`). Pragul este o cerință a proiectului, nu o garanție
statistică.

Implicit, panoul se împarte 60/20/20 după lunile pe care le conține. Cu `partition_policy` =
`P4_CALENDAR_V1` în dovezi (`historical_returns build --partition-policy P4_CALENDAR_V1`), partițiile sunt
fixate după data scorului: dezvoltare 2017–2022, validare 2023–2024, test final 2025–2026. Raportul dă atunci
și subperioadele declarate: 2017–2019, deja evaluată în pilot, și 2020–2022
([protocolul](evidence/p4/README.md#protocolul-evaluării-pe-2017-2022-2026-12-16)).

Dovezile pot numi un model flexibil prin `model_version` (de exemplu 1.7.0). Validatorul îi verifică
manifestul și raportează ca experiment o altă mapare SEC (`sec_mapping`) decât a lui. În panou poate
lipsi numai `market_cap`: un emitent cu mai multe clase nu are capitalizare (modelul 1.5+). Doar
vederea `cap_weight` o folosește, iar raportul dă acoperirea ei (`market_cap_coverage`).

Reconstituirea se face cu `quant_research.membership_history` (`fetch`, `renames`, `build`). Comanda
lucrează pe revizii Wikipedia fixate, păstrate cu SHA-256, și pe schimbările de simbol Alpaca.
Corecturile revizuite stau în
[membership-history-reviews.json](../infrastructure/reference-data/membership-history-reviews.json).
Ieșirile merg în `local-backups/`: intervalele de membru, schimbările interpretate și
`validation.json`. Raportul conține numărul de titluri și de companii la fiecare sfârșit de lună,
comparația cu instantaneele datate și anomaliile. Fiecare perioadă cu alt număr de companii are o
explicație. Comanda nu scrie în baza de date și nu aprobă singură componența
([dovezi](evidence/p4/README.md#componența-istorică-din-wikipedia--prima-reconstituire-2026-12-10)).
`quant_research.membership_bars` verifică apoi fiecare interval pe barele Alpaca ale tickerului
literal (`fetch`, `check`). Cere tranzacții de la început până la sfârșit, fără goluri sau salturi;
semnalările se explică prin revizuiri (`barReviews`). Subcomanda `verify-changes` reverifică pe
barele brute schimbările de simbol revizuite. Barele fără tranzacții sunt ignorate: Alpaca le emite
după delistare.
`quant_research.membership_identity` leagă fiecare interval de emitentul lui, prin CIK-ul SEC
(`fetch`, `build`, `covers`). Candidații vin din lista S&P 500 curentă, din harta SEC a tickerelor,
din Wikidata (P5531, CC0), prin lanțurile de schimbări de simbol și din revizuiri
(`identityReviews`, care pot împărți un interval când tickerul trece la alt emitent). CIK-ul ales
trebuie să se potrivească istoricului de filinguri SEC: înregistrat înainte de început, cu rapoarte
periodice și cu rapoarte Schedule 13G/13D despre el. Semnalările rămase se explică prin
`identityFlagReviews`. Numărul de companii se recalculează pe CIK. `covers` citește CUSIP-ul de pe
coperta rapoartelor Schedule 13G/13D din perioadă, validat prin cifra de control. Comanda nu scrie
în baza de date
([dovezi](evidence/p4/README.md#legarea-intervalelor-de-emitenți-cik-și-cusip-2026-12-10)).

`quant_research.membership_import` scrie rezultatul în `research.membership_reconstructions` și
`research.membership_periods` (V035, [Database](DATABASE-MIGRATIONS.md)). `check` verifică fără să
scrie, iar `import` scrie numai dacă toate verificările trec:

- reconstituirea nu are anomalii, rânduri nedatate sau de după ancoră, număr de membri în afara
  intervalului așteptat ori număr de companii neexplicat, și coincide cu fiecare instantaneu datat;
- verificarea cu barele acoperă toate intervalele și nu are intervale neexplicate;
- fiecare perioadă are CIK, iar semnalările sunt revizuite (în afară de `SOURCES_DISAGREE`, care e
  informativă) și nu există propuneri deschise;
- perioadele de identitate acoperă fiecare interval exact, fără goluri sau suprapuneri.

Se păstrează SHA-256 al fiecărui fișier și al arhivelor sursă date cu `--source`; `evidence_sha256`
le acoperă pe toate, deci un import repetat nu schimbă nimic. Rândurile sunt observații de la data
descărcării surselor (`sources_retrieved_at`): importul nu face componența cunoscută mai devreme.
Scrierea folosește rolul publicării Python (`quant_scoring`). Tabelele nu sunt citite de colector, de
publicarea lunară sau de backend-ul web
([dovezi](evidence/p4/README.md#importul-în-baza-de-date-v035-2026-12-10)).

Raportările SEC istorice (pilotul P4, deciziile utilizatorului din 2026-12-11) vin dintr-un pipeline
Python separat de colector. `quant_research.sec_canonical` portează, fără I/O, regulile colectorului
Java:

- parserul companyfacts (`SecCompanyFactsParser`), cu aceleași forme, fereastră și concepte;
- reconcilierea capitalului comun fără preferențiale;
- stările de calitate, metrica, multiplicatorul și prioritatea, din `fundamentals.source_metric_mappings`;
- hash-ul reviziei unei raportări.

`quant_research.sec_history parity` reparsează artefactele SEC stocate de o colectare de producție
și compară rezultatul cu raportările și faptele scrise de Java. Hash-ul faptului sursă din Java
depinde de rularea JVM (ordinea `Map.copyOf`), așa că se compară conținutul; cel din Python sortează
contextul. `fetch` descarcă, pentru fiecare CIK din componența reconstituită, istoricul de
submissions și companyfacts, câte o arhivă gzip cu SHA-256 per răspuns, plus un manifest.
Descărcarea se reia de unde a rămas și păstrează fereastra din manifest. Mai mulți workeri împart
aceeași spațiere de 0,12 s între cereri. `--max-pages` (implicit 40, ca în colector) refuză un
emitent cu mai multe pagini de submissions; nu trunchiază niciunul. `check`
parsează arhivele și le compară cu colectarea de producție în fereastra ei.

Colectorul respinge tot emitentul dacă un fapt nu se potrivește cu submissions (formă sau dată
diferită, accesiune absentă). Pentru istoric, `check` exclude doar raportarea respectivă și
înregistrează motivul. Comparația cu producția ignoră marcajele `frame`. SEC le mută pe faptele
raportării celei mai noi, deci conținutul unei raportări vechi se schimbă între descărcări. Tot
așa, nu se consideră diferență o raportare acceptată după ce producția a descărcat emitentul.

`import` scrie o colecție imuabilă în V036 ([Database](DATABASE-MIGRATIONS.md)). Cererile către SEC folosesc `SEC_USER_AGENT`
din `.env`. Arhivele rămân în `local-backups/`
([dovezi](evidence/p4/README.md#istoricul-sec-al-membrilor-2026-12-11)).

`quant_research.price_history` aduce prețurile și acțiunile corporative ale acelorași membri, din
2016 (pasul 2 al pilotului). Fiecare perioadă din componență primește o linie de preț. Linia este
tickerul zilei, extins cu 400 de zile înainte (253 de sesiuni pentru Momentum) și 220 după
(randamentele pe șase luni). Ea urmează schimbările de simbol ale titlului (ale Alpaca, cele
revizuite pentru componență și cele revizuite aici) și se oprește unde tickerul aparținea altui
titlu. Perioadele ale căror bare tranzacționate împart un ticker în aceleași zile formează o
singură linie. O linie cu mai mulți emitenți cere o revizie care confirmă că titlul a continuat
(reorganizare de holding, 1:1).

- **Descărcarea (`fetch`).** Se iau barele zilnice SIP brute ale tickerului literal (`asof=-`),
  barele ajustate Alpaca (numai pentru comparație), acțiunile corporative și calendarul Alpaca,
  fiecare răspuns cu SHA-256. Descărcarea se reia de unde a rămas. Trei workeri împart o spațiere
  de 0,31 s, sub limita de 200 de cereri pe minut.
- **Ajustarea.** O calculează pipeline-ul. Barele fără tranzacții, pe care Alpaca le emite după
  delistare, se elimină, iar o linie se taie la primul gol lung din afara perioadelor ei. Factorii
  de preț sunt:
  - pentru dividendul în numerar, 1 − D/închiderea anterioară (formula Alpaca, verificată);
  - pentru split, dividendul în acțiuni și schimbul de acțiuni sub același ticker (ADR-urile AZN),
    rata veche/rata nouă, aplicată numai dacă închiderile brute se mișcă în același sens;
  - pentru spin-off, P/(P + Σ acțiuni ale copilului per acțiune × închiderea copilului), cu
    părintele și copiii la prima închidere a copiilor. Astfel, randamentul deținătorului peste
    ex-date este exact.

  Același eveniment listat sub două CUSIP-uri (după o reorganizare în holding) se aplică o dată.
- **Verificarea (`check`).** Fiecare pas dintre două bare tranzacționate se compară cu
  închiderile ajustate Alpaca. Sunt explicate automat:
  - dublurile pe care Alpaca le aplică de două ori;
  - spin-off-urile pe care Alpaca nu le ajustează sau le evaluează altfel. La acestea se verifică
    în schimb randamentul deținătorului peste ex-date (cel mult ±15%).

  Orice altă diferență devine semnalare. La fel salturile de peste 1,5× ale închiderii ajustate,
  care prind și distribuirile lipsă de la ambele surse (clasa C a Under Armour, nVent). Tot
  semnalări sunt split-urile care nu apar în prețuri și liniile care încep după primele raportări
  SEC ale emitentului. Fiecare semnalare cere o revizie în
  `infrastructure/reference-data/price-history-reviews.json`. Revizia poate:
  - adăuga sau respinge o schimbare de simbol;
  - decide dacă un ticker trecut la alt CIK a rămas același titlu;
  - trata altfel o acțiune Alpaca (spin-off cu copiii lui, aplicare, ignorare);
  - adăuga o acțiune care lipsește;
  - explica o semnalare.

  O revizie care nu se potrivește cu nimic este refuzată. Raportul listează și ieșirile din
  tranzacționare fără o acțiune terminală la Alpaca, pe care randamentele ulterioare trebuie să le
  evalueze din altă sursă.
- **Importul (`import`).** Scrie o colecție imuabilă în V037 ([Database](DATABASE-MIGRATIONS.md)).
  Prețurile rămân local: rapoartele și dovezile păstrează date calendaristice, numere și semnalări.

`quant_research.sec_profiles` dă profilul membrilor la fiecare dată (pasul 4 al pilotului).
SIC-ul din V036 este cel dat de API-ul submissions la descărcare, ca în colector. Pentru o dată
trecută ar fi informație din viitor: Equinix, Iron Mountain și SBA au devenit REIT după 2015. EDGAR
păstrează însă, la fiecare raportare, antetul difuzat la acceptare, iar `ASSIGNED-SIC` din antet
este SIC-ul emitentului din acea zi.

- **Descărcarea (`fetch`).** Se ia antetul (`.hdr.sgml`) fiecărei raportări din colecția SEC, câte
  o arhivă gzip per CIK, cu SHA-256 per antet. Descărcarea se reia de unde a rămas; patru workeri
  împart spațierea de 0,12 s.
- **Verificarea (`check`).** Antetul trebuie să fie al raportării: același număr de accesiune,
  același formular, aceeași oră de acceptare (în antet, ora New York-ului), iar emitentul trebuie
  să fie printre cei care depun. Altfel importul se oprește. Un antet fără SIC sau cu mai mulți
  emitenți (rapoarte combinate) se raportează. Raportul arată și:
  - schimbările de SIC dintre raportări consecutive;
  - profilul membrilor la fiecare sfârșit de lună, după regula din producție (`scoring-inputs.sql`):
    SIC-ul ultimei raportări acceptate până atunci, mapat cu `sec-sic-profiles-v2`;
  - lunile-membru pe care SIC-ul de azi le-ar fi mapat altfel.
- **Importul (`import`).** Scrie o colecție imuabilă în V038 ([Database](DATABASE-MIGRATIONS.md)).

O bancă (BANK) are nevoie de ancora FR Y-9C. Pilotul nu are Y-9C istoric (decizia utilizatorului,
2026-12-11), așa că băncile rămân nescorate cu `MISSING_REGULATORY_ANCHOR`, ca o bancă din producție
fără fapte reglementare, și apar separat în raportul de acoperire
([dovezi](evidence/p4/README.md#profilurile-istorice-ale-membrilor-2026-12-14)).

`quant_research.sector_history` dă sectorul GICS al membrilor la fiecare sfârșit de lună (pasul 3
al pilotului). Regula este cea din producție, aplicată listei valabile în acea lună: un membru S&P
500 ia sectorul din lista S&P, iar un membru doar din Nasdaq-100 îl ia din tabelul Nasdaq-100 sau
dintr-o revizuire locală.

- **Descărcarea (`fetch`).** Se citește istoricul a trei pagini: lista S&P 500, lista Nasdaq-100
  (mult timp o redirecționare) și articolul Nasdaq-100, care a ținut tabelul componenței înaintea
  listei. Pentru fiecare sfârșit de lună se alege revizia salvată înainte de sfârșitul zilei, ora
  New York-ului. Conținutul se descarcă în loturi, cu SHA-256 per răspuns. O revizie S&P fără tabel
  utilizabil cedează locul ultimei revizii utilizabile dinaintea ei.
- **Verificarea (`check`).** Membrul se caută întâi în lista lunii: după CIK, apoi după simbol.
  Dacă lipsește din ea, se caută în cea mai recentă listă anterioară care îl conține. O listă
  anterioară se potrivește după CIK sau, după simbol, numai în perioada de membru a companiei,
  pentru că simbolul putea aparține altei companii (SanDisk, SNDK).

  Golurile cer o revizuire datată în `infrastructure/reference-data/sector-history-reviews.json`.
  O corectură (`CORRECTION`) înlocuiește o eroare de editare din listă numai pentru lunile ei.
  Raportul arată:
  - sursele și vechimea listelor folosite;
  - schimbările de sector și pe cele anulate în cel mult două luni;
  - diferențele față de tabelul Nasdaq-100;
  - comparația cu instantaneele de producție.
- **Importul (`import`).** Scrie o colecție imuabilă în V039 ([Database](DATABASE-MIGRATIONS.md)).

Numele de sector rămân cele din vremea respectivă: Telecommunication Services până în 2018-09 și
Real Estate din 2016 ([dovezi](evidence/p4/README.md#sectoarele-istorice-ale-membrilor-2026-12-14)).

`quant_research.historical_scores` construiește, pentru fiecare sfârșit de lună (pasul 5 al
pilotului), secțiunea transversală a membrilor, în contractul `scoring-inputs.sql`. O pregătește și
o scorează prin aceleași funcții ca o publicație (implicit modelul 1.7.0; `--model` pentru evaluarea
pilotului).

- **Datele:** vin din colecțiile de cercetare V035–V039, prin `sql/historical-inputs.sql`.
- **Momentul:** regula lunară din producție. Data scorului este ultima sesiune a lunii, iar
  cutofful de cunoaștere este cu 30 de minute înaintea deschiderii următoare. Prețurile se
  ajustează la data sesiunii următoare.
- **Ce se cunoaște la cutoff:** urmează politica de disponibilitate:
  - o valoare SEC, de la acceptarea raportării;
  - o bară, de la închidere + 16 minute;
  - sectorul, din ultimul sfârșit de lună cunoscut.
- **Profilul:** este SIC-ul din antetul ultimei raportări (V038).
- **Membrii:** sunt titlurile (liniile de preț) în vigoare la data scorului. Clasa principală a unui
  emitent cu mai multe titluri este fixată în
  `infrastructure/reference-data/historical-primary-classes.json`.
- **Faptele:** vin din raportările depuse în ultimii 5 ani, fereastra efectivă a producției.
- **Ce nu există în trecut:** revizuirile din producție (`input_reviews`), problemele de calitate și
  faptele FR Y-9C. O bancă rămâne fără ancoră reglementară.
- **Comenzi:**
  - `build` scrie documentele și scorurile în `local-backups` (au prețuri) și un rezumat fără
    prețuri. Se reia de la ultima lună scrisă.
  - `compare --run-id` reconstruiește secțiunea unei publicații din colecțiile de cercetare și o
    compară rând cu rând.
  - `--sec-mapping` înlocuiește maparea SEC a modelului într-un experiment.

Rezultatele pilotului și comparațiile sunt în
[dovezi](evidence/p4/README.md#secțiunea-transversală-istorică-2026-12-14).

`quant_research.historical_returns` calculează randamentele ulterioare ale acestor scoruri și scrie
panoul pentru validator (pasul 6 al pilotului).

- **Intervalele:** semnalul este cutofful de cunoaștere, iar execuția este deschiderea care îi
  urmează. Poziția se ține până la execuția lunii următoare. `forward_6m` merge până la execuția de
  peste șase luni.
- **Randamentul:** este total, din deschiderile brute și factorii V037. Dividendele se reinvestesc la
  ex-date. Costurile le aplică validatorul.
- **Ieșirile:** un titlu care dispare se evaluează la ultima închidere tranzacționată. Suma rămâne
  în numerar, fără dobândă, până la capătul intervalului.
  - Fiecare ieșire cere o dovadă: o acțiune terminală Alpaca sau o revizuire cu 8-K-ul emitentului,
    în `infrastructure/reference-data/historical-exit-reviews.json`.
  - Ultima închidere se compară cu termenii fuziunii. O diferență de peste 2% cere o explicație.
  - O companie închisă de autorități (revizuire `FAILURE`, cu declarația autorității) se evaluează la
    zero, nu la ultima închidere de la bursă.
  - O ieșire fără dovadă oprește construcția.
- **Cine lipsește din panou:** băncile (fără FR Y-9C istoric), titlurile nescorate și cele fără
  tranzacție la execuție. Toate sunt numărate în `coverage.json` și în `expected_count`, în afară de
  bănci, care sunt numai în raport.
- **Comenzi:**
  - `build --scores <director> --output <director>` scrie `panel.csv`, `coverage.json` și
    `evidence.json`. Panoul are randamente și capitalizări, deci rămâne în `local-backups`.
  - `placebo --panel <director>` rulează validatorul cu scorurile înlocuite de un hash. Verifică
    fluxul fără să arate rezultatele modelului.

`quant_research.cash_formula` calculează și testează formula de numerar (candidatul 2.0.0 din P5), separat de modelul
publicat. Citește numai fișiere locale: pachetele SEC, secțiunile stocate de `historical_scores` și panoul de randamente.

- **Scorul:** media a două percentile din interiorul sectorului, numerarul produs și creșterea redusă a capitalului. Se
  aplică numai companiilor generale, cu clasa principală. O companie căreia îi lipsește un număr nu primește scor.
- **Comenzi:**
  - `scores` scrie scorurile, fără să citească vreun randament.
  - `shuffle` dă fiecare scor altei companii din același sector, pentru verificarea testului.
  - `test` leagă scorurile de panou și scrie raportul, cu verdictul din protocol. Nu înlocuiește un raport existent.

Testată o singură dată pe 2017–2022, formula are un rezultat nedecis și nu este publicată. Ipoteza, protocolul și
rezultatul sunt în [formula de numerar](evidence/p5/cash-formula.md).

`quant_research.cash_tracking` urmărește aceeași formulă, neschimbată, lună de lună, lângă modelul publicat. Numai citește baza
și nu face parte din publicarea lunară.

- `save --month <YYYY-MM>` dă scoruri companiilor din publicația lunii și scrie clasamentul o singură dată, înainte de primul
  preț la care s-ar putea cumpăra. Rulată din nou, verifică numai că se poate reface identic.
- `preview --run-id <uuid>` arată câte companii ar primi scor, fără să salveze.
- `report` compară cele două clasamente pe lunile complete și aplică regula de înlocuire la verificările fixate dinainte
  ([reguli](evidence/p5/cash-tracking.md)).

Datele locale și fixture-urile sintetice nu acoperă încă acest istoric.
Rapoartele de diagnostic nu aprobă modelul; starea rămâne
`FROZEN_RESEARCH_HYPOTHESIS` / `NOT_EVALUATED`.

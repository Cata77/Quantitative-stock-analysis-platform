# Formula de numerar pe companiile medii: verificarea de fezabilitate (2026-12-17)

Întrebarea din [ROADMAP](../../ROADMAP.md): se poate testa [formula de numerar](cash-formula.md) 2.0.0, neschimbată, pe
companiile medii, pe 2017–2022, numai din surse gratuite (SEC, Alpaca, Wikipedia)? Verificarea citește sursele și numără.
Nu leagă niciun scor de randamente, nu atinge baza de date și nu schimbă nimic în aplicație.

## Pe scurt

**Da, numai pentru S&P MidCap 400, cu muncă de reconstituire de mărimea celei din P4 și cu o șansă modestă de răspuns
clar.**

- **Universul.** Varianta din studiu (locurile 501–1500 după capitalizare) nu se poate reconstitui gratuit. Lista S&P 600 de pe
  Wikipedia este greșită înainte de 2021-03. Rămâne **S&P 400**, cu aproximativ 300 de companii generale pe lună. Componența ei
  se poate reconstitui, dar sursa are lipsuri care cer revizuiri.
- **Raportările, prețurile, sectoarele și profilurile** se obțin cu uneltele din P4. Sunt aproximativ 570 de emitenți noi.
- **Șansa ca testul să treacă de t ≥ 2,** dacă efectul există: aproximativ 10–50% înainte de costuri, după mărimea efectului.
  Pentru comparație, urmărirea lunară are 28% în cinci ani.
- **Decizia aparține utilizatorului.** Lucrul ar începe după publicația din decembrie, cu un protocol scris înainte.

## Ce cere un test corect

| Piesa | Regula proiectului | Sursa gratuită | Starea |
|---|---|---|---|
| Universul la fiecare dată | Membrii de atunci, inclusiv cei ieșiți ulterior | Wikipedia, S&P 400 | Reconstituibil, cu revizuiri (mai jos) |
| Raportările | Valori cunoscute de la acceptarea în EDGAR | SEC submissions + companyfacts | `quant_research.sec_history`, neschimbat |
| Prețurile și acțiunile corporative | Bare brute, acțiuni corporative verificate | Alpaca, din 2016-01 | Există pentru eșantion; identitatea se leagă prin CIK/CUSIP |
| Ieșirile | Randamentul până la ieșire, cu dovadă | Alpaca + 8-K de pe EDGAR | Revizuiri, ca în P4 |
| Sectorul | GICS valabil la data scorului | Reviziile listei S&P 400 | Disponibil; parserul trebuie extins |
| Profilul | SIC din antetele SEC | SEC submissions | `quant_research.sec_profiles`, neschimbat |

## Universul

### De ce nu locurile 501–1500

Studiul din 2015 a folosit companiile americane de pe locurile 501–1500 după capitalizare. Pentru a le reconstitui la fiecare
dată ar trebui lista tuturor acțiunilor listate, inclusiv a celor delistate, cu identitatea fiecăreia. Nicio sursă gratuită nu
o dă:

- SEC nu păstrează istoricul tickerelor;
- Alpaca identifică titlurile după simbol, iar simbolurile se refolosesc.

În P4, legarea identității a cerut revizuiri pentru aproximativ 1.000 de intervale ale S&P 500 și Nasdaq-100. Pentru toate
acțiunile listate ar fi de câteva ori mai mult. Varianta nu este practică fără o sursă plătită.

### S&P 600

Lista Wikipedia există abia din 2018-08. Până în 2021-03 are 444–1.061 de rânduri în loc de ~600. Pagina păstra companii
ieșite din indice și a fost curățată în 2021-02/03. Indicele nu se poate reconstitui pentru 2017–2022.

### S&P 400

Lista Wikipedia are revizii în toată perioada, cu coloanele GICS și CIK. Pagina are și un tabel datat al schimbărilor, cu
motive.

| Măsura | Rezultat |
|---|---|
| Liste de sfârșit de lună citite, 2016-12 – 2022-12 | 73 din 73, între 396 și 401 membri |
| Schimbări datate în tabel | ~50 pe an în 2016–2022; 298 în 2017–2022 |
| Motivele celor 298 | 92 de achiziții sau fuziuni, 57 de mutări în S&P 500, 17 în S&P 600, 42 fără motiv |
| Tickere distincte, 2016-12 – 2022-12 | 724; 156 apar deja în istoricul S&P 500 / Nasdaq-100, deci ~570 noi |

**Nicio sursă nu este singură point-in-time.**

- **Lista a fost actualizată în salturi.** Schimbările lunare au fost +75/−75 în 2017-01, +40/−39 în 2019-09 și +47/−47 în
  2020-12. Alte 15 luni nu au nicio schimbare. Un indice cu ~50 de schimbări pe an nu stă luni întregi neschimbat, deci lista a
  rămas în urmă și a fost recuperată ulterior.
- **Tabelul schimbărilor are lipsuri.** Refacerea înapoi pornește de la lista din 2022-11. Fiecare schimbare datată se anulează,
  apoi rezultatul se compară cu listele mai vechi:

  | Lista din | Membri refăcuți | Membri în listă | Numai în refacere | Numai în listă |
  |---|---|---|---|---|
  | 2022-11-28 | 401 | 401 | 1 | 1 |
  | 2022-03-29 | 401 | 400 | 8 | 7 |
  | 2021-07-25 | 402 | 400 | 15 | 13 |
  | 2020-11-23 | 405 | 400 | 65 | 60 |
  | 2019-11-10 | 405 | 401 | 32 | 28 |
  | 2019-01-21 | 408 | 400 | 41 | 33 |
  | 2018-05-20 | 411 | 400 | 37 | 26 |
  | 2017-08-31 | 413 | 400 | 41 | 28 |

  Refacerea urcă la 413 membri, deci lipsesc ieșiri din tabel. Diferențele mari din 2020 vin și din lista rămasă în urmă.
  Tickerele schimbate apar ca diferențe în ambele coloane.

**Reconstituirea cere metoda din P4:** tabelul schimbărilor, listele lunare, barele Alpaca (ultima și prima tranzacție) și
CIK-ul din SEC, cu o revizuire pentru fiecare diferență neexplicată. Diferențele afectează zeci până la peste o sută de nume.
Datele sunt mai puțin sigure decât la S&P 500: o ieșire nedatată se poate fixa doar între două liste.

## Prețurile

Pe un eșantion de 40 de titluri ieșite din S&P 400 în 2017–2020 (ales cu sămânța 1), cu bare lunare brute `feed=sip`:

- **toate 40 au tranzacții la Alpaca;**
- **titlurile achiziționate** se opresc în luna ieșirii (CLC, EQY, ENH, BEAV, WNR, PVTB, HSNI, DST, LHO, MBFI, ARRS, LPT și altele);
- **3 au identitatea de verificat:**
  - NE are tranzacții abia din 2021-06, adică noua Noble, după falimentul celei vechi;
  - SPN apare numai între 2019-12 și 2020-09;
  - CZR se tranzacționează continuu, dar din 2020-07 este Eldorado, care a preluat Caesars și numele ei.

Problemele sunt cele cunoscute din P4: tickere refolosite și schimbări de simbol absente la Alpaca. Se rezolvă prin legarea
fiecărui interval de CIK și CUSIP (`quant_research.membership_identity`). Cele 92 de achiziții cer, ca în P4, o dovadă a
ieșirii: acțiunea terminală Alpaca sau un 8-K.

## Raportările, sectoarele și profilurile

- **SEC:** pipeline-ul din P4 descarcă orice CIK. Cei 773 de emitenți din P4 au ocupat 231 MB, iar importul a durat ~15 minute.
  Pentru ~570 de emitenți noi, ordinul de mărime este același. Importul rulează singur, cu limita de memorie a containerului,
  ca în P4.
- **Sectoare:** toate reviziile listei S&P 400 au GICS. `quant_research.sector_history` citește acum numai paginile S&P 500 și
  Nasdaq-100. Antetele vechi ale listei S&P 400 („GICS Economic Sector”, „SEC filings”) cer extinderea parserului.
- **Profiluri:** SIC din antetele SEC, cu `sec-sic-profiles-v2`. Formula exclude companiile financiare, așa cum o face deja.
  În S&P 400, Financials și Real Estate sunt 91–105 din 400, deci rămân aproximativ 300 de companii generale pe lună.

## Cât poate arăta testul

Studiul din 2015 dă, pentru locurile 501–1500, un Sharpe anual de 0,88–1,1 înainte de costuri, pentru primul indicator. Pe 6
ani, t-ul așteptat este Sharpe × √6.

Cu S&P 400 sunt ~300 de companii generale, nu ~1.000, deci zgomotul crește. În testul pe companiile mari, riscul comun
reprezenta cam 65% din varianța diferenței: 6,8% pe an real, față de 4,0% la scorurile amestecate. Dacă proporția se păstrează,
Sharpe-ul scade cu ~26%. Dacă tot zgomotul ar fi specific companiilor, ar scădea cu ~45%.

| Efectul real | 1.000 de companii (studiul) | S&P 400, risc comun 65% | S&P 400, numai zgomot specific |
|---|---|---|---|
| Cel publicat | 56–76% | 34–50% | 21–30% |
| Jumătate | 18–26% | 11–16% | 8–10% |

Cifrele sunt orientative. Sunt înainte de costuri, iar costurile sunt mai mari la companiile medii. Studiul a măsurat doar
primul indicator, nu formula întreagă.

Un rezultat pozitiv ar privi companiile medii. Clasamentul publicat acoperă acum S&P 500 și Nasdaq-100, deci folosirea formulei
ar cere și o decizie despre univers.

## Licențe

- Wikipedia este sub CC BY-SA 4.0.
- SEC este public.
- Alpaca permite cercetarea personală, fără redistribuirea datelor
  ([termenii verificați în P4](../p4/README.md#termenii-alpaca-pentru-cercetarea-istorică-2026-12-10)). Nicio valoare de preț nu
  intră în Git.

## Ce ar urma, dacă decizi testul

După publicația din decembrie și fără să atingă colectorul sau modelul publicat:

1. **Protocolul,** scris și comis înaintea oricărui randament: universul S&P 400 la data scorului, formula 2.0.0 neschimbată,
   aceleași condiții ca la testul pe companiile mari, o singură rulare.
2. **Componența S&P 400:** descărcarea fixată, reconstituirea, verificarea cu Alpaca și CIK/CUSIP, plus revizuirile.
3. **Raportările SEC** pentru emitenții noi, apoi sectoarele și profilurile.
4. **Prețurile și ieșirile,** cu revizuirile 8-K.
5. **Testul,** o singură dată.

Efortul seamănă cu pașii 1–6 ai pilotului P4, cu mai multe revizuiri de componență. Câștigul este reutilizarea codului din P4.

## Reproducere

```powershell
$env:PYTHONPATH = "research-engine/src"
.\research-engine\.venv\Scripts\python.exe Documentation/evidence/p5/midcap_feasibility.py local-backups/p5/midcap-feasibility infrastructure/.env > local-backups/p5/midcap-feasibility/report.json
```

Scriptul fixează revizia `1391183195` a listei S&P 400 (2026-12-12), din care citește tabelul schimbărilor. Listele de sfârșit de
lună sunt reviziile valabile la fiecare cutoff, ca în `sector_history`. Numărul tickerelor deja cunoscute vine dintr-o
interogare a tabelului `research.membership_periods`.

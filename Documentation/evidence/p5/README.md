# P5 — Dovezi

## Ipoteza pentru modelul următor (2026-12-16)

Propunere pentru un candidat **1.11.0**. Nu este aprobată și nu este implementată. A fost scrisă după
[evaluarea 1.10.0 pe 2017–2022](../p4/README.md#evaluarea-pe-2017-2022-cu-1100-2026-12-16), care nu a arătat
putere predictivă. Analiza de mai jos folosește numai scoruri. Niciun randament nu a fost citit și nicio
variantă nu a fost evaluată.

### Pe scurt

Când unei companii îi lipsesc date, modelul dă ponderea lor componentelor rămase. Un scor din puține date
devine astfel mai extrem decât unul complet și ocupă vârful și coada clasamentului. Ipoteza este că rangul ar
fi mai corect dacă **o componentă lipsă nu și-ar transfera ponderea**.

### Problema, măsurată

72 de luni (2017–2022), 35.986 de scoruri 1.10.0, fără bănci:

| Scoruri | Parte din total | Abaterea standard a scorului | Parte din top 20 |
|---|---|---|---|
| Numai Momentum (un indicator) | 18,4% | 0,90 | 45,3% |
| Parțiale | 74,3% | 0,54 | 52,6% |
| Complete (șapte indicatori) | 7,2% | 0,39 | 2,0% |

- **Scorul se împrăștie mai mult cu cât știm mai puțin:** de la 0,39 cu șapte indicatori la 0,90 cu unul.
- **Momentum are 20% într-un scor complet și 100% într-unul fără Value și Quality.**
- **În producție**, publicația `c8a1f026` (2026-12-08) are 115 scoruri numai din Momentum din 511, iar 5 sunt în top
  20. Niciunul dintre cele 17 scoruri complete nu este în top 20.

### De ce redistribuirea nu este justificată

A da ponderea unei familii lipsă celorlalte presupune că ea ar fi arătat la fel ca ele. Corelațiile medii dintre
indicatorii normalizați spun altceva:

| Corelația medie | 2017–2022 | 2017–2019 | 2020–2022 |
|---|---|---|---|
| Între indicatori din familii diferite | −0,05 | −0,06 | −0,04 |
| În interiorul Value | 0,26 | 0,27 | 0,26 |
| În interiorul Quality | 0,27 | 0,29 | 0,24 |

- **Între familii** corelația este aproape zero: un Momentum bun nu spune nimic despre Value. Cea mai bună
  estimare pentru o familie necunoscută este media grupului, adică nicio contribuție.
- **În interiorul unei familii** corelația este mică, dar pozitivă: un indicator spune ceva despre ceilalți doi,
  însă nu totul.

### Regula propusă

```text
Scor = 0,50 × c(Value) × Value + 0,30 × c(Quality) × Quality + 0,20 × Momentum
```

- O familie fără niciun indicator nu contribuie, iar ponderea ei **nu** se redistribuie.
- `c` depinde de câți indicatori are familia: **0,5** pentru unul, **0,8** pentru doi, **1** pentru trei.
- Factorii vin dintr-o singură corelație, ρ = 0,25 (valorile măsurate, rotunjite):
  `c(k) = k(1 + 2ρ) / (3(1 + (k − 1)ρ))`. Este valoarea așteptată a mediei celor trei indicatori când se cunosc k.
- Un scor complet rămâne exact cel de azi. Formulele, ponderile 50/30/20, normalizarea și datele nu se schimbă.

**Nu înseamnă că o valoare lipsă devine zero.** Valoarea rămâne lipsă, cu motivul ei, iar scorul rămâne etichetat
parțial. Se schimbă doar cât de departe de medie poate ajunge un scor din puține date.

### Ce s-ar schimba în clasament

| | 1.10.0 | Regula propusă |
|---|---|---|
| Abaterea standard, un indicator → șapte | 0,90 → 0,39 | 0,18 → 0,39 |
| Top 20: numai Momentum | 45,3% | 0,3% |
| Top 20: scoruri complete | 2,0% | 14,0% |
| Cea mai bună cincime: numai Momentum | 27,5% | 9,1% |
| Cea mai slabă cincime: numai Momentum | 30,8% | 7,4% |
| Corelația rangurilor cu 1.10.0 | 1 | 0,93 |

**Consecința de acceptat:** REIT-urile și asigurătorii, scorați numai din Momentum, ar sta aproape mereu la mijlocul
clasamentului, cât timp nu au formule proprii (P3). Companiile cu raportări mai complete ar ajunge mai ușor la
extreme.

### Alternativele respinse

- **Numai scoruri complete:** 23–53 de companii pe lună. Prea puține.
- **Fiecare indicator lipsă valorează zero contribuție** (ρ = 0): ignoră legătura dintre indicatorii aceleiași familii.
- **Estimarea cu toată matricea de corelații:** mai exactă, dar greu de explicat. Regula propusă are o corelație a
  rangurilor de 0,95 cu ea, față de 0,86 la 1.10.0.
- **Schimbarea ponderilor 50/30/20:** semnele familiilor s-au inversat între 2017–2019 și 2020–2022, deci orice
  alegere ar fi potrivire pe trecut.

### Ce știm deja împotriva ipotezei

- **Regula nu creează informație.** Pe 2017–2022, nicio familie nu are IC-ul semnificativ. Dacă indicatorii nu prezic
  nimic, o combinare mai bună nu ajută.
- **Un indiciu contrar:** fără scorurile numai din Momentum, IC-ul lui 1.10.0 rămâne la fel de slab (−0,030 față de
  −0,031).
- **Un indiciu favorabil, dar slab:** scorurile complete au avut IC +0,065 (t = 1,46), pe un grup mic.
- **Ipoteza a fost formulată după ce aceste cifre au fost văzute.** Argumentul ei este comparabilitatea, nu ele.

Așteptarea onestă: clasamentul devine mai ușor de apărat ca descriere; este mai probabil să nu treacă pragurile de
performanță decât să le treacă.

### Testul propus

Se fixează înaintea oricărei rulări. Ar fi a doua evaluare pe 2020–2022 și a cincea pe 2017–2019.

1. **Construcția:** 1.11.0 are manifest, fixture-uri și înghețare noi. Scorurile celor 72 de luni se recalculează din
   inputurile existente. Scorurile complete trebuie să iasă identice cu 1.10.0.
2. **O singură rulare** pe dezvoltare (`P4_CALENDAR_V1`), cu regula de mai sus, fără alte valori pentru ρ sau `c`.
3. **Ipoteza este susținută** dacă diferența lunară de IC pe 6 luni față de 1.10.0, pe aceleași titluri, este pozitivă cu
   t ≥ 2 pe 2017–2022 și are același semn pe 2017–2019 și pe 2020–2022.
4. **Modelul merge la validare** numai dacă trece și pragurile existente (IC ≥ 0,02, t ≥ 2 și celelalte).
   O îmbunătățire față de 1.10.0 nu ajunge, pentru că 1.10.0 este sub zero.
5. **Dacă nu trece:** nu se mai încearcă variante de combinare pe 2017–2022.

**Cât poate arăta testul.** Cu zgomotul măsurat la 1.10.0 (eroarea standard a IC-ului de 0,019), pragul t ≥ 2 cere un IC
observat de cel puțin 0,038:

| IC real al modelului | Probabilitatea de a trece t ≥ 2 |
|---|---|
| 0,02 | 17% |
| 0,03 | 34% |
| 0,05 | 74% |

Un model bun poate deci pica din cauza istoricului scurt. Validarea pe 24 de luni va fi și mai puțin precisă, deci pragul
ei trebuie discutat înainte de deschidere.

### Deciziile utilizatorului

- [ ] Se implementează și se testează 1.11.0 după acest protocol?
- [ ] Dacă testul nu arată performanță, se adoptă totuși regula în producție numai pentru comparabilitate? Recomandare:
  decizia se ia separat, după publicația din decembrie.

### Reproducere

```powershell
.\research-engine\.venv\Scripts\python.exe Documentation/evidence/p5/partial_scores.py local-backups/p4/scores/dev-1.10.0-20261216
```

Rezultatul este în [partial-scores-20261216.json](partial-scores-20261216.json). Scriptul refuză luni de după 2022 și nu
citește panoul de randamente.

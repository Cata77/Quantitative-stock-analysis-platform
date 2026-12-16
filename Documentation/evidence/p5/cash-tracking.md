# Urmărirea lunară a formulei de numerar

Aprobată de utilizator pe 2026-12-16. Regulile de mai jos au intrat în Git înainte de prima lună urmărită, decembrie 2026.

## Pe scurt

- **Aplicația nu se schimbă.** Publică și afișează în continuare formula curentă, azi 1.7.0.
- **[Formula de numerar](cash-formula.md) 2.0.0 merge în paralel, numai pentru comparație.** După fiecare publicație
  lunară, clasamentul ei se salvează separat, înainte să existe randamentele lunii.
- **Fără bani reali.** Niciuna dintre formule nu este un semnal de cumpărare.
- **Înlocuirea urmează [o regulă fixată dinainte](#regula-de-înlocuire)**, nu câteva luni bune.

## Ce se salvează

Comanda `save` dă un scor companiilor generale din publicația lunii, cu formula testată, neschimbată:

- **Datele:** ultimul pachet SEC colectat până la cutoff-ul publicației și raportările depuse până la data scorului. Nu se
  descarcă nimic.
- **Termenul:** închiderea primei sesiuni de după cutoff, adică primul preț la care s-ar putea cumpăra. Pentru decembrie este
  2027-01-04, ora 23:00 în România. După termen, comanda refuză, iar luna nu se mai urmărește.
- **O singură dată:** clasamentul salvat nu se înlocuiește. O rulare ulterioară verifică numai că se poate reface identic.
- **Oprire:** dacă sub 90% dintre companiile generale primesc scor, nu se salvează nimic.

Fișierul `local-backups/monthly/<lună>/cash-ranking-<publicație>.json` conține scoruri, fără prețuri. Amprenta lui (SHA-256) se
trece în [tabelul lunilor](#luni-urmărite), ca dovadă că nu s-a schimbat după aceea.

## Cum se compară

Raportul folosește numai lunile cu clasament salvat și randamente complete:

- **Aceleași companii:** cele clasate de ambele formule, cu preț la începutul și la sfârșitul perioadei.
- **Aceleași prețuri și aceeași perioadă** ca pagina Randament: de la închiderea primei sesiuni de după cutoff până la ultima
  închidere a lunii următoare.
- **Aceeași măsură ca la test:** cincimi cu ponderi egale, refăcute lunar, cu un cost de 10 bps din valoarea fiecărei tranzacții.
  La formula curentă, cincimea se ia după rangul publicat, între companiile comune.
- **Piața:** piața americană a lui [Ken French][french], cu date zilnice publice, între aceleași două închideri. Datele apar cu o
  întârziere de circa șase săptămâni.

## Regula de înlocuire

Formula de numerar poate înlocui formula curentă numai dacă are și dovada, și confirmarea.

1. **Dovada** vine dintr-una dintre aceste două surse:
   - **Urmărirea:** diferența dintre cea mai bună și cea mai slabă cincime, după costuri, are t ≥ 2,1. Se verifică numai după 24,
     36, 48 și 60 de luni complete.
   - **Un test istoric nou,** pe date nefolosite și cu protocolul scris înainte, urmat de validarea pe 2023–2024.
2. **Confirmarea:** pe lunile urmărite, minimum 12, cea mai bună cincime, după costuri, aduce în medie mai mult decât cea a
   formulei curente și mai mult decât piața.

Altfel nu se schimbă nimic, oricât de bune ar fi câteva luni. Urmărirea se încheie dacă dovada lipsește după 60 de luni sau dacă un
test istoric nou respinge formula.

Regula permite înlocuirea, dar decizia rămâne a utilizatorului. Banii reali sunt o decizie separată.

### De ce aceste praguri

- **Câteva luni înșală.** După 6 luni, o formulă fără nicio valoare poate arăta orice diferență între −1,6% și +1,6% pe lună,
  numai din noroc.
- **Pragul este 2,1, nu 2,** pentru că verificăm de patru ori. Așa, o formulă fără valoare trece în total în 5% din cazuri.
- **t este cel simplu,** nu cel din testul istoric. Pe puține luni, acela ar lăsa să treacă 12% dintre formulele fără valoare.

Urmărirea singură răspunde încet. Șansa de a aduna dovada, dacă formula chiar are valoare
([simulare](tracking_rule.py)):

| Diferența reală dintre cincimi | După 24 de luni | 36 | 48 | 60 |
|---|---|---|---|---|
| 0,31% pe lună, ca în 2005–2016 | 11% | 17% | 23% | 28% |
| 0,15% pe lună, jumătate | 5% | 8% | 11% | 13% |

Rolul ei principal este deci confirmarea: arată cum merge formula pe luni pe care nu le-a văzut nimeni. Un răspuns mai rapid
cere un test istoric nou.

## Cum se rulează

```powershell
$env:PYTHONPATH = 'research-engine/src'; $python = '.\research-engine\.venv\Scripts\python.exe'
# Imediat după publicația lunii, înainte de termen. A doua oară numai verifică.
& $python -m quant_research.cash_tracking save --month 2026-12
# După publicația următoare, care aduce prețurile lunii. --market este opțional.
& $python -m quant_research.cash_tracking report --market <F-F_Research_Data_Factors_daily_CSV.zip>
```

Comenzile numai citesc baza de date și nu fac parte din `monthly run`, deci nu pot întârzia sau opri o publicație. Arhiva pieței
se descarcă de pe pagina lui [Ken French][french]. Seriile lunare ale grupelor rămân locale.

## Verificări înainte de prima lună (2026-12-16)

Niciun randament al formulei de numerar din 2023–2026 nu a fost citit.

| Verificare | Rezultat |
|---|---|
| Programul formulei | Aceeași amprentă ca la test. Un test automat cade dacă se schimbă |
| Faptele din pachetele SEC ale bazei, față de fișierele testului, până la 2022-12-31 | Identice la 515 din 515 companii |
| Scorurile din bază, față de a doua implementare pe fișiere, la 2026-12-01 | 388 din 388 identice |
| Probă pe publicația `c8a1f026` (08.12), numai scoruri | 388 din 409 companii generale (94,9%) |
| Prețurile raportului, pe clasamentele deja publicate (30.09 și 30.10) | Aceeași medie ca `research.monthly_performance()` |
| Bază de date temporară | Salvarea, refacerea, termenul depășit și raportul, pe o publicație de probă |

Cele două formule aleg companii diferite. Corelația rangurilor este 0,47, iar din cea mai bună cincime a formulei de numerar (78 de
companii comune) numai 27 sunt și în cea a formulei 1.7.0.

## Luni urmărite

| Data scorului | Publicația | Salvat la | Companii cu scor | SHA-256 |
|---|---|---|---|---|
| 2026-12-31 | urmează | | | |

## Limite

- Formula acoperă numai companiile generale, 409 din 518. Locul celorlalte se decide înainte de o eventuală înlocuire.
- 14 utilități nu primesc scor, pentru că fluxul SEC nu mai conține rapoartele lor combinate din iulie 2026
  ([dovezi](../p3/README.md#rapoartele-combinate-lipsesc-din-fluxul-sec-din-iulie-2026-2026-12-16)). Nu intră în comparație.
- O companie delistată în timpul lunii nu are preț final și nu intră, ca în pagina Randament.
- Formula curentă nu compară companiile numai în sector, deci diferența dintre cele două include și pariuri pe sectoare.
- Dacă modelul publicat se schimbă, comparația folosește modelul fiecărei luni.
- Scorurile din 2026-12-31 aparțin și perioadei finale închise (2025–2026). Formula fiind înghețată, privirea lor nu schimbă
  nimic, dar lunile urmărite nu intră în niciun test istoric ulterior.
- Costurile nu includ taxele și nici împrumutul titlurilor vândute în lipsă.

[french]: https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html

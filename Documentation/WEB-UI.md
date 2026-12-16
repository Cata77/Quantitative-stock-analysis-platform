# Web UI

Prima versiune utilizabilă a interfeței (P2c, 2026-11-06): React 18 + TypeScript + Vite +
React Router, în [`web-ui/`](../web-ui). Folosește numai backend-ul web (aceleași contracte
din [ENDPOINTS.md](ENDPOINTS.md)); nu are chei de furnizor sau credențiale DB.

Stilul vizual este propriu, de tip spațiu de lucru: temă deschisă (cu variantă închisă după
`prefers-color-scheme`), sidebar de navigare în stânga, antet cu breadcrumb, panou principal
împărțit în secțiuni cu etichete mici, coloană de rezumat în dreapta (publicația, scorul),
accent albastru și contrast AA. Nu folosește siglă, nume, fonturi sau imagini ale altor mărci.

## Rulare

| Mod | Adresă | Cum ajung cererile la API |
|---|---|---|
| Compose (`--profile application`) | `http://127.0.0.1:3000` (`WEB_UI_HOST_PORT`) | nginx servește aplicația și trimite `/auth`, `/screener`, `/portfolio` la `web-backend:8080`, pe aceeași origine |
| Dezvoltare | `npm run dev --prefix web-ui` → `http://127.0.0.1:3000` | proxy-ul Vite spre `http://127.0.0.1:18080` (`WEB_BACKEND_URL`) |

Rutele interfeței nu au voie să coincidă cu prefixele API (`/auth`, `/screener`, `/portfolio`):
de aceea portofoliul este la `/holdings`. nginx trimite `Host` cu port (`$http_host`), altfel
backend-ul tratează `POST`-urile din aceeași origine drept cross-origin și răspunde 403.
CORS (`WEB_ALLOWED_ORIGINS`) rămâne necesar numai pentru un client servit din altă origine.

```powershell
npm ci --prefix web-ui           # instalare blocată (package-lock.json)
npm test --prefix web-ui         # Vitest + Testing Library
npm run build --prefix web-ui    # tsc + build de producție
```

Pe mașina locală, npm 10.2 are un bug la peer-urile opționale (`edgesOut`); instalarea s-a
făcut cu `npx npm@10.9.4 install`. CI și imaginea Docker folosesc Node 20 cu npm mai nou.

## Ecrane

| Rută | Conținut |
|---|---|
| `/login`, `/register` | Cont și autentificare; erorile nu dezvăluie dacă utilizatorul există |
| `/rankings` | Căutare de companii, filtre (instrumente, indice, sector, profil), sortare, paginare, export CSV, contextul publicației |
| `/companies/:id?runId=` | Scoruri, rang și percentilă cu populația lor, factorii (valoare brută, grupul de comparație, contribuție), excluderi, date financiare cu unități și perioade |
| `/performance` | Randamentul publicațiilor lunare: cumulatul primelor 20%, al tuturor și al ultimelor 20%, graficul cumulat și tabelul pe luni, cu link spre fiecare publicație și avertismentul că lunile puține nu dovedesc nimic |
| `/sectors`, `/sectors/:sector?runId=` | Comparația P2b.1: populații, mediane, normalizare, rang în sector, avertismente |
| `/holdings` | Listare, adăugare, editare și ștergere a deținerilor |
| `/about` | Ce înseamnă scorurile, ponderile, limitele și rezultatul testului pe istoric (2017–2022, fără putere predictivă) |

Reguli de afișare:
- Un scor sau o valoare lipsă apare „—”, cu motivul, niciodată 0.
- `Numai momentum` marchează scorurile calculate doar din momentum (profil contabil nesuportat
  sau lipsa datelor Value/Quality); rangul lor global nu se compară cu al scorurilor complete.
- Filtrele, pagina și `runId` stau în URL: navigarea, reîncărcarea și expirarea sesiunii nu le
  pierd, iar paginile și detaliile rămân pe aceeași publicație.
- Exportul CSV parcurge toate paginile filtrului curent, din același `runId`, cu cel mult 1.000
  de rânduri; se oprește dacă publicația se schimbă. Nu include RSI (o cerere per instrument);
  exportul complet cu RSI rămâne utilitarul CLI din [UNIVERSE-EXPORT.md](UNIVERSE-EXPORT.md).

## Sesiune

Tokenul stă numai în `sessionStorage` (se pierde la închiderea tabului), expiră exact la
`expiresAt` (implicit 15 minute) și se șterge la primul 401. API-ul nu are refresh sau logout pe
server: „Deconectare” uită tokenul în browser, fără revocare. După expirare, utilizatorul este
trimis la login și revine la aceeași adresă, cu filtrele păstrate.

## Verificare (2026-11-06)

- 17 teste: sesiune și client (bearer, 401, rețea, 503), formatare (lipsă ≠ 0, motive,
  perioade), filtre din URL, export (escape CSV, neutralizarea formulelor, același run, limită),
  login, revenire după expirare, clasament (momentum-only, excluși, `runId` fixat, filtre),
  stări fără publicație/indisponibil, portofoliu CRUD.
- În Chrome, pe datele reale (`bead056b`), prin containerul nginx: înregistrare și login, clasament
  cu filtre și excluși, pagina companiei, sectorul Financials, adăugarea și editarea unei dețineri.
  Verificarea live a găsit și a corectat trei probleme: `Host` fără port (403 la POST), coliziunea
  rutei `/portfolio` cu API-ul și butonul de meniu vizibil pe desktop.
- 2026-11-24, după redesignul cu sidebar și coloană de rezumat, în Chrome pe `bead056b` prin
  containerul nginx (tema închisă a sistemului): clasament (518 instrumente, `runId` fixat),
  instrumentele excluse și pagina WBD cu motivele și scorurile lipsă „—”, sectorul Financials
  (76 de membri, 13 în grupul de normalizare, avertismente `SMALL_SAMPLE` și fallback), adăugarea,
  editarea și **ștergerea** unei dețineri din UI (dialogul de confirmare acceptat prin script).
  Corectate pe loc: coloana de rezumat trece sub panou sub 1400px, ca tabelul să încapă (la
  1280px tabelul are exact lățimea containerului); scorurile pe familii din tabel sunt numerice,
  fără bare; contrastul butonului principal în tema închisă.
- Nu a fost verificat într-un browser real: layoutul pe mobil. Fereastra maximizată nu a putut fi
  redimensionată, iar încărcarea într-un iframe este blocată corect de CSP (`frame-ancestors`).

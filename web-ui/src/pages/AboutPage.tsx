import { Link } from "react-router-dom";
import { api } from "../api/client";
import { PageHeader } from "../components/Layout";
import { PublicationContext } from "../components/Scores";
import { ErrorState, Loading, useAsync } from "../components/States";

export function AboutPage() {
  const latest = useAsync(() => api.rankings({ size: 1 }), []);
  return (
    <>
      <PageHeader crumbs={[{ label: "Metodologie" }, { label: "Despre scoruri" }]} title="Ce înseamnă un scor">
        Un scor arată unde se află o companie față de altele la o dată dată, pe baza informațiilor cunoscute atunci.
        Nu este o recomandare, iar testul pe istoric nu a arătat că anticipează randamentul.
      </PageHeader>
      <div className="callout" role="note">
        <strong>Ce a arătat testul pe istoric.</strong> Formulele și ponderile au fost testate pe 72 de luni, din 2017 până
        în 2022, numai cu informațiile cunoscute la fiecare dată. Acțiunile cu scor mare nu au avut apoi randamente mai bune
        decât cele cu scor mic. Testul a folosit o versiune de cercetare cu aceleași formule și ponderi ca modelul publicat,
        dar cu date mai complete și fără bănci. Folosește scorul ca descriere a companiei, nu ca semnal de cumpărare.
      </div>
      <div className="grid grid-3">
        <div className="card"><h3>Value · 50%</h3><p className="muted">EBIT / EV, randamentul fluxului de numerar liber și book / market: cât de ieftină este compania față de rezultate și active.</p></div>
        <div className="card"><h3>Quality · 30%</h3><p className="muted">Profit brut / active medii, ROIC și calitatea numerarului: cât de profitabilă și de solidă este activitatea.</p></div>
        <div className="card"><h3>Momentum · 20%</h3><p className="muted">Randamentul ultimelor 12 luni fără ultima lună: tendința prețului.</p></div>
      </div>
      <div className="section grid grid-2">
        <div className="card stack">
          <h3>Cum se compară</h3>
          <p className="muted">Fiecare metrică devine un scor z față de un grup comparabil: sectorul (minimum 10 companii) sau,
            dacă sectorul este prea mic, tot profilul contabil (minimum 20). Valorile extreme sunt limitate.</p>
          <p className="muted">Compozitul este media ponderată a familiilor disponibile. Când lipsesc componente, scorul este
            „parțial”; o componentă lipsă nu este niciodată zero.</p>
          <p className="muted">Asigurătorii, REIT-urile și profilurile neverificate nu au încă formule contabile: sunt scorate
            numai pe momentum, la fel ca băncile fără date de capital. Un scor din puține componente ajunge mai ușor la
            extremele clasamentului, deci rangul lui nu se compară direct cu al celorlalte.
            Vezi <Link to="/sectors">comparația pe sector</Link>.</p>
        </div>
        <div className="card stack">
          <h3>Ce nu face aplicația</h3>
          <p className="muted">Nu recalculează scorurile la filtrare, nu amestecă raportări noi cu scoruri vechi și nu folosește date
            descărcate după momentul publicării. Portofoliul este o evidență; nu calculează profit/pierdere și nu tranzacționează.</p>
          <p className="muted">EBIT / EV și ROIC lipsesc adesea: componentele lor (acțiuni preferențiale, interese minoritare) nu sunt
            raportate de multe companii și nu sunt presupuse zero.</p>
        </div>
      </div>
      <div className="section">
        {latest.error ? <ErrorState error={latest.error} onRetry={latest.reload} />
          : !latest.data ? <div className="card"><Loading /></div>
          : latest.data.run ? <div className="card summary" style={{ maxWidth: 420 }}><PublicationContext run={latest.data.run} freshness={latest.data.freshness}
              ageDays={latest.data.ageDays} maximumAgeDays={latest.data.maximumAgeDays} /></div>
          : <p className="notice">Nu există încă o publicație completă.</p>}
      </div>
    </>
  );
}

export function NotFoundPage() {
  return (
    <div className="card state">
      <h2>Pagina nu există</h2>
      <p><Link to="/rankings">Mergi la clasament</Link></p>
    </div>
  );
}

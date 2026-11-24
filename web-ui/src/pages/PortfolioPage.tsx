import { useState, type FormEvent } from "react";
import { api, ApiError } from "../api/client";
import type { Holding, HoldingInput } from "../api/types";
import { PageHeader } from "../components/Layout";
import { Empty, ErrorState, Loading, useAsync } from "../components/States";
import * as f from "../format";

const EMPTY: HoldingInput = { ticker: "", quantity: "", entryPrice: "", purchasedAt: "" };

function toInput(h: Holding): HoldingInput {
  return { ticker: h.ticker, quantity: String(h.quantity), entryPrice: String(h.entryPrice), purchasedAt: h.purchasedAt.slice(0, 10) };
}

/** Client checks mirror the API's HoldingRequest; the server stays authoritative. */
export function validateHolding(input: HoldingInput, today = new Date()): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!/^[A-Za-z0-9][A-Za-z0-9.-]{0,9}$/.test(input.ticker.trim())) errors.ticker = "Simbol valid, maximum 10 caractere.";
  for (const key of ["quantity", "entryPrice"] as const) {
    const value = input[key].trim();
    if (!/^\d{1,11}(\.\d{1,4})?$/.test(value) || Number(value) < 0.0001) errors[key] = "Număr pozitiv, cel mult 4 zecimale.";
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(input.purchasedAt)) errors.purchasedAt = "Data achiziției este obligatorie.";
  else if (new Date(`${input.purchasedAt}T00:00:00Z`) > today) errors.purchasedAt = "Data nu poate fi în viitor.";
  return errors;
}

export function PortfolioPage() {
  const holdings = useAsync(() => api.holdings(), []);
  const [editing, setEditing] = useState<Holding | null>(null);
  const [form, setForm] = useState<HoldingInput>(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  function startEdit(h: Holding) {
    setEditing(h);
    setForm(toInput(h));
    setErrors({});
    setMessage(null);
  }

  function reset() {
    setEditing(null);
    setForm(EMPTY);
    setErrors({});
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const local = validateHolding(form);
    setErrors(local);
    if (Object.keys(local).length) return;
    setBusy(true);
    try {
      if (editing) await api.updateHolding(editing.id, form);
      else await api.createHolding(form);
      setMessage(editing ? "Deținerea a fost actualizată." : "Deținerea a fost adăugată.");
      reset();
      holdings.reload();
    } catch (e) {
      if (e instanceof ApiError && Object.keys(e.violations).length) setErrors(e.violations);
      else setErrors({ form: e instanceof ApiError ? e.message : "Salvarea a eșuat." });
    } finally {
      setBusy(false);
    }
  }

  async function remove(h: Holding) {
    if (!window.confirm(`Ștergi deținerea ${h.ticker}?`)) return;
    try {
      await api.deleteHolding(h.id);
      setMessage(`Deținerea ${h.ticker} a fost ștearsă.`);
      if (editing?.id === h.id) reset();
      holdings.reload();
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : "Ștergerea a eșuat.");
    }
  }

  const field = (key: keyof HoldingInput, label: string, props: React.InputHTMLAttributes<HTMLInputElement>) => (
    <div>
      <label htmlFor={`holding-${key}`}>{label}</label>
      <input id={`holding-${key}`} value={form[key]} aria-invalid={!!errors[key]}
        aria-describedby={errors[key] ? `holding-${key}-error` : undefined}
        onChange={(e) => setForm({ ...form, [key]: e.target.value })} {...props} />
      {errors[key] && <p id={`holding-${key}-error`} className="field-error">{errors[key]}</p>}
    </div>
  );

  return (
    <>
      <PageHeader crumbs={[{ label: "Cont" }, { label: "Portofoliu" }]} title="Deținerile tale"
        chip={holdings.data ? <span className="chip">{holdings.data.length} poziții</span> : undefined}>
        O evidență a pozițiilor declarate. Aplicația nu calculează încă profit/pierdere și nu plasează ordine la broker.
      </PageHeader>
      <div className="split">
        <div className="panel">
          <div className="panel-section" style={{ paddingBottom: 12 }}>
            <p className="section-label" style={{ marginBottom: 0 }}>Poziții<span className="spacer" /><span className="note">prețuri în USD</span></p>
          </div>
          {message && <div className="panel-section" style={{ paddingTop: 0 }}><p className="notice" role="status">{message}</p></div>}
          {holdings.error ? <div className="panel-section"><ErrorState error={holdings.error} onRetry={holdings.reload} /></div>
            : !holdings.data ? <div className="panel-section"><Loading /></div>
            : holdings.data.length === 0 ? <div className="panel-section"><Empty title="Nicio deținere încă"><p>Adaugă prima poziție cu formularul.</p></Empty></div>
            : (
              <div className="table-wrap">
                <table>
                  <caption className="sr-only">Deținerile tale</caption>
                  <thead>
                    <tr><th scope="col">Simbol</th><th scope="col" className="num">Cantitate</th><th scope="col" className="num">Preț intrare</th>
                      <th scope="col" className="hide-mobile">Data</th><th scope="col"><span className="sr-only">Acțiuni</span></th></tr>
                  </thead>
                  <tbody>
                    {holdings.data.map((h) => (
                      <tr key={h.id}>
                        <td className="symbol">{h.ticker}</td>
                        <td className="num">{h.quantity}</td>
                        <td className="num">{h.entryPrice} USD</td>
                        <td className="hide-mobile">{f.date(h.purchasedAt)}</td>
                        <td className="row" style={{ justifyContent: "flex-end" }}>
                          <button className="button small" onClick={() => startEdit(h)} aria-label={`Editează ${h.ticker}`}>Editează</button>
                          <button className="button small danger" onClick={() => remove(h)} aria-label={`Șterge ${h.ticker}`}>Șterge</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
        </div>
        <aside className="summary">
          <form className="summary-block stack" onSubmit={submit} noValidate aria-label={editing ? "Editează deținerea" : "Adaugă o deținere"}>
            <p className="section-label">{editing ? `Editează ${editing.ticker}` : "Adaugă o deținere"}</p>
            {field("ticker", "Simbol", { autoComplete: "off", maxLength: 10, placeholder: "AAPL" })}
            {field("quantity", "Cantitate", { inputMode: "decimal", placeholder: "10" })}
            {field("entryPrice", "Preț de intrare (USD)", { inputMode: "decimal", placeholder: "195.25" })}
            {field("purchasedAt", "Data achiziției", { type: "date", max: new Date().toISOString().slice(0, 10) })}
            {errors.form && <p className="field-error" role="alert">{errors.form}</p>}
            <button className="button primary block" type="submit" disabled={busy}>{busy ? "Se salvează…" : editing ? "Salvează" : "Adaugă"}</button>
            {editing && <button className="button block" type="button" onClick={reset}>Renunță</button>}
            <p className="summary-note" style={{ textAlign: "center" }}>Serverul validează din nou fiecare poziție.</p>
          </form>
        </aside>
      </div>
    </>
  );
}

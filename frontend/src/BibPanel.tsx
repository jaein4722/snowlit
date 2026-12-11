import { useEffect, useRef, useState } from "react";
import { api, DblpHit, Paper } from "./api";
import { copyText } from "./clipboard";
import { t, tn, type Key } from "./i18n";
import { ask } from "./dialogs";

const LABEL: Record<string, [Key, string]> = {
  dblp: ["bib.status.dblp", "ok"],
  doi: ["bib.status.doi", "ok"],
  arxiv: ["bib.status.arxiv", "pre"],
  manual: ["bib.status.manual", "manual"],
  unresolved: ["bib.status.unresolved", "warn"],
};

export function BibBadge({ status, preprint }: { status: string; preprint?: boolean }) {
  const [label, cls] = LABEL[status] || LABEL.unresolved;
  if (status === "dblp" && preprint) return <span className="badge pre">{t("bib.status.dblpPreprint")}</span>;
  return <span className={"badge " + cls}>{t(label)}</span>;
}

/** [id, name, description key]. Preset names are product terms and stay untranslated. */
export const PRESETS: [string, string, Key][] = [
  ["compact", "Compact", "bib.preset.compact"],
  ["standard", "Standard", "bib.preset.standard"],
  ["extended", "Extended", "bib.preset.extended"],
  ["custom", "Custom", "bib.preset.custom"],
];

/** Toolbar action: copy this paper's BibTeX in a preset (remembered per browser). */
export function CopyBibButton({ paper }: { paper: Paper }) {
  const [preset, setPreset] = useState(() => { try { return localStorage.getItem("snowlit.copyPreset") || ""; } catch { return ""; } });
  const [done, setDone] = useState("");
  const timer = useRef<number>();
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const flash = (msg: string) => { setDone(msg); window.clearTimeout(timer.current); timer.current = window.setTimeout(() => setDone(""), 1600); };
  const b = paper.bib;
  const copy = async () => {
    try {
      const how = await copyText(api.bibText(paper.id, preset || undefined));
      const name = PRESETS.find((p) => p[0] === preset)?.[1] || t("bib.defaultPreset");
      flash(how === "manual" ? t("bib.copyManually") : b.generated ? t("bib.copiedPreset", { preset: name }) : t("bib.copiedManual"));
    } catch { flash(t("bib.fetchFailed")); }
  };
  const tip = !b.raw ? t("bib.tipNone") : b.is_preprint ? t("bib.tipPreprint") : t("bib.tipPublished", { key: b.key || "" });
  return (
    <span className="copybib" title={tip}>
      <button disabled={!b.raw} onClick={copy}>{done || t(b.is_preprint ? "bib.copyPreprint" : "common.copyBibtex")}</button>
      <select value={preset} onChange={(e) => { setPreset(e.target.value); try { localStorage.setItem("snowlit.copyPreset", e.target.value); } catch { /* private mode */ } }} title={t("bib.copyFormat")}>
        <option value="">{t("bib.presetDefault")}</option>
        {PRESETS.map(([k, l, d]) => <option key={k} value={k} title={t(d)}>{l}</option>)}
      </select>
    </span>
  );
}

function HitCard({ hit, action, onAccept, busy }: { hit: DblpHit; action: string; onAccept: () => void; busy: boolean }) {
  return (
    <div className="hit">
      <div className="hit-t">{hit.title}</div>
      <div className="hit-m">{hit.venue} {hit.year}
        {hit.score !== undefined && <> · {t("bib.hit.similarity", { pct: (hit.score * 100).toFixed(0) })}</>}
        {hit.jev_p !== undefined && <> · {t("bib.hit.jev", { pct: (hit.jev_p * 100).toFixed(0) })}</>}
      </div>
      <div className="row">
        <a href={`https://dblp.org/rec/${hit.key}`} target="_blank" rel="noreferrer">{t("bib.hit.viewDblp")}</a>
        <button onClick={onAccept} disabled={busy}>{action}</button>
      </div>
    </div>
  );
}

export default function BibPanel({ paper, onChange }: { paper: Paper; onChange: (p: Paper) => void }) {
  const [raw, setRaw] = useState(paper.bib.raw);
  const [editing, setEditing] = useState(false);
  const [useRawKey, setUseRawKey] = useState(false);
  const [showHist, setShowHist] = useState(false);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);
  useEffect(() => { setRaw(paper.bib.raw); }, [paper.bib.raw]);

  const run = async (label: string, fn: () => Promise<Paper>) => {
    setBusy(label); setErr("");
    try { onChange(await fn()); } catch (e: any) { setErr(e.message); } finally { setBusy(""); }
  };
  const b = paper.bib;
  return (
    <div className="bibpanel">
      <div className="row between">
        <div><BibBadge status={b.status} preprint={b.is_preprint} /> {b.key && <code className="key">{b.key}</code>}</div>
        {b.source_url && <a href={b.source_url} target="_blank" rel="noreferrer">{t("bib.source")}</a>}
      </div>
      <p className="hint">
        {b.status === "dblp" && !b.is_preprint && t("bib.hint.dblp")}
        {b.status === "dblp" && b.is_preprint && t("bib.hint.dblpPreprint")}
        {b.status === "doi" && t("bib.hint.doi")}
        {b.status === "arxiv" && t("bib.hint.arxiv")}
        {b.generated && <>{" "}{t("bib.hint.generated")}</>}
        {b.status === "manual" && t("bib.hint.manual")}
        {b.status === "unresolved" && t("bib.hint.unresolved")}
      </p>

      {b.lookup_error && <div className="notice warn">{t("bib.lookupError", { error: b.lookup_error })}</div>}
      {!!b.render_warnings?.length && <div className="notice soft">{t("bib.renderWarnings", { chars: b.render_warnings.join(" ") })}</div>}
      {b.upgrade_error && <div className="notice warn">{t("bib.upgradeError", { error: b.upgrade_error })}</div>}
      {!!b.source_diff?.length && <div className="notice soft">{t("bib.sourceDiff")}
        {b.source_diff.map((d) => <div key={d.field}><code>{d.field}</code> {t("bib.sourceDiffLine", { dblp: d.dblp, crossref: d.crossref })}</div>)}</div>}
      {b.upgrade && <><h4>{t("bib.upgradeFound")}</h4>
        <HitCard hit={b.upgrade} action={t("bib.replaceWithThis")} busy={!!busy} onAccept={() => run(t("bib.replacing"), () => api.acceptDblp(paper.id, b.upgrade!.key))} /></>}
      {b.candidate && <><h4>{t("bib.candidateTitle")}</h4>
        {(b.candidate as any).reason === "author_mismatch" && <p className="hint">{t("bib.authorMismatch")}</p>}
        {(b.candidate as any).reason === "id_mismatch" && <p className="hint">{t("bib.idMismatch")}</p>}
        <HitCard hit={b.candidate} action={t("bib.samePaper")} busy={!!busy} onAccept={() => run(t("bib.applying"), () => api.acceptDblp(paper.id, b.candidate!.key))} /></>}

      {!!b.alternates?.length && <><h4>{t("bib.alternates")}</h4>
        {b.alternates.map((a) => <HitCard key={a.key} hit={a} action={t("bib.switchToThis")} busy={!!busy}
          onAccept={() => run(t("bib.replacing"), () => api.acceptDblp(paper.id, a.key))} />)}</>}

      {editing ? (
        <>
          <textarea className="bibedit" value={raw} onChange={(e) => setRaw(e.target.value)} spellCheck={false} />
          <label className="check"><input type="checkbox" checked={useRawKey} onChange={(e) => setUseRawKey(e.target.checked)} /> {t("bib.useRawKey")} {b.key && <small className="muted">{tn("bib.keepKey", { key: <code>{b.key}</code> })}</small>}</label>
          <div className="row">
            <button onClick={() => run(t("bib.saving"), () => api.putBib(paper.id, raw, useRawKey)).then(() => setEditing(false))} disabled={!!busy}>{t("common.save")}</button>
            <button className="ghost" onClick={() => { setRaw(b.raw); setEditing(false); }}>{t("common.cancel")}</button>
          </div>
        </>
      ) : (
        <pre className="bibraw">{b.raw || t("bib.empty")}</pre>
      )}
      <div className="row wrap">
        {b.raw && <button onClick={async () => { if (await copyText(b.raw) === "copied") { setCopied(true); setTimeout(() => setCopied(false), 1200); } }}>{t(copied ? "bib.copied" : "common.copy")}</button>}
        {b.key && <button className="ghost" onClick={() => copyText(`\\cite{${b.key}}`)}>{t("bib.copyCite")}</button>}
        {b.key && <button className="ghost" onClick={async () => {
          const k = await ask(t("bib.renamePrompt", { cite: `\\cite{${b.key}}` }), b.key);
          if (k && k !== b.key) run(t("bib.renaming"), () => api.renameKey(paper.id, k));
        }}>{t("bib.renameKey")}</button>}
        <button className="ghost" onClick={() => run(t("bib.resolving"), () => api.resolveBib(paper.id))} disabled={!!busy}>{t("bib.resolve")}</button>
        {b.is_preprint && <button className="ghost" onClick={() => run(t("bib.checkingUpgrade"), () => api.checkUpgrade(paper.id))} disabled={!!busy}>{t("bib.checkUpgrade")}</button>}
        {!editing && <button className="ghost" onClick={() => setEditing(true)}>{t("bib.editRaw")}</button>}
      </div>
      {(busy || err) && <div className={"notice" + (err ? " warn" : "")}>{busy && <span className="spin" />} {busy || err}</div>}

      {!!(b.history?.length || b.key_history?.length) && <>
        <button className="link" onClick={() => setShowHist(!showHist)}>{showHist ? t("bib.historyHide") : t("bib.historyShow", { count: (b.history?.length || 0) + (b.key_history?.length || 0) })}</button>
        {showHist && <div className="history">
          {b.key_history?.slice().reverse().map((h, i) => <div key={"k" + i} className="hint">{tn("bib.historyKeyChange", { date: new Date(h.at * 1000).toLocaleString(), from: <code>{h.from}</code>, to: <code>{h.to}</code> })}</div>)}
          {b.history?.slice().reverse().map((h, i) => (
            <details key={i}><summary className="hint">{t("bib.historyReplaced", { date: new Date(h.replaced_at * 1000).toLocaleString(), source: LABEL[h.status] ? t(LABEL[h.status][0]) : h.status })}</summary>
              <pre className="bibraw">{h.raw}</pre></details>
          ))}
        </div>}
      </>}

      {b.record && b.status !== "manual" && <FieldEditor paper={paper} onChange={onChange} />}
      <MetaEditor paper={paper} onChange={onChange} />
    </div>
  );
}

// Fields a user may correct (the server's bib_store.EDITABLE); identifiers change only through a lookup.
const FIELDS: [string, Key][] = [["title", "bib.f.title"], ["authors", "bib.f.authors"], ["booktitle", "bib.f.booktitle"],
  ["journal", "bib.f.journal"], ["year", "bib.f.year"], ["pages", "bib.f.pages"], ["volume", "bib.f.volume"],
  ["number", "bib.f.number"], ["publisher", "bib.f.publisher"], ["series", "bib.f.series"], ["note", "bib.f.note"]];
const asText = (v: any) => Array.isArray(v) ? v.join(" and ") : (v ?? "");

function FieldEditor({ paper, onChange }: { paper: Paper; onChange: (p: Paper) => void }) {
  const b = paper.bib, ov = b.overrides || {}, rec = b.record || {};
  const [open, setOpen] = useState(false);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [err, setErr] = useState("");
  const edited = Object.keys(ov);
  const changed = edited.filter((f) => ov[f].source_changed !== undefined);
  const save = async (f: string, v: string | null) => {
    setErr("");
    try { onChange(await api.putBibField(paper.id, f, v)); setVals((o) => { const c = { ...o }; delete c[f]; return c; }); }
    catch (e: any) { setErr(e.message); }
  };
  const shown = FIELDS.filter(([f]) => f in ov || asText(rec[f]) !== "" || (f === "booktitle" && rec.type === "inproceedings") || (f === "journal" && rec.type === "article"));
  return <>
    {!!edited.length && <div className="notice soft">{t("bib.editedFields", { fields: edited.join(", ") })}</div>}
    {!!changed.length && <div className="notice warn">{t("bib.sourceChanged", { fields: changed.join(", ") })}</div>}
    {!open ? <button className="link" onClick={() => setOpen(true)}>{t("bib.editFields")}</button> : <div className="metaedit">
      <p className="hint">{t("bib.editFieldsHint")}</p>
      {shown.map(([f, label]) => {
        const cur = f in vals ? vals[f] : asText(f in ov ? ov[f].value : rec[f]);
        return <label key={f}>{t(label)}
          <div className="row">
            <input value={cur} onChange={(e) => setVals({ ...vals, [f]: e.target.value })}
              onKeyDown={(e) => { if (e.key === "Enter" && f in vals) save(f, vals[f]); }} />
            {f in vals && <button onClick={() => save(f, vals[f])}>{t("common.save")}</button>}
            {f in ov && !(f in vals) && <button className="ghost" onClick={() => save(f, null)}>{t("bib.revertField")}</button>}
          </div>
          {f in ov && <small className="muted">{t("bib.fieldWas", { value: asText(ov[f].replaced) || "-" })}</small>}
          {ov[f]?.source_changed !== undefined && <small className="err">{t("bib.fieldSourceNow", { value: asText(ov[f].source_changed) || "-" })}</small>}
        </label>;
      })}
      {err && <div className="notice warn">{err}</div>}
      <button className="ghost" onClick={() => { setOpen(false); setVals({}); }}>{t("common.close")}</button>
    </div>}
  </>;
}

function MetaEditor({ paper, onChange }: { paper: Paper; onChange: (p: Paper) => void }) {
  const [open, setOpen] = useState(false);
  const [m, setM] = useState({ title: paper.title, arxiv_id: paper.arxiv_id, doi: paper.doi });
  useEffect(() => setM({ title: paper.title, arxiv_id: paper.arxiv_id, doi: paper.doi }), [paper.id, paper.title]);
  if (!open) return <button className="link" onClick={() => setOpen(true)}>{t("bib.meta.open")}</button>;
  return (
    <div className="metaedit">
      <label>{t("bib.meta.title")}<input value={m.title} onChange={(e) => setM({ ...m, title: e.target.value })} /></label>
      <label>arXiv ID<input value={m.arxiv_id} onChange={(e) => setM({ ...m, arxiv_id: e.target.value })} /></label>
      <label>DOI<input value={m.doi} onChange={(e) => setM({ ...m, doi: e.target.value })} /></label>
      <div className="row">
        <button onClick={async () => { await api.patchPaper(paper.id, m); onChange(await api.resolveBib(paper.id)); setOpen(false); }}>{t("bib.meta.saveResolve")}</button>
        <button className="ghost" onClick={() => setOpen(false)}>{t("common.close")}</button>
      </div>
    </div>
  );
}

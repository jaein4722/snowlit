import { useEffect, useRef, useState } from "react";
import { api, DblpHit, Match, Paper, Published, PublishedSource } from "./api";
import { copyText } from "./clipboard";
import { t, tn, type Key } from "./i18n";
import { ask } from "./dialogs";
import MatchReview, { needsUser } from "./MatchReview";

const LABEL: Record<string, [Key, string]> = {
  dblp: ["bib.status.dblp", "ok"],
  doi: ["bib.status.doi", "ok"],
  arxiv: ["bib.status.arxiv", "pre"],
  manual: ["bib.status.manual", "manual"],
  imported: ["bib.status.imported", "manual"],  // the user's own .bib entry, kept in the history after an import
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
        {hit.jev_p !== undefined && <> · {t("bib.hit.decision", { pct: (hit.jev_p * 100).toFixed(0) })}</>}
      </div>
      <div className="row">
        <a href={`https://dblp.org/rec/${hit.key}`} target="_blank" rel="noreferrer">{t("bib.hit.viewDblp")}</a>
        <button onClick={onAccept} disabled={busy}>{action}</button>
      </div>
    </div>
  );
}

const SOURCE_NAME: Record<string, string> = { dblp: "dblp", arxiv: "arXiv", crossref: "Crossref", doi: "Crossref" };
const srcName = (s: PublishedSource) => s.source === "decision" ? s.verifier || "" : SOURCE_NAME[s.source] || s.source;
const day = (at: number) => at ? new Date(at * 1000).toLocaleDateString() : "-";

function sourceText(s: PublishedSource): string {
  if (s.answer === "none" && s.kind === "id_mismatch") return t("bib.pub.what.idMismatch", { key: s.dblp_key || "" });
  if (s.source === "decision") {  // the decision model's answer about a candidate code found (accept/veto only)
    if (s.answer === "failed") return t("bib.pub.what.failed", { error: s.lookup_error || "" });
    return t(s.answer === "found" ? "bib.pub.what.verifiedYes" : "bib.pub.what.verifiedNo",
      { doi: s.doi || "", pct: ((s.p || 0) * 100).toFixed(0) });
  }
  if (s.answer === "none") return t("bib.pub.what.none");
  if (s.answer === "failed") return t("bib.pub.what.failed", { error: s.lookup_error || "" });
  switch (s.kind) {
    case "dblp_match": return t("bib.pub.what.dblp", { key: s.dblp_key || "" });
    case "dblp_candidate": return t("bib.pub.what.dblpCandidate", { key: s.dblp_key || "" });
    case "dblp_verified": return t("bib.pub.what.dblpVerified", { key: s.dblp_key || "", verifier: s.verifier || "",
      pct: ((s.p || 0) * 100).toFixed(0) });
    case "doi": return t("bib.pub.what.doi", { doi: s.doi || "" });
    case "journal_ref": return t("bib.pub.what.journalRef", { text: s.text || "" });
    case "comment": return t("bib.pub.what.comment", { text: s.text || "" });
    case "has-preprint": return t("bib.pub.what.hasPreprint", { doi: s.doi || "" });
    case "is-preprint-of": return t("bib.pub.what.isPreprintOf", { doi: s.doi || "" });
    case "has-manuscript": case "is-manuscript-of": return t("bib.pub.what.manuscript", { doi: s.doi || "" });
    default: return t("bib.pub.what.record");
  }
}

const CHECKED: Record<string, Key> = { agrees: "bib.pub.checked.agrees", disagrees: "bib.pub.checked.disagrees",
  unchecked: "bib.pub.checked.unchecked" };

/** The published-version question for a preprint: status, the stage the sources state, what to switch to, and
 * which source said what and when. Nothing switches by itself: the user picks the version. */
function PublishedStatus({ pub, busy, onAccept }: { pub: Published; busy: boolean; onAccept: () => void }) {
  const [open, setOpen] = useState(false);
  const tg = pub.target;
  const asked = Array.from(new Set(pub.sources.map(srcName))).join(", ");
  const errors = pub.sources.filter((s) => s.answer === "failed").map((s) => `${srcName(s)}: ${s.lookup_error || ""}`).join("; ");
  return <>
    {pub.status === "not_found" && <div className="notice soft">{t("bib.pub.notFound", { sources: asked, date: day(pub.checked_at) })}</div>}
    {pub.status === "failed" && <div className="notice warn">{t("bib.upgradeError", { error: errors })}</div>}
    {(pub.status === "confirmed" || pub.status === "candidate") && <>
      <h4>{t(pub.status === "confirmed" ? "bib.upgradeFound" : "bib.pub.candidate")}</h4>
      {pub.status === "candidate" && <p className="hint">{t("bib.pub.candidateHint")}</p>}
      {pub.stage && <p className="hint">{t(pub.stage === "accepted" ? "bib.pub.stage.accepted" : "bib.pub.stage.vor")}</p>}
      {tg?.dblp_key && <HitCard hit={{ key: tg.dblp_key, title: tg.title || "", venue: tg.venue || "", year: tg.year || "" }}
        action={t("bib.replaceWithThis")} busy={busy} onAccept={onAccept} />}
      {tg && !tg.dblp_key && tg.doi && <div className="hit">
        <div className="hit-t">{tg.title || tg.doi}</div>
        <div className="hit-m">{tg.venue} {tg.year}</div>
        {tg.checked && CHECKED[tg.checked] && <div className="hit-m">{t(CHECKED[tg.checked])}</div>}
        <div className="row">
          <a href={`https://doi.org/${tg.doi}`} target="_blank" rel="noreferrer">{t("bib.pub.viewDoi")}</a>
          <button onClick={onAccept} disabled={busy}>{t("bib.replaceWithThis")}</button>
        </div>
      </div>}
    </>}
    {!!pub.sources.length && <>
      <button className="link" onClick={() => setOpen(!open)}>{t(open ? "bib.pub.sourcesHide" : "bib.pub.sources", { count: pub.sources.length })}</button>
      {open && <div className="history">
        {pub.sources.map((s, i) => <div key={i} className="hint">
          {t("bib.pub.line", { source: srcName(s), what: sourceText(s), date: day(s.at) })}
          {s.checked && CHECKED[s.checked] && <> <small className="muted">{t(CHECKED[s.checked])}</small></>}
        </div>)}
      </div>}
    </>}
  </>;
}

const MATCH_FOUND: Record<string, Key> = {
  title: "bib.match.found.title", authors: "bib.match.found.authors", doi: "bib.match.found.doi",
  arxiv_id: "bib.match.found.arxiv_id", crossref_title: "bib.match.found.crossref_title",
  user: "bib.match.found.user", published_check: "bib.match.found.published_check" };
const MATCH_AUTHORS: Record<string, Key> = {
  agrees: "bib.match.authors.agrees", differs: "bib.match.authors.differs", unchecked: "bib.match.authors.unchecked" };
const MATCH_WHY: Record<string, Key> = {
  taken: "bib.match.why.taken", preprint: "bib.match.why.preprint", authors: "bib.match.why.authors",
  title: "bib.match.why.title", grey_zone: "bib.match.why.grey_zone", rejected: "bib.match.why.rejected",
  alternate: "bib.match.why.alternate", not_taken: "bib.match.why.not_taken", id_mismatch: "bib.match.why.id_mismatch" };

const TITLE_FROM: Record<string, Key> = {
  arxiv: "bib.match.titleFrom.arxiv", pdf: "bib.match.titleFrom.pdf", user: "bib.match.titleFrom.user",
  import: "bib.match.titleFrom.import", stored: "bib.match.titleFrom.stored" };

/** How the kept record was found: the source, title similarity, author check, the verifier's answer, and the other
 * records the lookup looked at with why each wasn't taken. With a Decision API set, it also holds the check of the
 * match and the list of candidates (MatchReview), and opens by itself when they ask something of the user.
 * Folded away otherwise; older entries have nothing to show. */
function MatchSummary({ paper, onChange }: { paper: Paper; onChange: (p: Paper) => void }) {
  const m: Match | null | undefined = paper.bib.match;
  const active = needsUser(paper.bib.review?.state);
  const newer = paper.bib.review?.newer;  // a later lookup found another record; the user's choice stayed
  const [open, setOpen] = useState(active || !!newer);
  useEffect(() => { if (active || newer) setOpen(true); }, [active, newer, paper.id]);
  const pct = (x: number) => Math.round(x * 100);
  const others = m?.considered || [];
  return <details className="match" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
    <summary className="hint">{t("bib.match.title")}{active && <> <span className="badge warn">{t(paper.bib.review?.state === "unavailable" ? "review.badgeFailed" : "review.badge")}</span></>}</summary>
    <MatchReview paper={paper} onChange={onChange} />
    {m && <ul className="hint">
      {m.chosen_by === "model" && m.verifier
        ? <li>{t("bib.match.found.modelForYou", { model: m.verifier.by, pct: pct(m.verifier.p) })}</li>
        : MATCH_FOUND[m.found_by] && <li>{t(MATCH_FOUND[m.found_by])}</li>}
      {m.title_from && TITLE_FROM[m.title_from] && <li>{t(TITLE_FROM[m.title_from])}</li>}
      {m.score != null && <li>{t("bib.match.score", { pct: pct(m.score) })}</li>}
      {m.authors && MATCH_AUTHORS[m.authors] && <li>{t(MATCH_AUTHORS[m.authors])}</li>}
      {m.verifier && m.chosen_by !== "model" && <li>{t("bib.match.verifier", { verifier: m.verifier.by, pct: pct(m.verifier.p) })}</li>}
      {m.settled === true && <li>{t("bib.match.settled")}</li>}
      {m.settled === false && <li>{t("bib.match.unsettled")}</li>}
    </ul>}
    {!!others.length && <><div className="hint">{t("bib.match.others")}</div>
      <ul className="hint">{others.map((c) => <li key={c.key} title={c.title}>
        <a href={`https://dblp.org/rec/${c.key}`} target="_blank" rel="noreferrer"><code>{c.key}</code></a>{" "}
        {t("bib.match.other", { venue: c.venue, year: c.year, pct: pct(c.score), why: MATCH_WHY[c.why] ? t(MATCH_WHY[c.why]) : c.why })}
        {c.found_by === "authors" && <> · {t("bib.match.byAuthors")}</>}
        {c.p != null && <> · {t("bib.match.verifier", { verifier: c.verified_by || "", pct: pct(c.p) })}</>}
      </li>)}</ul></>}
  </details>;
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
  // a check or a choice waiting for the user comes first, right under the entry's status
  const reviewFirst = needsUser(b.review?.state) && b.status !== "manual";
  // a record the user chose stays on "Look up again" (backend bib_store.pinned); "from scratch" drops the choice
  const pinned = !!b.record && b.status !== "manual" && ["user", "published_check"].includes(b.match?.found_by || "");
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

      {/* the review's "Last lookup failed" says it once, with the retry */}
      {b.lookup_error && !(reviewFirst && b.review?.state === "unavailable") && <div className="notice warn">{t("bib.lookupError", { error: b.lookup_error })}</div>}
      {reviewFirst && <MatchSummary paper={paper} onChange={onChange} />}
      {!!b.render_warnings?.length && <div className="notice soft">{t("bib.renderWarnings", { chars: b.render_warnings.join(" ") })}</div>}
      {!!b.source_diff?.length && <div className="notice soft">{t("bib.sourceDiff")}
        {b.source_diff.map((d) => <div key={d.field}><code>{d.field}</code> {t("bib.sourceDiffLine", { dblp: d.dblp, crossref: d.crossref })}</div>)}</div>}
      {b.is_preprint && b.published && <PublishedStatus pub={b.published} busy={!!busy}
        onAccept={() => run(t("bib.replacing"), () => api.acceptPublished(paper.id))} />}
      {b.candidate && !b.review?.candidates?.length && <><h4>{t("bib.candidateTitle")}</h4>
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
        <button className="ghost" title={pinned ? t("bib.resolvePinned") : undefined} onClick={() => run(t("bib.resolving"), () => api.resolveBib(paper.id))} disabled={!!busy}>{t("bib.resolve")}</button>
        {pinned && <button className="ghost" title={t("bib.resolveFreshHint")} onClick={() => run(t("bib.resolving"), () => api.resolveBib(paper.id, true))} disabled={!!busy}>{t("bib.resolveFresh")}</button>}
        {b.is_preprint && <button className="ghost" onClick={() => run(t("bib.checkingUpgrade"), () => api.checkUpgrade(paper.id))} disabled={!!busy}>{t("bib.checkUpgrade")}</button>}
        {!editing && <button className="ghost" onClick={() => setEditing(true)}>{t("bib.editRaw")}</button>}
      </div>
      {(busy || err) && <div className={"notice" + (err ? " warn" : "")}>{busy && <span className="spin" />} {busy || err}</div>}
      {!reviewFirst && (b.match || b.review) && b.status !== "manual" && <MatchSummary paper={paper} onChange={onChange} />}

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
  // the title lookups search with: the paper's own (arXiv, PDF, yours), not the one copied from the taken record
  const own = paper.id_title || paper.title;
  const [m, setM] = useState({ title: own, arxiv_id: paper.arxiv_id, doi: paper.doi });
  useEffect(() => setM({ title: own, arxiv_id: paper.arxiv_id, doi: paper.doi }), [paper.id, own]);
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

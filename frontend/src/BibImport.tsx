// Import a .bib the user already cites from (roadmap 14): preview what each entry becomes, choose, apply.
// The server keeps the preview (with the records the sources gave); applying sends only its id and the choices.
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api, CitedKeys, Folder, ImportAction, ImportPlan, ImportResult, ImportRow } from "./api";
import { Key, t, tn } from "./i18n";

const ACTION: Record<ImportAction, Key> = {
  add: "bibImport.action.add", paste: "bibImport.action.paste", file: "bibImport.action.file",
  rename: "bibImport.action.rename", skip: "bibImport.action.skip",
};
const PROBLEM: Record<string, Key> = {
  dup_key: "bibImport.problem.dupKey", dup_in_file: "bibImport.problem.dupInFile", similar: "bibImport.problem.similar",
  key_taken: "bibImport.problem.keyTaken", key_trashed: "bibImport.problem.keyTrashed", bad_key: "bibImport.problem.badKey", crossref_missing: "bibImport.problem.crossrefMissing", invalid: "bibImport.problem.invalid", undefined_macro: "bibImport.problem.undefinedMacro",
  unbalanced: "bibImport.problem.unbalanced", no_key: "bibImport.problem.noKey", no_fields: "bibImport.problem.noFields", too_long: "bibImport.problem.tooLong",
};

type Progress = { text: string; n?: number; total?: number };
const FOCUSABLE = "button, [href], input, select, textarea, summary, [tabindex]:not([tabindex='-1'])";
type Choice = { action: ImportAction; keep_key: boolean };

function Status({ r }: { r: ImportRow }) {
  if (r.kind === "unreadable") return <span className="badge warn">{t("bibImport.kind.unreadable")}</span>;
  if (r.kind === "parent") return <span className="badge manual">{t("bibImport.kind.parent")}</span>;
  if (r.kind === "in_library")
    return r.key_state === "same" ? <span className="badge ok">{t("bibImport.kind.sameKey")}</span>
      : <span className="badge up">{t("bibImport.kind.otherKey")}</span>;
  if (r.found === "resolved") return <span className="badge ok">{t("bibImport.found.resolved", { source: r.source === "dblp" ? "dblp" : r.source === "doi" ? "Crossref" : "arXiv" })}</span>;
  if (r.found === "review") return <span className="badge warn">{t("bibImport.found.review")}</span>;
  if (r.found === "failed") return <span className="badge warn">{t("bibImport.found.failed")}</span>;
  if (r.found === "rejected") return <span className="badge warn">{t("bibImport.found.rejected")}</span>;
  return <span className="badge manual">{t("bibImport.found.notFound")}</span>;
}

function Problems({ r, rows }: { r: ImportRow; rows: ImportRow[] }) {
  const lines: ReactNode[] = [];
  for (const p of r.problems) {
    const key = PROBLEM[p];
    if (!key) continue;
    if (p === "dup_key" || p === "dup_in_file") lines.push(t(key, { key: rows[r.dup_of ?? 0]?.key || "" }));
    else if (p === "similar" && r.similar) lines.push(tn(key, { title: <i>{r.similar.title}</i>, key: <code className="key">{r.similar.key}</code> }));
    else if ((p === "key_taken" || p === "key_trashed") && r.key_owner) lines.push(tn(key, { title: <i>{r.key_owner.title}</i> }));
    else if (p === "invalid") lines.push(t(key, { message: r.invalid || "" }));
    else if (p === "undefined_macro") lines.push(t(key, { names: (r.undefined || []).join(", ") }));
    else lines.push(t(key));
  }
  const warn = lines.length;
  if (r.kind === "in_library" && r.library) {
    lines.push(r.key_state === "same" ? t("bibImport.inLibrary", { title: r.library.title })
      : tn("bibImport.inLibraryAs", { title: <i>{r.library.title}</i>, key: <code className="key">{r.library.key}</code> }));
  }
  if (r.found === "review") lines.splice(warn, 0, t("bibImport.reviewHint"));
  if (r.found === "rejected") lines.splice(warn, 0, t("bibImport.rejectedHint", { why: (r.notes || []).join("; ") }));
  if (r.found === "failed" && r.notes?.length) lines.push(t("bibImport.couldntAsk", { notes: r.notes.join("; ") }));
  if (!lines.length) return null;
  return <div className="imp-notes">{lines.map((l, i) => <div key={i} className={i < warn ? "warn" : ""}>{l}</div>)}</div>;
}

export default function BibImport({ folders, folder, onClose, onChanged }: {
  folders: Folder[]; folder: string | null; onClose: () => void; onChanged: () => void;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const texRef = useRef<HTMLInputElement>(null);
  const [tex, setTex] = useState<{ name: string; keys: CitedKeys } | null>(null);
  const [phase, setPhase] = useState<"pick" | "reading" | "preview" | "applying" | "done">("pick");
  const [progress, setProgress] = useState<Progress | null>(null);
  const [err, setErr] = useState("");
  const [plan, setPlan] = useState<ImportPlan | null>(null);
  const [choices, setChoices] = useState<Record<number, Choice>>({});
  const [keepKeys, setKeepKeys] = useState(true);
  const [target, setTarget] = useState<string>(folder || "");
  const [pdfs, setPdfs] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [renamed, setRenamed] = useState<Record<number, string>>({});
  const busy = phase === "reading" || phase === "applying";
  const box = useRef<HTMLDivElement>(null);

  // a modal dialog: focus moves in on open, Tab stays inside, Esc closes, focus goes back to what opened it
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    (box.current?.querySelector<HTMLElement>(".imp-first") || box.current)?.focus();
    return () => { if (opener && document.contains(opener)) opener.focus(); };
  }, []);
  useEffect(() => {  // a step's controls replace the last ones: keep focus in the dialog
    const at = document.activeElement;
    if (box.current && (!at || at === document.body || at === box.current || !box.current.contains(at)))
      (box.current.querySelector<HTMLElement>(".imp-first:not(:disabled)") || box.current).focus();
  }, [phase]);
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      if (!busy) onClose();
      return;
    }
    if (e.key !== "Tab" || !box.current) return;
    const all = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
      .filter((el) => !(el as HTMLButtonElement).disabled && !el.hidden && el.getClientRects().length > 0);
    if (!all.length) { e.preventDefault(); box.current.focus(); return; }
    const first = all[0], last = all[all.length - 1], at = document.activeElement;
    if (e.shiftKey && (at === first || at === box.current || !box.current.contains(at))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (at === last || !box.current.contains(at))) { e.preventDefault(); first.focus(); }
  };

  const pick = async (f: File) => {
    setErr(""); setPhase("reading"); setProgress({ text: t("bibImport.reading", { name: f.name }) });
    try {
      const p = await api.bibImportPreview(await f.text(), f.name, { onProgress: setProgress });
      setPlan(p);
      setChoices(Object.fromEntries(p.rows.map((r) => [r.i, { action: r.action, keep_key: true }])));
      setPhase("preview");
    } catch (e: any) { setErr(e.message); setPhase("pick"); }
    finally { setProgress(null); }
  };

  const scanTex = async (f: File) => {
    setErr("");
    try { setTex({ name: f.name, keys: await api.citedKeys(await f.text()) }); } catch (e: any) { setErr(e.message); }
  };
  const texCheck = <>
    <input ref={texRef} type="file" accept=".tex,.ltx,text/x-tex,text/plain" hidden
      onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) scanTex(f); }} />
    {tex && <div className="imp-tex">
      <h4>{t("bibImport.tex.title", { name: tex.name })}</h4>
      <p className="hint">{t("bibImport.tex.summary", { total: tex.keys.keys.length, missing: tex.keys.missing, other: tex.keys.other_key })}</p>
      {tex.keys.keys.filter((k) => k.state !== "ok").map((k) => (
        <div key={k.key} className="row wrap imp-texrow"><code className="key">{k.key}</code>
          {k.state === "missing" ? <span className="badge warn">{t("bibImport.tex.missing")}</span>
            : <span>{tn("bibImport.tex.otherKey", { key: <code className="key">{k.paper?.key}</code>, title: <i>{k.paper?.title}</i> })}</span>}
        </div>))}
    </div>}
  </>;

  const choose = (i: number, c: Partial<Choice>) => setChoices((m) => ({ ...m, [i]: { ...m[i], ...c } }));
  // what pressing Import does with the current choices (said next to the button, kept up to date)
  const outcome = useMemo(() => {
    const o = { added: 0, pasted: 0, filed: 0, renamed: 0, kept: 0, skipped: 0 };
    for (const r of plan?.rows || []) {
      const a = choices[r.i]?.action;
      if (a === "add") o.added++;
      else if (a === "paste") o.pasted++;
      else if (a === "rename") o.renamed++;
      else if (a === "file") target ? o.filed++ : o.kept++;
      else o.skipped++;
    }
    return o;
  }, [plan, choices, target]);
  const doing = outcome.added + outcome.pasted + outcome.renamed + outcome.filed;
  const folderName = folders.find((f) => f.id === target)?.name || "";
  const actionLabel = (a: ImportAction) =>
    a === "file" ? (target ? t("bibImport.action.fileInto", { folder: folderName }) : t("bibImport.action.keep")) : t(ACTION[a]);

  const apply = async () => {
    if (!plan) return;
    setErr(""); setPhase("applying"); setProgress({ text: t("bibImport.applyingAll") });
    const sent: Record<number, Choice> = {};
    for (const r of plan.rows) sent[r.i] = { action: choices[r.i].action, keep_key: keepKeys && choices[r.i].keep_key };
    try {
      const res = await api.bibImportApply({ id: plan.id, choices: sent, keep_keys: keepKeys, folder: target || null, fetch_pdfs: pdfs },
        { onProgress: setProgress });
      setResult(res); setPhase("done"); onChanged();
    } catch (e: any) { setErr(e.message); setPhase("preview"); }
    finally { setProgress(null); }
  };

  const renameTo = async (i: number, id: string, key: string) => {
    try { await api.renameKey(id, key); setRenamed((m) => ({ ...m, [i]: key })); onChanged(); }
    catch (e: any) { setErr(e.message); }
  };

  const s = plan?.summary;
  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div className="modal impdialog" role="dialog" aria-modal="true" aria-labelledby="imp-title" tabIndex={-1}
        ref={box} onKeyDown={keys}>
        <div className="row between imp-head"><b id="imp-title">{plan?.name ? t("bibImport.titleFile", { name: plan.name }) : t("bibImport.title")}</b>
          <button className="ghost" onClick={onClose} disabled={busy} aria-label={t("common.close")}>✕</button></div>

        {phase === "pick" && <>
          <p className="hint">{t("bibImport.intro")}</p>
          <div className="row"><button className="imp-first" onClick={() => fileRef.current?.click()}>{t("bibImport.choose")}</button></div>
          <div className="imp-texpick">
            <button className="ghost" aria-describedby="imp-texhint" onClick={() => texRef.current?.click()}>{t("bibImport.tex.check")}</button>
            <p className="hint" id="imp-texhint">{t("bibImport.tex.intro")}</p>
          </div>
          {texCheck}
          <input ref={fileRef} type="file" accept=".bib,.bibtex,text/x-bibtex,text/plain" hidden
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) pick(f); }} />
        </>}

        {progress && <div className="imp-progress">
          <div className="hint"><span className="spin" /> {progress.text}</div>
          {!!progress.total && <div className="progress plain"><span style={{ width: `${((progress.n || 0) / progress.total) * 100}%` }} /></div>}
        </div>}
        {err && <div className="notice warn">{err}</div>}

        {plan && s && (phase === "preview" || phase === "applying") && <>
          <div className="imp-body">
          <div className="imp-summary">
            {s.resolved > 0 && <span className="badge ok">{t("bibImport.sum.resolved", { count: s.resolved })}</span>}
            {s.unresolved > 0 && <span className="badge manual">{t("bibImport.sum.unresolved", { count: s.unresolved })}</span>}
            {s.same_key > 0 && <span className="badge ok">{t("bibImport.sum.sameKey", { count: s.same_key })}</span>}
            {s.other_key > 0 && <span className="badge up">{t("bibImport.sum.otherKey", { count: s.other_key })}</span>}
            {s.conflicts > 0 && <span className="badge warn">{t("bibImport.sum.conflicts", { count: s.conflicts })}</span>}
            {s.unreadable > 0 && <span className="badge warn">{t("bibImport.sum.unreadable", { count: s.unreadable })}</span>}
          </div>
          <div className="imp-options">
            <label className="check"><input className="imp-first" type="checkbox" checked={keepKeys} onChange={(e) => setKeepKeys(e.target.checked)} />
              <span>{t("bibImport.keepKeys")} <small>{t("bibImport.keepKeysHint")}</small></span></label>
            <label className="check"><input type="checkbox" checked={pdfs} onChange={(e) => setPdfs(e.target.checked)} />
              <span>{t("bibImport.fetchPdfs")} <small>{t("bibImport.fetchPdfsHint")}</small></span></label>
            <label className="inline">{t("bibImport.folder")}
              <select value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">{t("bibImport.noFolder")}</option>
                {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </select></label>
          </div>
          <div className="imp-list">
            {plan.rows.map((r) => {
              const c = choices[r.i];
              const isNew = r.kind === "new" || r.kind === "parent";
              return (
                <div key={r.i} className={"imp-row" + (c?.action === "skip" ? " skipped" : "")}>
                  <div className="imp-main">
                    <div className="row wrap"><code className="key">{r.key || "—"}</code><Status r={r} /></div>
                    <div className="imp-title">{r.title || <i>{r.kind === "unreadable" ? t("bibImport.kind.unreadable") : t("common.untitled")}</i>}</div>
                    {!!r.authors?.length && <div className="pmeta">{r.authors.slice(0, 4).join(", ")}{r.year && <> · {r.year}</>}</div>}
                    <Problems r={r} rows={plan.rows} />
                    <details className="imp-diff"><summary className="hint">{t(r.rendered ? "bibImport.compare" : "bibImport.showEntry")}</summary>
                      <div className={r.rendered ? "imp-cols" : ""}>
                        <div><div className="hint">{t("bibImport.yours")}</div><pre className="bibraw">{r.raw}</pre></div>
                        {r.rendered && <div><div className="hint">{t("bibImport.rendered")}</div><pre className="bibraw">{r.rendered}</pre></div>}
                      </div>
                    </details>
                  </div>
                  <div className="imp-act">
                    <select aria-label={t("bibImport.actionLabel", { key: r.key })} value={c?.action} disabled={busy}
                      onChange={(e) => choose(r.i, { action: e.target.value as ImportAction })}>
                      {r.actions.map((a) => <option key={a} value={a}>{actionLabel(a)}</option>)}
                    </select>
                    {isNew && keepKeys && (c?.action === "add" || c?.action === "paste") &&
                      <label className="check small"><input type="checkbox" checked={c.keep_key} disabled={busy}
                        onChange={(e) => choose(r.i, { keep_key: e.target.checked })} />{t("bibImport.keepThisKey")}</label>}
                  </div>
                </div>
              );
            })}
          </div>
          </div>
          <div className="imp-foot">
            <div className="imp-plan" aria-live="polite">
              <span className="muted">{t("bibImport.plan.label")}</span>
              {outcome.added > 0 && <span className="badge ok">{t("bibImport.plan.added", { count: outcome.added })}</span>}
              {outcome.pasted > 0 && <span className="badge manual">{t("bibImport.plan.pasted", { count: outcome.pasted })}</span>}
              {outcome.filed > 0 && <span className="badge">{t("bibImport.plan.filed", { count: outcome.filed, folder: folderName })}</span>}
              {outcome.renamed > 0 && <span className="badge up">{t("bibImport.plan.renamed", { count: outcome.renamed })}</span>}
              {outcome.kept > 0 && <span className="badge">{t("bibImport.plan.kept", { count: outcome.kept })}</span>}
              {outcome.skipped > 0 && <span className="badge">{t("bibImport.plan.skipped", { count: outcome.skipped })}</span>}
            </div>
            <div className="row between">
              <small className="muted">{t("bibImport.footHint")}</small>
              <span className="row">
                <button className="ghost" onClick={onClose} disabled={busy}>{t("common.cancel")}</button>
                <button onClick={apply} disabled={busy || doing === 0}>{t("bibImport.apply", { count: doing })}</button>
              </span>
            </div>
          </div>
        </>}

        {phase === "done" && result && <>
          <div className="imp-body">
          <div className="notice">{t("bibImport.done", { added: result.added.length, pasted: result.pasted.length,
            filed: result.filed.length, renamed: result.renamed.length, skipped: result.skipped.length })}</div>
          {result.pasted.length > 0 && <p className="hint">{t("bibImport.pastedHint")}</p>}
          {result.pdfs.fetched + result.pdfs.failed.length + (result.pdfs.skipped?.length || 0) > 0 && <p className="hint">{t("bibImport.pdfsDone", { fetched: result.pdfs.fetched, failed: result.pdfs.failed.length, kept: result.pdfs.skipped?.length || 0 })}</p>}
          {result.failed.length > 0 && <div className="notice warn">
            <div>{t("bibImport.failed", { count: result.failed.length })}</div>
            {result.failed.map((f) => <div key={f.i}><code className="key">{f.key}</code> {f.message}</div>)}
          </div>}
          {result.key_report.length > 0 && <>
            <h4>{t("bibImport.keyReport")}</h4>
            <p className="hint">{t("bibImport.keyReportHint")}</p>
            <div className="imp-list">
              {result.key_report.map((k) => (
                <div key={k.i} className="imp-row">
                  <div className="imp-main">
                    <div className="imp-title">{k.title}</div>
                    <div className="row wrap">{tn("bibImport.keyPair", { yours: <code className="key">{k.key}</code>, library: <code className="key">{renamed[k.i] || k.library_key}</code> })}</div>
                  </div>
                  <div className="imp-act">
                    {renamed[k.i] ? <span className="badge ok">{t("bibImport.renamedDone")}</span>
                      : <button className="ghost" onClick={() => renameTo(k.i, k.id, k.key)}>{t("bibImport.renameToYours", { key: k.key })}</button>}
                  </div>
                </div>
              ))}
            </div>
          </>}
          {texCheck}
          </div>
          <div className="row end imp-foot">
            <button className="ghost" title={t("bibImport.tex.hint")} onClick={() => texRef.current?.click()}>{t("bibImport.tex.check")}</button>
            <button className="imp-first" onClick={onClose}>{t("common.close")}</button></div>
        </>}
      </div>
    </div>
  );
}

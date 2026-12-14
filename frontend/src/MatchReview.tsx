import { useEffect, useState } from "react";
import { api, libraryHealth, Paper, readOnlyReason, Review, ReviewCandidate, ReviewState } from "./api";
import { openSettings, useVerifier } from "./decisions";
import { language, t, type Key } from "./i18n";

/** States that ask something of the user: the library row shows a "check needed" badge for them. */
export const NEEDS_USER: ReviewState[] = ["check", "doubted", "choose", "unavailable"];
export const needsUser = (s?: ReviewState | null) => !!s && NEEDS_USER.includes(s);

const pct = (x?: number | null) => Math.round((x || 0) * 100);
// title similarity rounds down: 0.926 is below the 0.93 a code match needs, so it must not read as 93%
const sim = (x?: number | null) => Math.floor((x || 0) * 100);
const AUTHORS: Record<string, Key> = { agrees: "review.authors.agrees", differs: "review.authors.differs",
  unchecked: "review.authors.unchecked" };
const FOUND: Record<string, Key> = { title: "review.found.title", authors: "review.found.authors",
  arxiv_id: "review.found.arxiv_id", crossref_title: "review.found.crossref_title" };

/** What "Revert" goes back to (backend review.revert_target): the previous entry, else the arXiv record. */
function revertTarget(p: Paper): "" | "history" | "arxiv" {
  if (p.bib.history?.length) return "history";
  if (p.arxiv_id && p.bib.status !== "arxiv") return "arxiv";
  return "";
}

const SOURCE: Record<string, Key> = { dblp: "bib.status.dblp", doi: "bib.status.doi", arxiv: "bib.status.arxiv",
  manual: "bib.status.manual", unresolved: "bib.status.unresolved" };

/** Where a record came from, by the source's own name (not translated). */
const SOURCE_NAME: Record<string, string> = { dblp: "DBLP", doi: "Crossref", arxiv: "arXiv" };
/** "DBLP" / "DBLP and Crossref" in the reader's language. */
const names = (xs: string[]) => new Intl.ListFormat(language(), { type: "conjunction" }).format(xs);

/** Why the last lookup is not settled: what failed and where the current citation came from instead. */
function unavailableText(paper: Paper, rv: Review): string {
  const error = rv.lookup_error || "";
  if (!rv.failed?.length) return t("review.unavailable", { error });  // a state kept by an older version
  const failed = names(rv.failed);
  const current = paper.bib.raw ? SOURCE_NAME[paper.bib.status] : "";
  return current ? t("review.unavailableFrom", { error, failed, current })
    : t("review.unavailableNothing", { error, failed });
}

/** The citation exported now: what "Keep current citation" keeps and what the list is compared with. */
function Current({ paper, choice = true }: { paper: Paper; choice?: boolean }) {
  const b = paper.bib;
  const r = b.record || {};
  const venue = r.venue_short || r.booktitle || r.journal || paper.venue || "";
  const where = [venue, r.year || paper.year].filter(Boolean).join(" ");
  const source = b.status === "dblp" && b.is_preprint ? t("bib.status.dblpPreprint") : t(SOURCE[b.status] || SOURCE.unresolved);
  // "arXiv 2015 · arXiv" says the same thing twice: the venue already names the source
  const same = [source, SOURCE_NAME[b.status]].some((x) => x && x.toLowerCase() === venue.toLowerCase());
  return <div className="review-current">
    <div>{!where ? t("review.currentSource", { source }) : same ? t("review.currentWhere", { where })
      : t("review.currentLine", { where, source })}</div>
    {choice && b.key && <div className="hint">{t("review.keyStays", { key: b.key })}</div>}
  </div>;
}

/** The library's read-only reason ("" when it can be written), asked once and shared. */
function useReadOnly(): string {
  const [ro, setRo] = useState("");
  useEffect(() => {
    let live = true;
    libraryHealth().then((h) => { if (live) setRo(readOnlyReason(h)); }, () => {});
    return () => { live = false; };
  }, []);
  return ro;
}

/** The decision API's part of "How this was matched": the one-match check (Check with <model> / Keep current
 * citation) and the list of candidates (Use this record / Let <model> decide), on the paper's one review state. Used
 * in the BibTeX panel and, expanded under a row, in the library list; acting in either updates the same state on the
 * server. The model actions name the verifier the server has now and wait until it is known; with none set, a button
 * opens its settings instead. On a read-only library every action is off, with the reason. */
export default function MatchReview({ paper, onChange }: { paper: Paper; onChange: (p: Paper) => void }) {
  const { known, v } = useVerifier();
  const readOnly = useReadOnly();
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const rv: Review | null | undefined = paper.bib.review;
  if (!rv) return null;
  const model = v?.label || rv.decision?.by || t("review.theModel");
  const short = v?.model || t("review.theModel");  // buttons name just the model; the hints say API and model
  const d = rv.decision;
  const off = !!busy || !!readOnly;  // every action
  const go = async (label: string, fn: () => Promise<Paper>) => {
    setBusy(label); setErr("");
    try { onChange(await fn()); } catch (e: any) { setErr(e.message); } finally { setBusy(""); }
  };
  const asking = t("review.asking", { model });
  const facts = <span className="hint">
    {rv.score != null && t("review.similarity", { pct: sim(rv.score) })}
    {rv.authors && AUTHORS[rv.authors] && <> · {t(AUTHORS[rv.authors])}</>}
    {rv.found_by && FOUND[rv.found_by] && <> · {t(FOUND[rv.found_by])}</>}
  </span>;
  const failed = d?.answer === "failed" && <div className="notice warn">{t("review.failed", { model: d.by, error: d.detail || d.lookup_error || "" })}</div>;
  // a model action: the button while a verifier is set (held until it is known), else the way to set one up
  const modelAction = (label: string, run: () => Promise<Paper>) => known && !v
    ? <button className="link" onClick={() => openSettings("decision")}>{t("review.noVerifier")}</button>
    : <button className="ai" disabled={off || !known} onClick={() => go(asking, run)}>{label}</button>;
  const keepButton = <button className={known && !v ? "" : "ghost"} disabled={off} onClick={() => go(t("review.keeping"), () => api.reviewKeep(paper.id))}>{t("review.keep")}</button>;
  const revert = revertTarget(paper);
  const revertButton = revert && <button className="ghost" disabled={off} onClick={() => go(t("review.reverting"), () => api.reviewRevert(paper.id))}>
    {t(revert === "history" ? "review.revertHistory" : "review.revertArxiv")}</button>;
  const sourceLink = paper.bib.source_url && <a href={paper.bib.source_url} target="_blank" rel="noreferrer">
    {t(paper.bib.status === "dblp" ? "bib.hit.viewDblp" : "bib.source")}</a>;

  let body: JSX.Element | null = null;
  switch (rv.state) {
    case "unavailable":  // a source couldn't be asked: the entry (if any) is a fallback, not settled
      body = <div className="notice warn">{unavailableText(paper, rv)}
        <Current paper={paper} choice={false} />
        <div className="row wrap"><button className="ghost" disabled={off}
          onClick={() => go(t("bib.resolving"), () => api.resolveBib(paper.id))}>{t("bib.resolve")}</button>
          {/* settle the fallback: the user's choice (pinned), so the warning goes and later lookups keep it */}
          {paper.bib.record && paper.bib.status !== "manual" && <button className="ghost" disabled={off}
            onClick={() => go(t("review.keeping"), () => api.reviewKeep(paper.id))}>{t("review.keepThis")}</button>}</div>
        {paper.bib.record && paper.bib.is_preprint && <p className="hint">{t("review.keepThisHint")}</p>}</div>;
      break;
    case "settled_by_id":
      body = <p className="hint">{t(rv.found_by === "doi" ? "review.byId.doi" : "review.byId.arxiv_id")}</p>;
      break;
    case "check":
      body = <>
        <Current paper={paper} />
        <p>{facts} {sourceLink}</p>
        {failed}
        {(!known || v) && <p className="hint">{t("review.checkAsk", { model })}</p>}
        <div className="row wrap">
          {modelAction(t("review.checkWith", { model: short }), () => api.reviewCheck(paper.id))}
          {keepButton}{revertButton}
        </div>
      </>;
      break;
    case "confirmed":
      body = <p className="hint">{d?.answer === "pick"
        ? t("review.confirmedPick", { model: d.by, pct: pct(d.p) })
        : t("review.confirmed", { model: d?.by || model, pct: pct(d?.p) })}</p>;
      break;
    case "kept":
    case "picked": {
      const newer = rv.newer && (rv.candidates || []).some((c) => c.key === rv.newer);
      body = <><p className="hint">{t(rv.state === "kept" ? "review.kept" : "review.picked")}</p>{failed}
        {newer && <><p className="hint">{t("review.newer", { title: titleOf(rv, rv.newer) })}</p>
          <Current paper={paper} />
          <Candidates paper={paper} rv={rv} model={model} off={off} go={go} /></>}</>;
      break;
    }
    case "doubted":
      body = <>
        <div className="notice warn">{t("review.doubted", { model: d?.by || model, pct: pct(d?.p), threshold: pct(v?.threshold ?? 0.9) })}
          <div className="row wrap">{revertButton}{keepButton}</div>
        </div>
        <Current paper={paper} />
        <Candidates paper={paper} rv={rv} model={model} off={off} go={go} />
      </>;
      break;
    case "choose":
      body = <>
        <p className="hint">{d?.answer === "no" ? t("review.notTaken", { model: d.by, pct: pct(d.p) }) : t("review.several")}</p>
        {failed}
        {d?.answer === "pick" && <p className="hint">{d.blocked ? t("review.pickBlocked", { model: d.by, title: titleOf(rv, d.key) })
          : t("review.pickLow", { model: d.by, title: titleOf(rv, d.key), pct: pct(d.p) })}</p>}
        {d?.answer === "none" && <p className="hint">{t("review.pickNone", { model: d.by, pct: pct(d.p) })}</p>}
        <Current paper={paper} />
        <Candidates paper={paper} rv={rv} model={model} off={off} go={go} />
        <div className="row wrap">
          {/* keep the entry in use (a listed record, the arXiv record, or none) and clear the prompt */}
          {keepButton}
          {paper.bib.raw && revertButton}
          {(rv.candidates || []).some((c) => c.authors === "agrees") &&
            modelAction(t("review.decide", { model: short }), () => api.reviewDecide(paper.id))}
        </div>
      </>;
      break;
  }
  return <div className="review">
    {body}
    {readOnly && needsUser(rv.state) && <p className="hint">{t("review.readOnly", { reason: readOnly.trim() })}</p>}
    {(busy || err) && <div className={"notice" + (err ? " warn" : "")} role="status">{busy && <span className="spin" />} {busy || err}</div>}
  </div>;
}

const titleOf = (rv: Review, key?: string) => (rv.candidates || []).find((c) => c.key === key)?.title || key || "";

function Candidates({ paper, rv, model, off, go }: { paper: Paper; rv: Review; model: string; off: boolean;
  go: (label: string, fn: () => Promise<Paper>) => void }) {
  const current = paper.bib.record?.dblp_key;
  const list = rv.candidates || [];
  if (!list.length) return null;
  return <ul className="review-list">{list.map((c: ReviewCandidate) => <li key={c.key}>
    <div className="hit-t">{c.title}</div>
    <div className="hit-m">
      {t("review.candMeta", { venue: c.venue, year: c.year, pct: sim(c.score) })}
      {c.authors && AUTHORS[c.authors] && <> · {t(AUTHORS[c.authors])}</>}
      {c.found_by && FOUND[c.found_by] && <> · {t(FOUND[c.found_by])}</>}
      {c.p != null && <> · {t("review.candP", { model, pct: pct(c.p) })}</>}
    </div>
    <div className="row">
      <a href={`https://dblp.org/rec/${c.key}`} target="_blank" rel="noreferrer">{t("bib.hit.viewDblp")}</a>
      {c.key === current ? <span className="badge ok">{t("review.inUse")}</span>
        : <button disabled={off} onClick={() => go(t("bib.applying"), () => api.reviewUse(paper.id, c.key))}>{t("review.use")}</button>}
    </div>
  </li>)}</ul>;
}

/** The library row's badge: "Check needed" for a choice or a check that is the user's, "Lookup failed" (the reason
 * as its tooltip) when a source couldn't be asked — both buttons that expand the row — or a quiet note that the
 * paper's own identifier settled the entry. Nothing when there's no review (verification off) or nothing to say. */
export function ReviewBadge({ id, state, foundBy, error, open, onToggle, onClose }: { id: string; state?: ReviewState | null;
  foundBy?: string; error?: string | null; open: boolean; onToggle: () => void; onClose: () => void }) {
  if (needsUser(state)) {
    const failed = state === "unavailable";
    return <button id={"review-badge-" + id} className={"badge warn review-badge" + (open ? " open" : "")}
      aria-expanded={open} aria-controls={open ? "review-" + id : undefined}
      onKeyDown={(e) => { if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); onClose(); } }}
      title={failed ? t("review.badgeFailedTitle", { error: error || "" }) : undefined}
      onClick={(e) => { e.stopPropagation(); onToggle(); }}>{t(failed ? "review.badgeFailed" : "review.badge")} {open ? "▴" : "▾"}</button>;
  }
  if (state === "settled_by_id") {
    return <span className="badge muted" title={t(foundBy === "doi" ? "review.byId.doi" : "review.byId.arxiv_id")}>
      {t(foundBy === "doi" ? "review.chip.doi" : "review.chip.arxiv_id")}</span>;
  }
  return null;
}

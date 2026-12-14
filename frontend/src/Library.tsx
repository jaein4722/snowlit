import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api, BatchAction, Folder, KeyRenamed, Paper, PaperSummary } from "./api";
import { ask, confirmBox, notify, pick, PickOption } from "./dialogs";
import { go } from "./main";
import { BibBadge } from "./BibPanel";
import BibImport from "./BibImport";
import MatchReview, { ReviewBadge } from "./MatchReview";
import { copyText } from "./clipboard";
import { Key, t } from "./i18n";
import { isDark, setTheme } from "./theme";
import { ChevronDown, ChevronRight, FileText, FolderPlus, Inbox, Library as LibraryIcon, Moon, Pencil, Plus, Settings as SettingsIcon, Sun, Trash2, Upload, X } from "lucide-react";

/** A paper's match check or list of candidates, expanded under its library row (the same state and actions as in
 * the BibTeX panel). Loads the paper when opened; clicks stay inside, so the row's selection and focus don't move.
 * It sits in the row's title column, so it lines up with the title whatever comes before it (the checkboxes). */
function RowReview({ id, onChanged, onClose }: { id: string; onChanged: () => void; onClose: () => void }) {
  const [p, setP] = useState<Paper | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api.paper(id).then(setP).catch((e) => setErr(e.message)); }, [id]);
  // Esc closes it first (before the list's own Esc) and, like Close, gives the keyboard back to its badge
  return <div className="prow-review" id={"review-" + id} onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}
    onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } }}
    draggable={false} onDragStart={(e) => { e.preventDefault(); e.stopPropagation(); }}>
    {err && <div className="notice warn">{err}</div>}
    {p ? <MatchReview paper={p} onChange={(np) => { setP(np); onChanged(); }} /> : !err && <span className="spin" />}
    <button className="link" onClick={onClose}>{t("common.close")}</button>
  </div>;
}

type Sel = { kind: "all" } | { kind: "unfiled" } | { kind: "trash" } | { kind: "folder"; id: string };

function FolderNode({ f, all, sel, setSel, depth, onDropPaper, reload }: {
  f: Folder; all: Folder[]; sel: Sel; setSel: (s: Sel) => void; depth: number;
  onDropPaper: (pids: string[], fid: string) => void; reload: () => void;
}) {
  const kids = all.filter((x) => x.parent === f.id).sort((a, b) => a.name.localeCompare(b.name));
  const [open, setOpen] = useState(true);
  const [over, setOver] = useState(false);
  const active = sel.kind === "folder" && sel.id === f.id;
  const rename = async () => {
    const n = await ask(t("lib.folderName"), f.name);
    if (n && n !== f.name) { await api.updateFolder(f.id, { name: n }); reload(); }
  };
  const addSub = async () => {
    const n = await ask(t("lib.subfolderName"));
    if (n) { await api.createFolder(n, f.id); setOpen(true); reload(); }
  };
  const del = async () => {
    if (await confirmBox(t("lib.deleteFolderConfirm", { name: f.name }), { ok: t("common.delete"), danger: true })) { await api.deleteFolder(f.id); setSel({ kind: "all" }); reload(); }
  };
  return (
    <>
      <div
        className={"folder" + (active ? " active" : "") + (over ? " over" : "")}
        style={{ paddingLeft: 10 + depth * 14 }}
        onClick={() => setSel({ kind: "folder", id: f.id })}
        onDragOver={(e) => { if (e.dataTransfer.types.includes("snowlit/paper") || e.dataTransfer.types.includes("snowlit/folder")) { e.preventDefault(); setOver(true); } }}
        onDragLeave={() => setOver(false)}
        onDrop={async (e) => {
          setOver(false);
          const pid = e.dataTransfer.getData("snowlit/paper");
          const fid = e.dataTransfer.getData("snowlit/folder");
          if (pid) onDropPaper(pid.split(","), f.id);  // the dragged row, or the whole selection it belongs to
          if (fid && fid !== f.id) { try { await api.updateFolder(fid, { parent: f.id }); reload(); } catch (err: any) { notify(err.message); } }
        }}
        draggable
        onDragStart={(e) => e.dataTransfer.setData("snowlit/folder", f.id)}
      >
        <span className="twisty" onClick={(e) => { e.stopPropagation(); setOpen(!open); }}>{kids.length ? (open ? <ChevronDown size={13} /> : <ChevronRight size={13} />) : null}</span>
        <span className="fname">{f.name}</span>
        <span className="factions">
          <button title={t("lib.subfolder")} aria-label={t("lib.subfolder")} onClick={(e) => { e.stopPropagation(); addSub(); }}><Plus size={13} /></button>
          <button title={t("lib.rename")} aria-label={t("lib.rename")} onClick={(e) => { e.stopPropagation(); rename(); }}><Pencil size={13} /></button>
          <button title={t("common.delete")} aria-label={t("common.delete")} onClick={(e) => { e.stopPropagation(); del(); }}><X size={13} /></button>
        </span>
      </div>
      {open && kids.map((k) => <FolderNode key={k.id} f={k} all={all} sel={sel} setSel={setSel} depth={depth + 1} onDropPaper={onDropPaper} reload={reload} />)}
    </>
  );
}

/** "ICML 2015" rather than the full proceedings title (shown on hover). */
function venueLine(p: PaperSummary) {
  const v = (p.venue_short || "").replace(/\s*\([^)]*\)\s*$/, "") || p.venue || "";  // "ECCV (1)" → "ECCV"
  return v && p.year && !v.includes(p.year) ? `${v} ${p.year}` : v || p.year;
}

type SortBy = "added" | "title" | "year" | "author" | "venue" | "key";
const SORTS: [SortBy, Key][] = [["added", "lib.sortAdded"], ["title", "lib.sortTitle"], ["year", "lib.sortYear"],
  ["author", "lib.sortAuthor"], ["venue", "lib.sortVenue"], ["key", "lib.sortKey"]];
const collator = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });
/** "Vaswani" from "Ashish Vaswani" or "Vaswani, Ashish". */
const familyName = (a = "") => (a.includes(",") ? a.split(",")[0] : a.trim().split(/\s+/).pop() || "").trim();

/** The list in the chosen order; papers without the field go last, ties keep the newest-added-first order. */
function sortPapers(ps: PaperSummary[], by: SortBy): PaperSummary[] {
  if (by === "added") return ps;  // the server's order
  if (by === "year") return [...ps].sort((a, b) => (parseInt(b.year) || 0) - (parseInt(a.year) || 0));
  const field = (p: PaperSummary) => by === "title" ? p.title : by === "author" ? familyName(p.authors[0])
    : by === "venue" ? (p.venue_short || "").replace(/\s*\([^)]*\)\s*$/, "") || p.venue : p.bib_key;
  return [...ps].sort((a, b) => {
    const x = field(a) || "", y = field(b) || "";
    return !x !== !y ? (x ? -1 : 1) : collator.compare(x, y);
  });
}

export default function Library({ onSettings }: { onSettings: (section?: string) => void }) {
  const [folders, setFolders] = useState<Folder[]>([]);
  const [listed, setListed] = useState<PaperSummary[]>([]);  // as the server sent them
  const [sel, setSelRaw] = useState<Sel>(() => { try { return JSON.parse(sessionStorage.getItem("snowlit.sel") || "") } catch { return { kind: "all" } } });
  const setSel = (s: Sel) => { sessionStorage.setItem("snowlit.sel", JSON.stringify(s)); setSelRaw(s); };
  const [qInput, setQInput] = useState("");  // the search box; the list follows it once typing pauses
  const [q, setQ] = useState("");
  useEffect(() => { const h = setTimeout(() => setQ(qInput.trim()), 200); return () => clearTimeout(h); }, [qInput]);
  const [sortBy, setSortByRaw] = useState<SortBy>(() => {
    try { const v = localStorage.getItem("snowlit.sort"); return SORTS.some(([k]) => k === v) ? v as SortBy : "added"; } catch { return "added"; }
  });
  const setSortBy = (v: SortBy) => { setSortByRaw(v); try { localStorage.setItem("snowlit.sort", v); } catch { /* private window */ } };
  // Selection, Shift-ranges and "in list order" all index this, so it is the list as shown (the trash keeps its own order).
  const papers = useMemo(() => sel.kind === "trash" ? listed : sortPapers(listed, sortBy), [listed, sortBy, sel.kind]);
  const [imp, setImp] = useState("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");  // what a bulk action did (not a problem)
  const [rekeyed, setRekeyed] = useState<KeyRenamed[]>([]);  // restored papers whose cited key changed
  const [conn, setConn] = useState<"ok" | "down" | "?">("?");
  const [libPath, setLibPath] = useState("");
  const [ai, setAi] = useState<{ name: string; ready: boolean } | null>(null);
  const [trashCount, setTrashCount] = useState(0);
  const [undo, setUndo] = useState<PaperSummary[] | null>(null);  // the papers the last delete moved to the trash
  const [picked, setPicked] = useState<Set<string>>(() => new Set());  // checked rows, for bulk actions
  const anchor = useRef<string | null>(null);  // where a Shift+click range starts
  const pickAll = useRef<HTMLInputElement | null>(null);
  const refocus = useRef(false);  // an action from the bar: when the bar closes, keep focus in the list header
  const [reviewOpen, setReviewOpen] = useState<Set<string>>(new Set());
  const toggleReview = (id: string) => setReviewOpen((o) => { const n = new Set(o); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const closeReview = (id: string) => {  // focus goes back to the badge that opened it, never to the page
    setReviewOpen((o) => { const n = new Set(o); n.delete(id); return n; });
    document.getElementById("review-badge-" + id)?.focus();
  };
  const fileRef = useRef<HTMLInputElement>(null);
  const [bibImport, setBibImport] = useState(false);
  const [dark, setDark] = useState(isDark);
  const curFolder = sel.kind === "folder" ? sel.id : null;

  const loadFolders = () => api.folders().then(setFolders);
  // A reload always lists the view on screen now (a delete's reload can run after the user switched to the
  // trash), and only the latest request may fill the list (an earlier one can answer last).
  const view = useRef({ sel, q, curFolder });
  view.current = { sel, q, curFolder };
  const loadSeq = useRef(0);
  const loadPapers = () => {
    const n = ++loadSeq.current;
    const v = view.current;
    api.trash().then((ts) => {
      setTrashCount(ts.length);
      if (n !== loadSeq.current) return;  // an older answer may predate the last move to the trash
      // The undo offers only papers still in the trash: restored or deleted ones (from the trash view, or
      // another tab) drop out, and the notice goes once none is left.
      const there = new Set(ts.map((p) => p.id));
      setUndo((u) => {
        if (!u) return u;
        const keep = u.filter((p) => there.has(p.id));
        return keep.length === u.length ? u : keep.length ? keep : null;
      });
    }).catch(() => {});
    const req = v.sel.kind === "trash" ? api.trash() : api.papers({ folder: v.curFolder, q: v.q, unfiled: v.sel.kind === "unfiled" });
    return req.then((ps) => { if (n === loadSeq.current) setListed(ps); });
  };
  const reload = () => { loadFolders(); loadPapers(); };

  useEffect(() => {
    api.health().then((h) => { setConn("ok"); setLibPath(h.library); }).catch(() => setConn("down"));
    loadFolders();
    // Is the AI for summaries connected? (first-run guidance)
    api.settings().then(async (s) => {
      const name = s.features?.summary || "codex";
      const st = await api.providerStatus({ [name]: s.providers?.[name] || {} });
      setAi({ name, ready: !!st[name]?.ready });
    }).catch(() => {});
  }, []);
  useEffect(() => {
    setPicked(new Set()); anchor.current = null; setInfo("");  // a new view starts with nothing checked
    loadPapers().catch((e) => setErr(e.message));
  }, [JSON.stringify(sel), q]);
  useEffect(() => {  // keep only checked papers that are still listed
    setPicked((s) => {
      const ids = new Set(papers.map((p) => p.id));
      const keep = [...s].filter((i) => ids.has(i));
      return keep.length === s.size ? s : new Set(keep);
    });
  }, [papers]);
  useEffect(() => {
    if (refocus.current && (!document.activeElement || document.activeElement === document.body)) {
      refocus.current = false; pickAll.current?.focus();
    }
  }, [picked, papers]);
  // Cmd/Ctrl+A checks every listed paper, Esc clears; not while typing or while a dialog is open.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el?.closest?.("input:not([type=checkbox]), textarea, select, [contenteditable='true']") || document.querySelector(".modal-bg")) return;
      if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === "a" && papers.length) {
        e.preventDefault(); setPicked(new Set(papers.map((p) => p.id)));
      } else if (e.key === "Escape" && picked.size) clearPicked();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [papers, picked]);

  const roots = useMemo(() => folders.filter((f) => !f.parent || !folders.some((x) => x.id === f.parent)).sort((a, b) => a.name.localeCompare(b.name)), [folders]);
  const folderName = (id: string) => folders.find((f) => f.id === id)?.name;
  const folderChoices = () => {  // the folder tree in order, for the picker
    const out: PickOption[] = [];
    const walk = (f: Folder, depth: number) => {
      out.push({ value: f.id, label: f.name, depth });
      folders.filter((x) => x.parent === f.id).sort((a, b) => a.name.localeCompare(b.name)).forEach((k) => walk(k, depth + 1));
    };
    roots.forEach((f) => walk(f, 0));
    return out;
  };

  const doImport = async () => {
    if (!imp.trim()) return;
    setBusy(t("lib.importing")); setErr("");
    try {
      const p = await api.importQuery(imp.trim(), curFolder);
      setImp("");
      if (p.duplicate) setErr(t("lib.duplicate"));
      reload();
    } catch (e: any) { setErr(e.message); } finally { setBusy(""); }
  };
  const doUpload = async (files: FileList | File[]) => {
    setErr("");
    for (const f of Array.from(files)) {
      if (!f.name.toLowerCase().endsWith(".pdf")) continue;
      setBusy(t("lib.uploading", { name: f.name }));
      try { await api.upload(f, curFolder); } catch (e: any) { setErr(`${f.name}: ${e.message}`); }
    }
    setBusy(""); reload();
  };
  /** One request for the checked papers. Papers that failed stay checked (if still listed), with the first reason shown. */
  const runBatch = async (action: BatchAction, ids: string[], folder?: string | null) => {
    setInfo("");
    refocus.current = !!document.activeElement?.closest(".selbar");
    try {
      const r = await api.batch(action, ids, folder);
      if (r.renamed?.length) setRekeyed((prev) => [...prev, ...r.renamed!]);
      if (r.failed.length) {
        setErr(t("lib.batchFailed", { count: r.failed.length, message: r.failed[0].message }));
        setPicked(new Set(r.failed.map((f) => f.id)));
      } else setErr("");
      if (r.skipped.length) setInfo(t("lib.batchSkipped", { count: r.skipped.length }));
      return r;
    } catch (e: any) { setErr(e.message); return null; } finally { reload(); }
  };
  /** Clear the selection; focus in the closing bar moves to the select-all box instead of the page. */
  const clearPicked = () => {
    if (document.activeElement?.closest(".selbar")) pickAll.current?.focus();
    setPicked(new Set());
  };
  const pickedIds = () => papers.filter((p) => picked.has(p.id)).map((p) => p.id);  // in list order
  const togglePick = (p: PaperSummary, range: boolean) => {
    const on = !picked.has(p.id);
    const next = new Set(picked);
    const a = range && anchor.current ? papers.findIndex((x) => x.id === anchor.current) : -1;
    const b = papers.findIndex((x) => x.id === p.id);
    for (const x of a >= 0 ? papers.slice(Math.min(a, b), Math.max(a, b) + 1) : [p]) {
      if (on) next.add(x.id); else next.delete(x.id);
    }
    anchor.current = p.id;
    setPicked(next);
  };
  const dropPaper = async (pids: string[], fid: string) => {
    const ids = pids.filter((id) => { const p = papers.find((x) => x.id === id); return p && !p.folders.includes(fid); });
    if (!ids.length) return;
    const r = await runBatch("add_folder", ids, fid);
    if (r && pids.length > 1 && !r.failed.length && !r.skipped.length) setInfo(t("lib.addedToFolder", { count: r.ok.length, name: folderName(fid) || "" }));
  };
  const addPickedToFolder = async () => {
    const choices = folderChoices();
    if (!choices.length) { await notify(t("lib.noFoldersYet")); return; }
    const fid = await pick(t("lib.pickFolder", { count: picked.size }), choices);
    if (!fid) return;
    const r = await runBatch("add_folder", pickedIds(), fid);
    if (r && !r.failed.length && !r.skipped.length) setInfo(t("lib.addedToFolder", { count: r.ok.length, name: folderName(fid) || "" }));
  };
  const removePickedFromFolder = async () => {
    if (curFolder) await runBatch("remove_folder", pickedIds(), curFolder);
  };
  const trashPicked = async () => {  // no question, an undo instead (like a single delete)
    const ids = pickedIds();
    const r = await runBatch("trash", ids);
    if (r?.ok.length) setUndo(papers.filter((p) => r.ok.includes(p.id)));
    if (r && !r.failed.length) setPicked(new Set());
  };
  const restorePicked = async () => { await runBatch("restore", pickedIds()); };
  const purgePicked = async () => {
    const ids = pickedIds();
    if (await confirmBox(t("lib.purgeManyConfirm", { count: ids.length }), { ok: t("lib.purge"), danger: true })) await runBatch("purge", ids);
  };
  const exportPicked = () => {  // the download itself is the link's; say what was left out
    const none = papers.filter((p) => picked.has(p.id) && p.bib_status === "unresolved").length;
    setInfo(none ? t("lib.exportSkipped", { count: none }) : "");
  };
  const copyPickedBib = async () => {
    const text = api.exportText(null, pickedIds());
    try {
      const how = await copyText(text);
      const n = ((await text).match(/^@/gm) || []).length;
      setErr(""); setInfo(t(how === "copied" ? "lib.copiedAll" : "lib.copyAllManually", { count: n }));
    } catch (e: any) { setErr(t("lib.exportFailed", { message: e.message })); }
  };
  const removeFromFolder = async (p: PaperSummary) => {
    if (!curFolder) return;
    refocus.current = !!document.activeElement?.closest(".pactions");
    await api.patchPaper(p.id, { folders: p.folders.filter((f) => f !== curFolder) });
    reload();
  };
  const deletePaper = async (p: PaperSummary) => {  // to the trash: no question, an undo instead
    refocus.current = !!document.activeElement?.closest(".pactions");  // its row goes: keep focus in the list header
    try { await api.deletePaper(p.id); setUndo([p]); setErr(""); reload(); } catch (e: any) { setErr(e.message); }
  };
  const restore = async (p: PaperSummary) => {
    try { const r = await api.restorePaper(p.id); if (r.key_renamed) setRekeyed((prev) => [...prev, r.key_renamed!]); if (undo?.some((u) => u.id === p.id)) setUndo(null); reload(); } catch (e: any) { setErr(e.message); }
  };
  const undoTrash = async (ps: PaperSummary[]) => {  // one request brings all of them back
    const r = await runBatch("restore", ps.map((p) => p.id));
    if (r) setUndo(null);
  };
  const purge = async (p: PaperSummary) => {
    if (await confirmBox(t("lib.purgeConfirm", { title: p.title || t("common.untitled") }), { ok: t("common.delete"), danger: true })) { await api.purgePaper(p.id); reload(); }
  };
  const copyBib = async () => {
    const text = api.exportText(curFolder);
    try {
      const how = await copyText(text);
      const n = ((await text).match(/^@/gm) || []).length;
      setErr(t(how === "copied" ? "lib.copiedAll" : "lib.copyAllManually", { count: n }));
    } catch (e: any) { setErr(t("lib.exportFailed", { message: e.message })); }
  };

  const inTrash = sel.kind === "trash";
  const title = sel.kind === "all" ? t("lib.all") : sel.kind === "unfiled" ? t("lib.unfiled") : inTrash ? t("lib.trash") : folderName(sel.id) || "";
  const firstRun = sel.kind === "all" && !q && !papers.length;
  const allPicked = papers.length > 0 && papers.every((p) => picked.has(p.id));
  const counts = {
    unresolved: papers.filter((p) => p.bib_status === "unresolved").length,
    preprint: papers.filter((p) => p.is_preprint).length,
  };

  return (
    <div className="lib"
      onDragOver={(e) => { if (e.dataTransfer.types.includes("Files")) e.preventDefault(); }}
      onDrop={(e) => { if (e.dataTransfer.files.length) { e.preventDefault(); doUpload(e.dataTransfer.files); } }}>
      <aside className="sidebar">
        <div className="brand"><span className="logo">S</span> Snowlit</div>
        <div className={"folder" + (sel.kind === "all" ? " active" : "")} onClick={() => setSel({ kind: "all" })}><LibraryIcon size={16} />{t("lib.all")}</div>
        <div className={"folder" + (sel.kind === "unfiled" ? " active" : "")} onClick={() => setSel({ kind: "unfiled" })}><Inbox size={16} />{t("lib.unfiled")}</div>
        <div className={"folder" + (inTrash ? " active" : "")} onClick={() => setSel({ kind: "trash" })}><Trash2 size={16} />{t("lib.trash")}{trashCount > 0 && <small className="fcount">{trashCount}</small>}</div>
        <div className="side-h">{t("common.folders")} <button className="icon" title={t("lib.newFolderName")} aria-label={t("lib.newFolderName")} onClick={async () => { const n = await ask(t("lib.newFolderName")); if (n) { await api.createFolder(n, null); loadFolders(); } }}><FolderPlus size={15} /></button></div>
        <div className="tree"
          onDragOver={(e) => { if (e.dataTransfer.types.includes("snowlit/folder")) e.preventDefault(); }}
          onDrop={async (e) => { const fid = e.dataTransfer.getData("snowlit/folder"); if (fid && e.target === e.currentTarget) { await api.updateFolder(fid, { parent: null }); loadFolders(); } }}>
          {roots.map((f) => <FolderNode key={f.id} f={f} all={folders} sel={sel} setSel={setSel} depth={0} onDropPaper={dropPaper} reload={reload} />)}
          {!roots.length && <p className="hint">{t("lib.emptyTree")}</p>}
        </div>
        <div className="side-foot">
          <span className={"dot " + conn} /> <span className="grow">{t(conn === "ok" ? "lib.connOk" : conn === "down" ? "lib.connDown" : "lib.connChecking")}</span>
          <button className="icon" title={t("reader.theme")} aria-label={t("reader.theme")} onClick={() => { setTheme(dark ? "light" : "dark"); setDark(!dark); }}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button>
          <button className="icon" title={t("common.settings")} aria-label={t("common.settings")} onClick={() => onSettings()}><SettingsIcon size={17} /></button>
        </div>
      </aside>

      <main className="lib-main">
        <div className="toolbar">
          <input className="grow" placeholder={t("lib.importPlaceholder")} value={imp}
            onChange={(e) => setImp(e.target.value)} onKeyDown={(e) => e.key === "Enter" && doImport()} />
          <button onClick={doImport} disabled={!!busy}>{t("lib.import")}</button>
          <button className="ghost" onClick={() => fileRef.current?.click()} disabled={!!busy}><Upload size={15} aria-hidden />{t("lib.upload")}</button>
          <button className="ghost" title={t("lib.importBibTitle")} onClick={() => setBibImport(true)} disabled={!!busy}><FileText size={15} aria-hidden />{t("lib.importBib")}</button>
          <input ref={fileRef} type="file" accept="application/pdf" multiple hidden onChange={(e) => e.target.files && doUpload(e.target.files)} />
        </div>
        <div className={"list-head" + (inTrash ? " trash" : "")}>
          {papers.length > 0 && <input type="checkbox" className="pick-all" checked={allPicked}
            ref={(el) => { pickAll.current = el; if (el) el.indeterminate = picked.size > 0 && !allPicked; }}
            title={t("lib.selectAll")} aria-label={t("lib.selectAll")}
            onChange={() => setPicked(allPicked ? new Set() : new Set(papers.map((p) => p.id)))} />}
          <h2>{title} <small>{t("lib.count", { count: papers.length })}</small></h2>
          {!inTrash && <input type="search" className="search" placeholder={t("lib.searchPlaceholder")} aria-label={t("lib.searchPlaceholder")} value={qInput}
            onChange={(e) => setQInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape" && qInput) { e.stopPropagation(); setQInput(""); } }} />}
          {!inTrash && <select className="sort" value={sortBy} title={t("lib.sortLabel")} aria-label={t("lib.sortLabel")}
            onChange={(e) => setSortBy(e.target.value as SortBy)}>
            {SORTS.map(([k, label]) => <option key={k} value={k}>{t(label)}</option>)}
          </select>}
          {picked.size > 0 ? (
            <div className="selbar" role="toolbar" aria-label={t("lib.selectionActions")}>
              <span className="selcount" aria-live="polite">{t("lib.selectedCount", { count: picked.size })}</span>
              {inTrash ? <>
                <button className="ghost" onClick={restorePicked}>{t("lib.restore")}</button>
                <button className="ghost danger" onClick={purgePicked}>{t("lib.purge")}</button>
              </> : <>
                <button className="ghost" onClick={addPickedToFolder}><FolderPlus size={14} aria-hidden />{t("lib.addToFolder")}</button>
                {curFolder && <button className="ghost" title={t("lib.removeFromFolderTitle")} onClick={removePickedFromFolder}>{t("lib.removeFromFolder")}</button>}
                <a className="btn ghost" href={api.exportUrl(null, pickedIds())} download onClick={exportPicked}>{t("lib.exportBib")}</a>
                <button className="ghost" onClick={copyPickedBib}>{t("common.copyBibtex")}</button>
                <button className="ghost danger" title={t("lib.toTrashTitle")} onClick={trashPicked}><Trash2 size={14} aria-hidden />{t("lib.toTrash")}</button>
              </>}
              <button className="icon" title={t("lib.clearSelection")} aria-label={t("lib.clearSelection")} onClick={clearPicked}><X size={15} /></button>
            </div>
          ) : <>
            {!inTrash && (papers.length
              ? <a className="btn" href={api.exportUrl(curFolder)} download>{t("lib.exportBib")}</a>
              : <button disabled>{t("lib.exportBib")}</button>)}
            {!inTrash && <button onClick={copyBib} disabled={!papers.length}>{t("common.copyBibtex")}</button>}
          </>}
        </div>
        {ai && !ai.ready && !firstRun && (
          <div className="notice soft">{t("lib.aiMissing")} <button className="link" onClick={() => onSettings("ai")}>{t("lib.connectAI")}</button></div>
        )}
        {undo && !inTrash && (
          <div className="notice">{undo.length === 1
            ? t("lib.movedToTrash", { title: undo[0].title || t("common.untitled") })
            : t("lib.movedManyToTrash", { count: undo.length })}{" "}
            <button className="link" onClick={() => undoTrash(undo)}>{t("lib.undo")}</button>
            <button className="link" onClick={() => setUndo(null)}>{t("common.close")}</button></div>
        )}
        {inTrash && papers.length > 0 && <div className="notice soft">{t("lib.trashHint")}</div>}
        {rekeyed.length > 0 && <div className="notice warn" role="status">
          {t("lib.keysRenamed", { keys: rekeyed.map((k) => `${k.from} → ${k.to}`).join(", ") })}{" "}
          <button className="link" onClick={() => setRekeyed([])}>{t("common.close")}</button></div>}
        {info && !busy && !err && <div className="notice" role="status">{info}{" "}
          <button className="link" onClick={() => setInfo("")}>{t("common.close")}</button></div>}
        {(busy || err) && <div className={"notice" + (err ? " warn" : "")}>{busy && <span className="spin" />} {busy || err}</div>}
        {!inTrash && (counts.unresolved > 0 || counts.preprint > 0) && (
          <div className="notice soft">
            {[counts.unresolved > 0 && t("lib.unresolvedCount", { count: counts.unresolved }),
              counts.preprint > 0 && t("lib.preprintCount", { count: counts.preprint })].filter(Boolean).join(" · ")}{" "}
            {counts.preprint > 0 && <button className="link" onClick={async () => { setBusy(t("bib.checkingUpgrade")); try { await api.checkAllUpgrades(); } finally { setBusy(""); loadPapers(); } }}>{t("bib.checkUpgrade")}</button>}
          </div>
        )}
        <div className={"plist" + (picked.size ? " picking" : "")}>
          {papers.map((p) => (<Fragment key={p.id}>
            <div className={"prow" + (inTrash ? " trashed" : "") + (picked.has(p.id) ? " picked" : "")} draggable={!inTrash}
              onDragStart={(e) => e.dataTransfer.setData("snowlit/paper", picked.has(p.id) ? pickedIds().join(",") : p.id)}
              onDoubleClick={(e) => !inTrash && !(e.target as HTMLElement).closest(".pcheck") && go(`/paper/${p.id}`)}>
              <label className="pcheck" onMouseDown={(e) => e.shiftKey && e.preventDefault() /* no text selection */}
                onClick={(e) => e.stopPropagation()}>
                <input type="checkbox" checked={picked.has(p.id)}
                  aria-label={t("lib.selectPaper", { title: p.title || t("common.untitled") })}
                  onChange={(e) => togglePick(p, (e.nativeEvent as MouseEvent).shiftKey)} />
              </label>
              <div className="pmain" onMouseDown={(e) => (e.shiftKey || e.metaKey || e.ctrlKey) && e.preventDefault()}
                onClick={(e) => {
                  // Cmd/Ctrl+click checks a row, Shift+click a range; a plain click opens the paper (in the trash, checks it)
                  if ((e.target as HTMLElement).closest("a")) e.preventDefault();  // the title link: handled here
                  if (e.shiftKey || e.metaKey || e.ctrlKey || inTrash) togglePick(p, e.shiftKey);
                  else go(`/paper/${p.id}`);
                }}>
                {inTrash
                  ? <div className="ptitle">{p.title || <i>{t("common.untitled")}</i>}</div>
                  : <a className="ptitle" href={`#/paper/${p.id}`} draggable={false}>{p.title || <i>{t("common.untitled")}</i>}</a>}
                <div className="pmeta">
                  {p.authors.length > 4 ? t("common.etAl", { authors: p.authors.slice(0, 4).join(", ") }) : p.authors.join(", ")}
                  {(p.venue || p.year) && <> · <span className="venue" title={p.venue}>{venueLine(p)}</span></>}
                </div>
                <div className="ptags">
                  <BibBadge status={p.bib_status} preprint={p.is_preprint} />
                  {p.has_upgrade && <span className="badge up">{t("lib.hasUpgrade")}</span>}
                  {p.has_candidate && !p.review?.candidates && <span className="badge warn">{t("lib.reviewCandidate")}</span>}
                  {p.imported && <span className="badge warn">{t("lib.importedUnverified")}</span>}
                  {!inTrash && <ReviewBadge id={p.id} state={p.review?.state} foundBy={p.review?.found_by} error={p.review?.lookup_error} open={reviewOpen.has(p.id)}
                    onToggle={() => toggleReview(p.id)} onClose={() => closeReview(p.id)} />}
                  {p.bib_key && <code className="key">{p.bib_key}</code>}
                  {!p.has_pdf && <span className="badge muted">{t("lib.noPdf")}</span>}
                  {sel.kind === "all" && p.folders.map((f) => folderName(f) && <span key={f} className="badge folder-b">{folderName(f)}</span>)}
                </div>
                {reviewOpen.has(p.id) && !inTrash && <RowReview id={p.id} onChanged={loadPapers} onClose={() => closeReview(p.id)} />}
              </div>
              <div className="pactions">
                {inTrash ? <>
                  <button className="ghost" onClick={() => restore(p)}>{t("lib.restore")}</button>
                  <button className="ghost danger" onClick={() => purge(p)}>{t("lib.purge")}</button>
                </> : <>
                  {curFolder && <button className="ghost" title={t("lib.removeFromFolderTitle")} onClick={() => removeFromFolder(p)}>{t("lib.removeFromFolder")}</button>}
                  <button className="ghost danger" title={t("lib.toTrashTitle")} onClick={() => deletePaper(p)}>{t("lib.toTrash")}</button>
                </>}
              </div>
            </div>
          </Fragment>))}
          {firstRun && <div className="welcome">
            <h3>{t("lib.welcomeTitle")}</h3>
            <ol>
              <li className={ai?.ready ? "done" : ""}>
                <b>{t("lib.stepAI")}</b>
                {ai?.ready ? <span className="ok">{t("lib.stepAIDone", { name: ai.name })}</span>
                  : <><span>{t("lib.stepAIHint")}</span> <button onClick={() => onSettings("ai")}>{t("lib.connectAI")}</button></>}
              </li>
              <li><b>{t("lib.stepImport")}</b><span>{t("lib.emptyHint")}</span></li>
              <li><b>{t("lib.stepWhere")}</b><span>{t("lib.stepWhereHint")} <code>{libPath}</code></span></li>
            </ol>
          </div>}
          {!papers.length && !firstRun && <div className="empty">
            <p>{inTrash ? t("lib.trashEmpty") : q ? t("lib.noMatch", { q }) : t("lib.empty")}</p>
            {!inTrash && !q && <p className="hint">{t("lib.emptyHint")}</p>}
          </div>}
        </div>
      </main>
      {bibImport && <BibImport folders={folders} folder={curFolder} onClose={() => { setBibImport(false); reload(); }} onChanged={reload} />}
    </div>
  );
}

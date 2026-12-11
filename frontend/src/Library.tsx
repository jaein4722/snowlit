import { useEffect, useMemo, useRef, useState } from "react";
import { api, Folder, PaperSummary } from "./api";
import { ask, confirmBox, notify } from "./dialogs";
import { go } from "./main";
import { BibBadge } from "./BibPanel";
import { copyText } from "./clipboard";
import { t } from "./i18n";
import { isDark, setTheme } from "./theme";
import { ChevronDown, ChevronRight, FolderPlus, Inbox, Library as LibraryIcon, Moon, Pencil, Plus, Settings as SettingsIcon, Sun, Trash2, Upload, X } from "lucide-react";

type Sel = { kind: "all" } | { kind: "unfiled" } | { kind: "trash" } | { kind: "folder"; id: string };

function FolderNode({ f, all, sel, setSel, depth, onDropPaper, reload }: {
  f: Folder; all: Folder[]; sel: Sel; setSel: (s: Sel) => void; depth: number;
  onDropPaper: (pid: string, fid: string) => void; reload: () => void;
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
          if (pid) onDropPaper(pid, f.id);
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

export default function Library({ onSettings }: { onSettings: () => void }) {
  const [folders, setFolders] = useState<Folder[]>([]);
  const [papers, setPapers] = useState<PaperSummary[]>([]);
  const [sel, setSelRaw] = useState<Sel>(() => { try { return JSON.parse(sessionStorage.getItem("snowlit.sel") || "") } catch { return { kind: "all" } } });
  const setSel = (s: Sel) => { sessionStorage.setItem("snowlit.sel", JSON.stringify(s)); setSelRaw(s); };
  const [q, setQ] = useState("");
  const [imp, setImp] = useState("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [conn, setConn] = useState<"ok" | "down" | "?">("?");
  const [libPath, setLibPath] = useState("");
  const [ai, setAi] = useState<{ name: string; ready: boolean } | null>(null);
  const [trashCount, setTrashCount] = useState(0);
  const [undo, setUndo] = useState<PaperSummary | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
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
    api.trash().then((ts) => setTrashCount(ts.length)).catch(() => {});
    const req = v.sel.kind === "trash" ? api.trash() : api.papers({ folder: v.curFolder, q: v.q, unfiled: v.sel.kind === "unfiled" });
    return req.then((ps) => { if (n === loadSeq.current) setPapers(ps); });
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
  useEffect(() => { loadPapers().catch((e) => setErr(e.message)); }, [JSON.stringify(sel), q]);

  const roots = useMemo(() => folders.filter((f) => !f.parent || !folders.some((x) => x.id === f.parent)).sort((a, b) => a.name.localeCompare(b.name)), [folders]);
  const folderName = (id: string) => folders.find((f) => f.id === id)?.name;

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
  const dropPaper = async (pid: string, fid: string) => {
    const p = papers.find((x) => x.id === pid);
    if (!p || p.folders.includes(fid)) return;
    await api.patchPaper(pid, { folders: [...p.folders, fid] });
    reload();
  };
  const removeFromFolder = async (p: PaperSummary) => {
    if (!curFolder) return;
    await api.patchPaper(p.id, { folders: p.folders.filter((f) => f !== curFolder) });
    reload();
  };
  const deletePaper = async (p: PaperSummary) => {  // to the trash: no question, an undo instead
    try { await api.deletePaper(p.id); setUndo(p); setErr(""); reload(); } catch (e: any) { setErr(e.message); }
  };
  const restore = async (p: PaperSummary) => {
    try { await api.restorePaper(p.id); if (undo?.id === p.id) setUndo(null); reload(); } catch (e: any) { setErr(e.message); }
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
          <button className="icon" title={t("common.settings")} aria-label={t("common.settings")} onClick={onSettings}><SettingsIcon size={17} /></button>
        </div>
      </aside>

      <main className="lib-main">
        <div className="toolbar">
          <input className="grow" placeholder={t("lib.importPlaceholder")} value={imp}
            onChange={(e) => setImp(e.target.value)} onKeyDown={(e) => e.key === "Enter" && doImport()} />
          <button onClick={doImport} disabled={!!busy}>{t("lib.import")}</button>
          <button className="ghost" onClick={() => fileRef.current?.click()} disabled={!!busy}><Upload size={15} aria-hidden />{t("lib.upload")}</button>
          <input ref={fileRef} type="file" accept="application/pdf" multiple hidden onChange={(e) => e.target.files && doUpload(e.target.files)} />
        </div>
        <div className="list-head">
          <h2>{title} <small>{t("lib.count", { count: papers.length })}</small></h2>
          {!inTrash && <input className="search" placeholder={t("lib.searchPlaceholder")} value={q} onChange={(e) => setQ(e.target.value)} />}
          {!inTrash && (papers.length
            ? <a className="btn" href={api.exportUrl(curFolder)} download>{t("lib.exportBib")}</a>
            : <button disabled>{t("lib.exportBib")}</button>)}
          {!inTrash && <button onClick={copyBib} disabled={!papers.length}>{t("common.copyBibtex")}</button>}
        </div>
        {ai && !ai.ready && !firstRun && (
          <div className="notice soft">{t("lib.aiMissing")} <button className="link" onClick={onSettings}>{t("lib.connectAI")}</button></div>
        )}
        {undo && !inTrash && (
          <div className="notice">{t("lib.movedToTrash", { title: undo.title || t("common.untitled") })}{" "}
            <button className="link" onClick={() => restore(undo)}>{t("lib.undo")}</button>
            <button className="link" onClick={() => setUndo(null)}>{t("common.close")}</button></div>
        )}
        {inTrash && papers.length > 0 && <div className="notice soft">{t("lib.trashHint")}</div>}
        {(busy || err) && <div className={"notice" + (err ? " warn" : "")}>{busy && <span className="spin" />} {busy || err}</div>}
        {!inTrash && (counts.unresolved > 0 || counts.preprint > 0) && (
          <div className="notice soft">
            {counts.unresolved > 0 && <>{t("lib.unresolvedCount", { count: counts.unresolved })} · </>}
            {counts.preprint > 0 && <>{t("lib.preprintCount", { count: counts.preprint })} </>}
            {counts.preprint > 0 && <button className="link" onClick={async () => { setBusy(t("bib.checkingUpgrade")); try { await api.checkAllUpgrades(); } finally { setBusy(""); loadPapers(); } }}>{t("bib.checkUpgrade")}</button>}
          </div>
        )}
        <div className="plist">
          {papers.map((p) => (
            <div key={p.id} className={"prow" + (inTrash ? " trashed" : "")} draggable={!inTrash}
              onDragStart={(e) => e.dataTransfer.setData("snowlit/paper", p.id)}
              onDoubleClick={() => !inTrash && go(`/paper/${p.id}`)}>
              <div className="pmain" onClick={() => !inTrash && go(`/paper/${p.id}`)}>
                <div className="ptitle">{p.title || <i>{t("common.untitled")}</i>}</div>
                <div className="pmeta">
                  {p.authors.length > 4 ? t("common.etAl", { authors: p.authors.slice(0, 4).join(", ") }) : p.authors.join(", ")}
                  {(p.venue || p.year) && <> · <span className="venue" title={p.venue}>{venueLine(p)}</span></>}
                </div>
                <div className="ptags">
                  <BibBadge status={p.bib_status} preprint={p.is_preprint} />
                  {p.has_upgrade && <span className="badge up">{t("lib.hasUpgrade")}</span>}
                  {p.has_candidate && <span className="badge warn">{t("lib.reviewCandidate")}</span>}
                  {p.bib_key && <code className="key">{p.bib_key}</code>}
                  {!p.has_pdf && <span className="badge muted">{t("lib.noPdf")}</span>}
                  {sel.kind === "all" && p.folders.map((f) => folderName(f) && <span key={f} className="badge folder-b">{folderName(f)}</span>)}
                </div>
              </div>
              <div className="pactions">
                {inTrash ? <>
                  <button className="ghost" onClick={() => restore(p)}>{t("lib.restore")}</button>
                  <button className="ghost danger" onClick={() => purge(p)}>{t("lib.purge")}</button>
                </> : <>
                  {curFolder && <button className="ghost" title={t("lib.removeFromFolderTitle")} onClick={() => removeFromFolder(p)}>{t("lib.removeFromFolder")}</button>}
                  <button className="ghost danger" title={t("lib.toTrashTitle")} onClick={() => deletePaper(p)}>{t("common.delete")}</button>
                </>}
              </div>
            </div>
          ))}
          {firstRun && <div className="welcome">
            <h3>{t("lib.welcomeTitle")}</h3>
            <ol>
              <li className={ai?.ready ? "done" : ""}>
                <b>{t("lib.stepAI")}</b>
                {ai?.ready ? <span className="ok">{t("lib.stepAIDone", { name: ai.name })}</span>
                  : <><span>{t("lib.stepAIHint")}</span> <button onClick={onSettings}>{t("lib.connectAI")}</button></>}
              </li>
              <li><b>{t("lib.stepImport")}</b><span>{t("lib.emptyHint")}</span></li>
              <li><b>{t("lib.stepWhere")}</b><span>{t("lib.stepWhereHint")} <code>{libPath}</code></span></li>
            </ol>
          </div>}
          {!papers.length && !firstRun && <div className="empty">
            <p>{t(inTrash ? "lib.trashEmpty" : "lib.empty")}</p>
            {!inTrash && <p className="hint">{t("lib.emptyHint")}</p>}
          </div>}
        </div>
      </main>
    </div>
  );
}

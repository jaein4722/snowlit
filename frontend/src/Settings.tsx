import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { BookOpen, ChartColumn, Library, Plug, Puzzle, Quote, Scale, Search, Server, SlidersHorizontal, Sparkles, type LucideIcon } from "lucide-react";
import { AIConnections, AIFeatures, UsageTotals, useAI } from "./AISettings";
import DecisionSettings from "./DecisionSettings";
import { api, conn } from "./api";
import { confirmBox, notify } from "./dialogs";
import { applyLanguageSetting, t, type Key } from "./i18n";
import { Bib, Connection, Extension, General, LibrarySection, Reading } from "./settings/sections";
import { Row, ViewCtx, type RowState } from "./settings/ui";

/** The sections, in sidebar order. `intro` is the one line under the section's title. */
const SECTIONS: { id: string; title: Key; intro?: Key; icon: LucideIcon }[] = [
  { id: "general", title: "settings.sec.general", icon: SlidersHorizontal },
  { id: "library", title: "settings.sec.library", intro: "settings.sec.libraryIntro", icon: Library },
  { id: "reading", title: "settings.sec.reading", intro: "settings.sec.readingIntro", icon: BookOpen },
  { id: "bibtex", title: "settings.sec.bibtex", intro: "settings.sec.bibtexIntro", icon: Quote },
  { id: "ai", title: "ai.title", intro: "ai.intro", icon: Plug },
  { id: "features", title: "ai.featuresTitle", intro: "ai.feature.hint", icon: Sparkles },
  { id: "decision", title: "decision.title", intro: "decision.hint", icon: Scale },
  { id: "usage", title: "ai.usage.title", icon: ChartColumn },
  { id: "extension", title: "settings.extension", icon: Puzzle },
  { id: "connection", title: "settings.connection", intro: "settings.connectionIntro", icon: Server },
];
const AI_SECTIONS = ["ai", "features", "decision"];
const LAST = "snowlit.settings.section";   // the section shown last (this browser only)
export const REOPEN = "snowlit.settings.reopen";  // set before a reload that should bring Settings back

const store = {
  get: (k: string, s = localStorage) => { try { return s.getItem(k); } catch { return null; } },
  set: (k: string, v: string, s = localStorage) => { try { s.setItem(k, v); } catch { /* private window */ } },
};
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
/** Top-level settings that differ from what the server last confirmed: only these are sent. */
const changed = (s: any, base: any) => Object.keys(s).filter((k) => !same(s[k], base[k]));
const isObj = (x: unknown): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x);
/** `now` with every value that is still `from` set back to `to`; a value changed since (a newer edit) is kept.
 *  Rolls back a failed save without losing edits made while it was on its way, also inside one object (providers);
 *  with the two swapped it puts a failed save back for a retry. */
const undo = (now: any, from: any, to: any): any => {
  if (same(now, from)) return to;
  if (!isObj(now) || !isObj(from) || !isObj(to)) return now;
  const n: Record<string, unknown> = { ...now };
  for (const k of new Set([...Object.keys(now), ...Object.keys(from), ...Object.keys(to)])) {
    const v = undo(now[k], from[k], to[k]);
    if (v === undefined) delete n[k]; else n[k] = v;
  }
  return n;
};
type Failed = { sent: Record<string, any>; before: Record<string, any>; rows: string[]; section: string; text: string };

/** A field whose edits are kept until it loses focus (or Enter), so half-typed text is never saved. */
const isText = (el: Element | null) => el instanceof HTMLTextAreaElement
  || (el instanceof HTMLInputElement && !["checkbox", "radio", "button", "submit", "range", "color"].includes(el.type));

export default function Settings({ onClose, initial }: { onClose: () => void; initial?: string }) {
  const [s, setS] = useState<any>(null);
  const [err, setErr] = useState("");
  const [section, setSection] = useState(() => {
    const want = initial || store.get(LAST) || "general";
    return SECTIONS.some((x) => x.id === want) ? want : "general";
  });
  const [query, setQuery] = useState("");
  const [folds, setFolds] = useState<Record<string, boolean>>({});
  const [status, setStatus] = useState<Record<string, RowState>>({});
  const [empty, setEmpty] = useState(false);
  const dialog = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);

  // ---------------------------------------------------------- saving: each change on its own, no Save button
  const sRef = useRef<any>(null);       // the settings as shown
  const snap = useRef<any>(null);       // the settings as the server last confirmed them
  const lastRow = useRef("");           // the row the user is working in
  const touched = useRef(new Set<string>());  // rows changed since the last save
  const timer = useRef<number>();
  const busy = useRef(false), again = useRef(false);
  const clearTimers = useRef<Record<string, number>>({});
  const alive = useRef(true);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState<Failed | null>(null);   // the last save that did not go through, for a retry
  const failedRef = useRef<Failed | null>(null);
  const [closing, setClosing] = useState(false);
  const closeBlocked = useRef<Failed | null>(null);  // a failure Close already stopped at once: the next Close goes
  const sectionOf = useRef<Record<string, string>>({});  // the section each changed row is in
  const retryBtn = useRef<HTMLButtonElement>(null);
  // the button that opened Settings gets the focus back when it closes
  const opener = useRef<HTMLElement | null>(document.activeElement instanceof HTMLElement ? document.activeElement : null);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      const el = opener.current;
      window.setTimeout(() => { if (el?.isConnected && !document.querySelector(".modal-bg")) el.focus(); }, 0);
    };
  }, []);
  sRef.current = s;

  useEffect(() => {
    api.settings().then((x) => { snap.current = x; setS(x); }).catch((e) => setErr(t("settings.connectError", { message: e.message })));
  }, []);

  const mark = (rows: string[], st: RowState | null) => {
    setStatus((old) => {
      const n = { ...old };
      for (const r of rows) if (st) n[r] = st; else delete n[r];
      return n;
    });
    for (const r of rows) {
      window.clearTimeout(clearTimers.current[r]);
      if (st?.ok) clearTimers.current[r] = window.setTimeout(() => mark([r], null), 1800);
    }
  };
  const sectionRef = useRef("");
  const reload = () => { store.set(REOPEN, sectionRef.current, sessionStorage); location.reload(); };
  /** Change the settings shown and the ref at once, so a save that follows right away sees the change. */
  const apply = (f: (o: any) => any) => { sRef.current = f(sRef.current); setS(f); };

  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (busy.current) { again.current = true; return; }
    const cur = sRef.current, base = snap.current;
    if (!cur || !base) return;
    let keys = changed(cur, base);
    if (!keys.length) return;
    busy.current = true;
    setSaving(true);
    try {
      if (keys.includes("library_dir")) {
        const ok = await confirmBox(t("settings.libraryDirConfirm", { path: cur.library_dir }), { ok: t("settings.libraryDirUse") });
        if (!ok) {
          apply((o: any) => ({ ...o, library_dir: base.library_dir }));
          keys = keys.filter((k) => k !== "library_dir");
          if (!keys.length) return;
        }
      }
      const rows = [...touched.current];
      touched.current.clear();
      const body = Object.fromEntries(keys.map((k) => [k, cur[k]]));
      try {
        const r = await api.saveSettings(body);
        snap.current = r;
        // a connection moved to another address or kind loses its saved key on the server (never sent elsewhere)
        const cleared = keys.includes("providers")
          ? Object.keys(r.providers || {}).filter((p) => cur.providers?.[p]?.api_key && !r.providers[p].api_key) : [];
        // take the server's copy (secrets come back masked) of what did not change again meanwhile
        apply((o: any) => {
          const n = { ...o };
          for (const k of Object.keys(r)) if (same(o[k], cur[k])) n[k] = r[k];
          if (n.providers !== r.providers) for (const p of cleared)
            if (n.providers?.[p]?.api_key === cur.providers[p].api_key) n.providers = { ...n.providers, [p]: { ...n.providers[p], api_key: "" } };
          return n;
        });
        mark(rows, { ok: true, text: t("settings.savedRow") });
        if (failedRef.current && Object.keys(failedRef.current.sent).every((k) => keys.includes(k))) setFail(null);
        if (!failedRef.current) setErr("");
        mark(cleared.map((p) => "conn-" + p), { ok: false, text: t("ai.keyCleared") });
        const tok: string = cur.server?.token || "";
        if (keys.includes("server") && tok && !tok.startsWith("••••") && tok !== conn.token) conn.token = tok;  // or this browser locks itself out
        if (keys.includes("ui_language") && applyLanguageSetting(r.ui_language)) reload();  // redraw in the new language
        else if (keys.includes("library_dir")) reload();  // the server has switched; show the new library behind
      } catch (e: any) {
        // a failed save keeps the previous value of what it sent, but an edit made meanwhile stays (and is sent next)
        const before = Object.fromEntries(keys.map((k) => [k, base[k]]));
        apply((o: any) => { const n = { ...o }; for (const k of keys) n[k] = undo(o[k], body[k], base[k]); return n; });
        // never a silent revert: the row says why, and so does the top of Settings (the row may be in another
        // section, or every save is refused, e.g. a 403 or 415 from the server); after Settings closed, a notice
        const text = t("settings.saveFailed", { message: e.message });
        mark(rows, { ok: false, text });
        setFail({ sent: body, before, rows, section: sectionOf.current[rows[0]] || sectionRef.current, text });
        if (!alive.current) notify(text);
        else {
          setErr(text);
          if (!rows.some((r) => content.current?.querySelector(`[data-row="${CSS.escape(r)}"]`))) content.current?.scrollTo({ top: 0 });
        }
      }
    } finally {
      busy.current = false;
      if (again.current) { again.current = false; flush(); } else setSaving(false);
    }
  }, []);
  const setFail = (f: Failed | null) => { failedRef.current = f; setFailed(f); };

  /** Send the failed save again: its values come back where nothing newer replaced them. */
  const retry = () => {
    const f = failedRef.current;
    if (!f) return;
    setFail(null);
    setErr("");
    closeBlocked.current = null;
    f.rows.forEach((r) => touched.current.add(r));
    apply((o: any) => { const n = { ...o }; for (const k of Object.keys(f.sent)) n[k] = undo(o[k], f.before[k], f.sent[k]); return n; });
    flush();
  };

  // a change saves after a short pause (one PUT for quick clicks); a text field saves when it is left
  useEffect(() => {
    if (!s || !snap.current || !changed(s, snap.current).length) return;
    window.clearTimeout(timer.current);
    if (isText(document.activeElement) && dialog.current?.contains(document.activeElement)) return;
    timer.current = window.setTimeout(flush, 300);
  }, [s]);
  useEffect(() => () => { if (sRef.current && snap.current && changed(sRef.current, snap.current).length) flush(); }, []);

  /** setS for the sections: also notes the row being changed, for its "Saved". */
  const change = useCallback((f: (old: any) => any) => {
    if (lastRow.current) { touched.current.add(lastRow.current); sectionOf.current[lastRow.current] = sectionRef.current; }
    setS(f);
  }, []);
  const set = (path: string[], v: any) => change((old: any) => {
    const n = structuredClone(old);
    let o = n;
    path.slice(0, -1).forEach((k) => { o[k] = o[k] ?? {}; o = o[k]; });
    o[path[path.length - 1]] = v;
    return n;
  });
  const noteRow = (e: React.SyntheticEvent) => {
    const r = (e.target as Element).closest?.("[data-row]")?.getAttribute("data-row");
    if (r) lastRow.current = r;
  };
  /** Close once every change is saved: "Saving…" while one is on its way; a save that fails keeps Settings open
   *  on its row with "Try again" (a second Close then closes anyway). */
  const closingRef = useRef(false);
  const close = async () => {
    if (closingRef.current) return;
    (document.activeElement as HTMLElement | null)?.blur?.();
    closingRef.current = true;
    setClosing(true);
    try {
      for (let i = 0; i < 50; i++) {
        if (busy.current) { await new Promise((r) => window.setTimeout(r, 50)); continue; }
        if (sRef.current && snap.current && changed(sRef.current, snap.current).length && !failedRef.current) { await flush(); continue; }
        break;
      }
    } finally {
      closingRef.current = false;
      setClosing(false);
    }
    const f = failedRef.current;
    if (f && closeBlocked.current !== f) {
      closeBlocked.current = f;
      if (!q) setSection(f.section);
      window.requestAnimationFrame(() => {
        content.current?.querySelector(`[data-row="${CSS.escape(f.rows[0] || "")}"]`)?.scrollIntoView({ block: "nearest" });
        retryBtn.current?.focus();
      });
      return;
    }
    onClose();
  };

  // keyboard: focus starts on the open section in the sidebar, and Tab stays inside the dialog
  useEffect(() => {
    [...(dialog.current?.querySelectorAll<HTMLElement>(".set-nav button.on, .set-pick") || [])].find((el) => el.offsetParent !== null)?.focus();
  }, []);
  const trapTab = (e: React.KeyboardEvent) => {
    if (e.key !== "Tab" || !dialog.current) return;
    const all = [...dialog.current.querySelectorAll<HTMLElement>("button, input, select, textarea, a[href], [tabindex]")]
      .filter((el) => !(el as HTMLButtonElement).disabled && el.tabIndex >= 0 && el.offsetParent !== null);
    if (!all.length) return;
    const first = all[0], last = all[all.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };

  // Esc: first undo the field being typed in, then clear the search, then close
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "f" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); search.current?.focus(); search.current?.select(); return; }
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector(".dialog-bg")) return;  // a confirm box on top handles its own Esc
      const el = document.activeElement;
      const base = snap.current, cur = sRef.current;
      if (isText(el) && el !== search.current && base && cur && changed(cur, base).length) {
        setS((o: any) => { const n = { ...o }; for (const key of changed(o, base)) n[key] = base[key]; return n; });
        touched.current.clear();
        return;
      }
      if (query) { setQuery(""); return; }
      close();
    };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  });

  // ---------------------------------------------------------- sections and search
  const q = query.trim().toLowerCase();
  // model lists, readiness and usage are asked only for an opened section, never while searching
  const ai = useAI(s || { providers: {}, features: {} }, change, !!s && !q && AI_SECTIONS.includes(section));
  const pick = (id: string) => { setSection(id); setQuery(""); store.set(LAST, id); content.current?.scrollTo(0, 0); };

  const body = (id: string) => {
    if (!s) return id === "connection" ? <Connection s={null} set={set} reload={reload} /> : null;
    switch (id) {
      case "general": return <General s={s} set={set} />;
      case "library": return <LibrarySection s={s} set={set} />;
      case "reading": return <Reading s={s} set={set} />;
      case "bibtex": return <Bib s={s} set={set} />;
      case "ai": return <AIConnections s={s} ai={ai} />;
      case "features": return <AIFeatures s={s} ai={ai} />;
      case "decision": return <DecisionSettings s={s} update={ai.update} opt={ai.opt} />;
      case "usage": return q ? <Row id="usage" label={t("ai.usage.period")} desc={t("ai.usage.hint")} /> : <UsageTotals />;
      case "extension": return <Extension />;
      case "connection": return <Connection s={s} set={set} reload={reload} />;
    }
    return null;
  };
  const view = (all: boolean) => ({ query: q, all, status, folds, setFold: (id: string, open: boolean) => setFolds((f) => ({ ...f, [id]: open })) });
  useLayoutEffect(() => {
    const none = !!q && !!s && !content.current?.querySelector(".set-row");
    if (none !== empty) setEmpty(none);
  });

  const navKey = (e: React.KeyboardEvent, i: number) => {
    const to = e.key === "ArrowDown" ? i + 1 : e.key === "ArrowUp" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? SECTIONS.length - 1 : -2;
    if (to === -2) return;
    e.preventDefault();
    const j = (to + SECTIONS.length) % SECTIONS.length;
    pick(SECTIONS[j].id);
    (e.currentTarget.parentElement?.children[j] as HTMLElement | undefined)?.focus();
  };
  const cur = SECTIONS.find((x) => x.id === section)!;
  sectionRef.current = section;

  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div className="settings" ref={dialog} role="dialog" aria-modal="true" aria-label={t("common.settings")}
        onPointerDownCapture={noteRow} onFocusCapture={noteRow} onKeyDownCapture={noteRow} onClickCapture={noteRow} onChangeCapture={noteRow}
        onBlurCapture={(e) => { if (isText(e.target as Element)) { window.clearTimeout(timer.current); timer.current = window.setTimeout(flush, 0); } }}
        onKeyDown={(e) => { trapTab(e); if (e.key === "Enter" && e.target instanceof HTMLInputElement && isText(e.target) && e.target !== search.current) flush(); }}>
        <header className="set-head">
          <h2>{t("common.settings")}</h2>
          <button className="icon" onClick={close} aria-label={t("common.close")} title={t("common.close")}>✕</button>
        </header>
        <div className="set-side">
          <label className="set-search">
            <Search size={14} aria-hidden />
            <input ref={search} type="search" value={query} placeholder={t("settings.search")} aria-label={t("settings.search")}
              onChange={(e) => setQuery(e.target.value)} />
          </label>
          <nav className="set-nav" aria-label={t("common.settings")}>
            {SECTIONS.map((x, i) => <button key={x.id} type="button" className={!q && section === x.id ? "on" : ""}
              aria-current={!q && section === x.id ? "page" : undefined} tabIndex={section === x.id ? 0 : -1}
              onClick={() => pick(x.id)} onKeyDown={(e) => navKey(e, i)}>
              <x.icon size={15} /> <span>{t(x.title)}</span></button>)}
          </nav>
          <select className="set-pick" value={section} aria-label={t("settings.section")} onChange={(e) => pick(e.target.value)}>
            {SECTIONS.map((x) => <option key={x.id} value={x.id}>{t(x.title)}</option>)}
          </select>
        </div>
        <div className="set-main" ref={content}>
          {err && <div className="notice warn row between" role="alert">{err}
            {failed && <button ref={retryBtn} type="button" className="ghost" onClick={retry}>{t("settings.retry")}</button>}</div>}
          {!s && !err && <p className="muted"><span className="spin" /> {t("settings.loading")}</p>}
          {q
            ? <>
              {SECTIONS.map((x) => <section key={x.id} className="set-sec found">
                <h3><button type="button" className="link" onClick={() => pick(x.id)}>{t(x.title)}</button></h3>
                <ViewCtx.Provider value={view(t(x.title).toLowerCase().includes(q))}>{body(x.id)}</ViewCtx.Provider>
              </section>)}
              {empty && <p className="muted set-none">{t("settings.noMatch", { query })}</p>}
            </>
            : <section className="set-sec" aria-labelledby="set-title">
              <h3 id="set-title" className="set-title">{t(cur.title)}</h3>
              {cur.intro && <p className="set-intro">{t(cur.intro)}</p>}
              <ViewCtx.Provider value={view(true)}>{body(section)}</ViewCtx.Provider>
            </section>}
        </div>
        <footer className="set-foot">
          <small className={failed && !saving && !closing ? "warn" : "muted"} role="status">{saving || closing ? t("settings.saving")
            : failed ? t("settings.notSaved")
              : s && snap.current && changed(s, snap.current).length ? t("settings.pending") : t("settings.autosave")}</small>
          <button className="ghost" onClick={close}>{t("common.close")}</button>
        </footer>
      </div>
    </div>
  );
}

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AIText, Answered, api, Chat, Explanation, Folder, Highlight, PageBlocks, Paper, TranslationNote, TranslationStatus } from "./api";
import { go } from "./main";
import { Use, Who } from "./ModelPicker";
import PdfView, { Capture, PdfHandle, Selection, ZOOM_MAX, ZOOM_MIN } from "./PdfView";
import Markdown from "./Markdown";
import BibPanel, { BibBadge, CopyBibButton } from "./BibPanel";
import { copyText } from "./clipboard";
import EquationDialog from "./Equation";
import CitationCard, { entryAt } from "./Citation";
import { t, tn, type Key } from "./i18n";
import { confirmBox } from "./dialogs";
import { typeLabel } from "./AISettings";
import { decisionLabel, decisionUse } from "./decisions";
import { isDark, setTheme } from "./theme";
import type { EqRegion, RefEntry } from "./api";
import { BookMarked, Copy, Crop, Highlighter, Languages, Library as LibraryIcon, ListTree, Lightbulb, MessageSquare, Minus, Moon, Plus,
  ChevronDown, GripVertical, RotateCw, Send, Settings as SettingsIcon, Sparkles, Square, Sun, Trash2, X } from "lucide-react";
import type { CiteClick, LinkTarget } from "./PdfView";

type Tab = "ai" | "highlights" | "translate" | "bib";
const CAT_LABEL: Record<string, Key> = { contribution: "reader.cat.contribution", method: "reader.cat.method", result: "reader.cat.result", limitation: "reader.cat.limitation" };
const TABS: [Tab, Key, typeof Sparkles][] = [["ai", "reader.tab.summary", Sparkles], ["highlights", "reader.tab.highlights", Highlighter],
  ["translate", "reader.tab.translate", Languages], ["bib", "reader.tab.bib", BookMarked]];
const COLORS = ["yellow", "green", "blue", "pink"];
const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const TR_MODES: ["off" | "overlay" | "hover", Key, Key][] = [["off", "reader.trOff", "reader.trOffHint"],
  ["overlay", "reader.trOverlay", "reader.trOverlayHint"], ["hover", "reader.trHover", "reader.trHoverHint"]];
const SWATCH: Record<string, string> = { yellow: "#ffdd57", green: "#78cd96", blue: "#78aaeb", pink: "#f08cb4" };
/** Same passage, whatever the line breaks: how a new selection finds its kept explanation. */
const sameText = (a: string, b: string) => a.replace(/\s+/g, " ").trim() === b.replace(/\s+/g, " ").trim();

function useAsync() {
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [err, setErr] = useState("");
  const run = async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy((b) => ({ ...b, [key]: true })); setErr("");
    try { return await fn(); } catch (e: any) { setErr(e.message || String(e)); } finally { setBusy((b) => ({ ...b, [key]: false })); }
  };
  return { busy, err, setErr, run };
}

type Live = { text: string; status: string };

function LiveText({ live, onPage, hint }: { live?: Live; onPage: (p: number) => void; hint?: string }) {
  if (live?.text) return <><Markdown text={live.text} onPage={onPage} /><span className="cursor" /></>;
  return <p className="muted"><span className="spin" /> {live?.status || hint || t("reader.thinking")}</p>;
}

function AIBlock({ title, data, loading, live, onRun, onPage, cta, who, cfg, feature }: {
  title: string; data: AIText | null; loading: boolean; live?: Live; onRun: (force: boolean, use?: Use) => void; onPage: (p: number) => void; cta: string;
  who: (stored?: Answered) => string; cfg?: any; feature: string;
}) {
  return (
    <section className="aiblock">
      <div className="sec-h"><h3>{title}</h3>
        {data && !loading && <>
          <button className="icon" title={t("common.copy")} aria-label={t("common.copy")} onClick={() => copyText(data.text)}><Copy size={15} /></button>
          <button className="icon" title={t("reader.regenerate")} aria-label={t("reader.regenerate")} onClick={() => onRun(true)}><RotateCw size={15} /></button>
        </>}</div>
      {loading ? <LiveText live={live} onPage={onPage} hint={t("reader.requesting")} />
        : data ? <Markdown text={data.text} onPage={onPage} />
        : <button className="ai" onClick={() => onRun(false)}><Sparkles size={15} aria-hidden />{cta}</button>}
      <Who text={who(data && !loading ? data : undefined)} cfg={cfg} feature={feature} onPick={loading ? undefined : (u) => onRun(true, u)} />
    </section>
  );
}

export default function Reader({ id, onSettings }: { id: string; onSettings: (section?: string) => void }) {
  const [paper, setPaper] = useState<Paper | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [tab, setTab] = useState<Tab>(() => { const v = localStorage.getItem("snowlit.tab"); return TABS.some((x) => x[0] === v) ? v as Tab : "ai"; });
  const [panelOpen, setPanelOpen] = useState(() => localStorage.getItem("snowlit.panel") !== "closed");
  const openTab = (k: Tab) => { if (k === tab && panelOpen) setPanelOpen(false); else { setTab(k); setPanelOpen(true); } };
  const [cfg, setCfg] = useState<any>(null);
  const [dark, setDark] = useState(isDark);
  // last page and zoom are remembered per paper (falling back to the last zoom used anywhere)
  const posKey = `snowlit.pos.${id}`;
  const saved = (() => { try { return JSON.parse(localStorage.getItem(posKey) || "null"); } catch { return null; } })();
  const [zoom, setZoom] = useState(() => +(saved?.zoom || localStorage.getItem("snowlit.zoom") || 1));
  const [showOutline, setShowOutline] = useState(false);
  const restored = useRef(false);
  const [page, setPage] = useState(1);
  const [numPages, setNumPages] = useState(0);
  const [panelW, setPanelW] = useState(() => +(localStorage.getItem("snowlit.panelW") || 420));
  const [sel, setSel] = useState<Selection | null>(null);
  const [cap, setCap] = useState<Capture | null>(null);
  const [eqCap, setEqCap] = useState<Capture | null>(null);
  const [eqs, setEqs] = useState<Record<string, EqRegion[]>>({});
  const [cite, setCite] = useState<{ entry: RefEntry; x: number; y: number } | null>(null);
  const refs = useRef<Promise<RefEntry[]> | null>(null);
  const references = () => (refs.current ??= api.references(id).then((r) => r.entries).catch(() => { refs.current = null; return []; }));
  const onLink = async (l: LinkTarget) => {
    const e = entryAt(await references(), l.page, l.x, l.y, l.name);
    if (!e) return false;
    setCite({ entry: e, x: l.clientX, y: l.clientY });
    return true;
  };
  useEffect(() => { refs.current = null; setCite(null); restored.current = false; }, [id]);
  const onCite = async (c: CiteClick) => {
    const e = (await references()).find((x) => x.number === c.number);
    if (e) setCite({ entry: e, x: c.clientX, y: c.clientY });
  };
  const [captureMode, setCaptureMode] = useState(false);
  const [card, setCard] = useState<{ title: string; feature: string; by?: Answered; text: string; loading: boolean; status?: string; x: number; y: number;
    noteId?: string; expl?: Explanation; keptAt?: number; run?: number } | null>(null);
  const cardRun = useRef(0);
  const [notes, setNotes] = useState<TranslationNote[]>([]);
  const [expls, setExpls] = useState<Explanation[]>([]);
  const [openEx, setOpenEx] = useState<Set<string>>(new Set());  // panel items shown in full
  const [showEx, setShowEx] = useState(() => localStorage.getItem("snowlit.exmarks") !== "off");
  type TransMode = "off" | "overlay" | "hover";
  const [transMode, setTransMode] = useState<TransMode>(() => {
    const v = localStorage.getItem("snowlit.trmode");
    return v === "overlay" || v === "hover" ? v : localStorage.getItem("snowlit.para") === "on" ? "hover" : "off";
  });
  const [trMenu, setTrMenu] = useState(false);
  // The translated PDF is rebuilt by the server from the cached paragraph translations; reload it (batched) when
  // pages have just been translated.
  const [trVersion, setTrVersion] = useState(() => Date.now());
  const bumpTimer = useRef<number>();
  // The new file is fetched in the background and swapped in when it is ready, so the page never goes blank.
  const [trFile, setTrFile] = useState<string | null>(null);
  useEffect(() => {
    if (transMode !== "overlay") return;
    let alive = true;
    fetch(api.translatedPdfUrl(id, trVersion)).then(async (r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const u = URL.createObjectURL(await r.blob());
      if (!alive) { URL.revokeObjectURL(u); return; }
      setTrFile((old) => { if (old) setTimeout(() => URL.revokeObjectURL(old), 10000); return u; });
    }).catch((e) => alive && setErr(e.message || String(e)));
    return () => { alive = false; };
  }, [transMode, trVersion, id]);
  useEffect(() => () => { setTrFile((old) => { if (old) URL.revokeObjectURL(old); return null; }); }, [id]);
  useEffect(() => { if (!fullRun.current) api.translationStatus(id).then(setFull).catch(() => {}); }, [trVersion, id]);
  const pageTranslated = useMemo(() => () => {
    window.clearTimeout(bumpTimer.current);
    bumpTimer.current = window.setTimeout(() => setTrVersion(Date.now()), 1200);
  }, []);
  const [full, setFull] = useState<TranslationStatus | null>(null);
  const [fullBusy, setFullBusy] = useState(false);
  const fullRun = useRef(false);
  const fullAbort = useRef<AbortController | null>(null);  // Stop cancels the pages being translated
  const [s3, setS3] = useState<AIText | null>(null);
  const [sum, setSum] = useState<AIText | null>(null);
  const [aiHl, setAiHl] = useState<Highlight[]>([]);
  const [hlBy, setHlBy] = useState<Answered | undefined>();
  const [myHl, setMyHl] = useState<Highlight[]>([]);
  const [showAiHl, setShowAiHl] = useState(true);
  const [chats, setChats] = useState<Chat[]>([]);
  const [chatId, setChatId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  // The chat's connection and model for this paper only, if the reader picked one (kept in this browser, not in the
  // library: connection names belong to this machine's settings).
  const chatUseKey = "snowlit.chatModel." + id;
  const [chatUse, setChatUse] = useState<Use | null>(() => { try { return JSON.parse(localStorage.getItem(chatUseKey) || "null"); } catch { return null; } });
  useEffect(() => { try { setChatUse(JSON.parse(localStorage.getItem(chatUseKey) || "null")); } catch { setChatUse(null); } }, [chatUseKey]);
  // a pick whose connection was since removed or renamed in settings is not sent (the chat answers as set)
  const chatPick = chatUse && cfg?.providers?.[chatUse.connection] ? chatUse : null;
  const pickChatUse = (u: Use | null) => {
    setChatUse(u);
    try { if (u) localStorage.setItem(chatUseKey, JSON.stringify(u)); else localStorage.removeItem(chatUseKey); } catch { /* ignore */ }
  };
  // When the chat answers on the ChatGPT plan, the chat box says so and links to the plan's usage page.
  const chatConn = chatPick?.connection || cfg?.features?.chat;
  const onPlan = cfg?.providers?.[chatConn]?.type === "chatgpt";
  const [usageUrl, setUsageUrl] = useState("");
  useEffect(() => {
    if (onPlan && !usageUrl) api.chatgpt().then((a) => { if (a.logged_in) setUsageUrl(a.usage_url); }).catch(() => {});
  }, [onPlan, usageUrl]);
  const [quote, setQuote] = useState<{ text: string; page: number } | null>(null);
  const [attach, setAttach] = useState<{ image: string; page: number } | null>(null);
  const [live, setLive] = useState<Record<string, Live>>({});
  const pdf = useRef<PdfHandle>(null);
  const chatEnd = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement | null>(null);
  // the box grows with what is typed (and with a placeholder that wraps in a narrow panel), up to its max-height
  const fitComposer = (el: HTMLTextAreaElement | null) => {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = el.scrollHeight + "px";
  };
  const composerRef = useCallback((el: HTMLTextAreaElement | null) => { composer.current = el; fitComposer(el); }, []);
  useLayoutEffect(() => fitComposer(composer.current), [draft, panelW]);
  const { busy, err, setErr, run } = useAsync();

  useEffect(() => {
    api.paper(id).then(setPaper).catch((e) => setErr(e.message));
    api.folders().then(setFolders);
    api.aiCached(id).then((c) => { setS3(c.summary3); setSum(c.summary); setAiHl(c.highlights?.items || []); setHlBy(c.highlights || undefined); setNotes(c.translation_notes?.items || []); setExpls(c.explanations?.items || []); });
    blocksCache.current.clear(); fullRun.current = false; fullAbort.current?.abort(); setFull(null);
    api.translationStatus(id).then(setFull).catch(() => {});
    api.annotations(id).then((a) => setMyHl(a.items || []));
    setEqs({});
    let alive = true;
    api.equations(id).then((r) => alive && setEqs(r.pages || {})).catch(() => {});
    api.chats(id).then((cs) => { setChats(cs); setChatId(cs[0]?.id || null); });
    return () => { alive = false; };
  }, [id]);
  useEffect(() => { localStorage.setItem("snowlit.tab", tab); }, [tab]);
  useEffect(() => { localStorage.setItem("snowlit.panel", panelOpen ? "open" : "closed"); }, [panelOpen]);
  useEffect(() => { api.settings().then(setCfg).catch(() => {}); }, []);
  const whoRef = useRef<(f: string, s?: Answered) => string>(() => "");
  // Before a run: the connection, model and effort the feature is set to. After: what actually answered, as stored
  // with the answer (an answer from before 0.3.0 kept only the connection: its model is not guessed from today's settings).
  const who = (feature: string, stored?: Answered) => {
    if (stored?.provider) {
      const sp = cfg?.providers?.[stored.provider];
      const m = stored.model === "@light" ? t("ai.lightModel") : stored.model;
      return [stored.provider, sp ? typeLabel(sp) : "", m, stored.effort].filter(Boolean).join(" · ");
    }
    const name = cfg?.features?.[feature];
    const p = name && cfg?.providers?.[name];
    if (!p) return "";
    // the feature's own model and effort, when it runs on its own connection (AI settings, per feature)
    const own = name === cfg?.features?.[feature] ? cfg?.feature_models?.[feature] || {} : {};
    const m = own.model || p.model;
    const model = m === "@light" ? t("ai.lightModel") : m;
    return [name, typeLabel(p), model, own.effort].filter(Boolean).join(" · ");
  };
  // a connection and model the reader picked for this paper (shown like `who`, before the answer comes)
  const whoUse = (u: Use) => {
    const p = cfg?.providers?.[u.connection];
    const m = u.model || p?.model;
    return [u.connection, p ? typeLabel(p) : "", m === "@light" ? t("ai.lightModel") : m].filter(Boolean).join(" · ");
  };
  whoRef.current = who;
  useEffect(() => { try { localStorage.setItem("snowlit.zoom", String(zoom)); } catch { /* ignore */ } }, [zoom]);
  useEffect(() => {
    if (!numPages || !restored.current) return;
    try { localStorage.setItem(posKey, JSON.stringify({ page, zoom })); } catch { /* ignore */ }
  }, [page, zoom, numPages]);
  useEffect(() => { if (numPages && !restored.current) setTimeout(() => { restored.current = true; }, 800); }, [numPages]);
  // Follow the conversation only while a message is being sent or answered, so the panel opens at the top.
  const followChat = useRef(false);
  useEffect(() => { if (followChat.current) chatEnd.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [chats, busy.chat, live.chat?.text]);
  // Shortcut keys while text is selected in the PDF (shown in the selection menu).
  const selKeys = useRef<(e: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setCaptureMode(false); setSel(null); setCap(null); setCard(null); setCite(null); return; }
      selKeys.current(e);
    };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, []);

  const toPage = (n: number, text?: string) => pdf.current?.scrollToPage(n, text);
  const setLiveKey = (key: string, patch: Partial<Live>) => setLive((l) => ({ ...l, [key]: { ...{ text: "", status: "" }, ...l[key], ...patch } }));
  const runStream = <T = AIText,>(key: string, kind: string, body: unknown, force = false) =>
    run(key, async () => {
      setLiveKey(key, { text: "", status: "" });
      try {
        return await api.stream<T>(id, kind, body, {
          onDelta: (_, full) => setLiveKey(key, { text: full }),
          onStatus: (s) => setLiveKey(key, { status: s }),
        }, force);
      } finally { setLive((l) => { const n = { ...l }; delete n[key]; return n; }); }
    });
  const saveMine = (items: Highlight[]) => { setMyHl(items); api.saveAnnotations(id, items); };

  // The explain/translate card is a small window: it opens under the selection, or where the reader last put
  // it (dragged by its title bar), kept inside the PDF area.
  const rpdfRef = useRef<HTMLDivElement>(null);
  const cardPos = useRef<{ x: number; y: number } | null>(null);
  const clampCard = (x: number, y: number, w = 430) => {
    const b = rpdfRef.current?.getBoundingClientRect() ?? new DOMRect(0, 0, innerWidth, innerHeight);
    return { x: Math.min(b.right - Math.min(w, b.width) - 8, Math.max(b.left + 8, x)), y: Math.min(b.bottom - 80, Math.max(b.top + 8, y)) };
  };
  const popAt = (r: DOMRect) => cardPos.current ? clampCard(cardPos.current.x, cardPos.current.y) : clampCard(r.left, r.bottom + 8);
  const dragCard = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest("button") || !card) return;
    const el = e.currentTarget.parentElement!, w = el.offsetWidth;
    const dx = e.clientX - card.x, dy = e.clientY - card.y;
    e.currentTarget.setPointerCapture(e.pointerId);
    const move = (ev: PointerEvent) => { const p = clampCard(ev.clientX - dx, ev.clientY - dy, w); cardPos.current = p; setCard((c) => c && { ...c, ...p }); };
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); };
    addEventListener("pointermove", move); addEventListener("pointerup", up);
  };

  // An explanation is kept with the paper. Explaining a passage that already has one shows the kept answer
  // (no AI call); "explain again" in the card asks anew and replaces it.
  const explainSel = (s: { text: string; page: number; rect: DOMRect }, image?: string, rect?: number[]) => {
    setSel(null); setCap(null);
    const kept = image ? undefined : expls.find((e) => e.kind === "text" && e.page === s.page && sameText(e.source, s.text));
    if (kept) { openExpl(kept, s.rect); window.getSelection()?.removeAllRanges(); return; }
    runExplain({ text: s.text, page: s.page, image, rect }, s.rect);
  };
  const runExplain = async (body: { text: string; page: number | null; image?: string; rect?: number[]; replace?: string; use?: Use }, r: DOMRect) => {
    const run = ++cardRun.current;
    const upd = (f: (c: NonNullable<typeof card>) => NonNullable<typeof card>) => setCard((c) => (c && c.run === run ? f(c) : c));
    setCard({ title: t("reader.card.explain"), feature: "explain", text: "", loading: true, run, ...popAt(r) });
    try {
      const e = await api.stream<Explanation>(id, "explain", body, {
        onDelta: (_, full) => upd((c) => ({ ...c, text: full })),
        onStatus: (st) => upd((c) => ({ ...c, status: st })),
      });
      setExpls((xs) => (body.replace ? xs.map((x) => (x.id === body.replace ? e : x)) : [...xs, e]));
      upd((c) => ({ ...c, text: e.text, by: e, loading: false, expl: e }));
      if (!body.image) window.getSelection()?.removeAllRanges();
    } catch (e: any) { upd((c) => ({ ...c, text: (c.text ? c.text + "\n\n" : "") + "⚠ " + e.message, loading: false })); }
  };
  const openExpl = (e: Explanation, r: DOMRect) => setCard({ title: t("reader.card.explain"), feature: "explain", text: e.text, by: e,
    loading: false, expl: e, keptAt: e.at, run: ++cardRun.current, ...popAt(r) });
  const explainAgain = (e: Explanation, use?: Use) => {
    if (!card) return;
    runExplain({ text: e.source, page: e.page, replace: e.id, use }, new DOMRect(card.x, card.y - 8, 0, 0));
  };
  const deleteExpl = async (eid: string) => {
    await api.deleteExplanation(id, eid);
    setExpls((xs) => xs.filter((x) => x.id !== eid));
    setCard((c) => (c?.expl?.id === eid ? null : c));
  };
  const jumpExpl = (e: Explanation) => {
    if (!e.page) return;
    if (e.kind === "region") pdf.current?.scrollToPage(e.page, undefined, e.rect?.[1]);
    else toPage(e.page, e.source);
  };
  // A selection translation is kept as a note: its source gets an underline, the card can be reopened from it.
  const translateSel = async (s: Selection) => {
    setSel(null);
    const run = ++cardRun.current;
    const upd = (f: (c: NonNullable<typeof card>) => NonNullable<typeof card>) => setCard((c) => (c && c.run === run ? f(c) : c));
    setCard({ title: t("reader.card.translate"), feature: "translate", text: "", loading: true, run, ...popAt(s.rect) });
    try {
      const note = await api.stream<TranslationNote>(id, "translate-note", { text: s.text, page: s.page }, {
        onDelta: (_, full) => upd((c) => ({ ...c, text: full })),
        onStatus: (st) => upd((c) => ({ ...c, status: st })),
      });
      setNotes((ns) => [...ns, note]);
      upd((c) => ({ ...c, text: note.text, by: note, loading: false, noteId: note.id }));
      window.getSelection()?.removeAllRanges();
    } catch (e: any) { upd((c) => ({ ...c, text: (c.text ? c.text + "\n\n" : "") + "⚠ " + e.message, loading: false })); }
  };
  // a click on marked text in the PDF: a translated selection or an explained passage
  const openNote = (nid: string, r: DOMRect) => {
    const ex = expls.find((x) => x.id === nid);
    if (ex) return openExpl(ex, r);
    const n = notes.find((x) => x.id === nid);
    if (n) setCard({ title: t("reader.card.translate"), feature: "translate", text: n.text, by: n, loading: false, noteId: n.id, run: ++cardRun.current, ...popAt(r) });
  };
  const deleteNote = async (nid: string) => {
    await api.deleteTranslationNote(id, nid);
    setNotes((ns) => ns.filter((x) => x.id !== nid));
    setCard((c) => (c?.noteId === nid ? null : c));
  };

  // Paragraph translations, one page at a time and at most two requests at once (light on the machine
  // and on the AI). Shared by the hover view and the full translation.
  const blocksCache = useRef(new Map<number, Promise<PageBlocks>>());
  const slots = useRef({ n: 0, q: [] as (() => void)[] });
  const withSlot = async <T,>(fn: () => Promise<T>): Promise<T> => {
    const s = slots.current;
    if (s.n >= 2) await new Promise<void>((r) => s.q.push(r));
    s.n++;
    try { return await fn(); } finally { s.n--; s.q.shift()?.(); }
  };
  const loadBlocks = (n: number, force = false, signal?: AbortSignal): Promise<PageBlocks> => {
    if (force) blocksCache.current.delete(n);
    let p = blocksCache.current.get(n);
    if (!p) {
      p = (async () => {
        const b = force ? null : await api.blocks(id, n);
        if (b?.items) return b;
        return withSlot(() => api.stream<PageBlocks>(id, "translate-blocks", { page: n }, { signal }, force));
      })();
      p.catch(() => blocksCache.current.delete(n));
      blocksCache.current.set(n, p);
    }
    return p;
  };
  const loadBlocksRef = useRef(loadBlocks);
  loadBlocksRef.current = loadBlocks;
  const getBlocks = useMemo(() => (n: number) => api.blocks(id, n), [id]);
  // A page translated after a failure takes down the failure's notice (not any other notice shown meanwhile).
  const trErr = useRef("");
  const translateBlocks = useMemo(() => (n: number, force?: boolean) =>
    loadBlocksRef.current(n, force).then((d) => { setErr((e) => (e && e === trErr.current ? "" : e)); return d; },
      (e: any) => { if (e?.name !== "AbortError") { trErr.current = e.message || String(e); setErr(trErr.current); } throw e; }), []);
  const stopFull = () => { fullRun.current = false; fullAbort.current?.abort(); };
  useEffect(() => stopFull, []);  // leaving the paper stops a running full translation
  /** Translate the pages not done yet, two at a time. A page that fails is skipped (and tried again on the next
   *  run); three failures in a row stop the run, as the AI itself is then most likely unreachable. */
  const runFull = async () => {
    if (fullRun.current) return;  // a double click: one run at a time
    const ctl = new AbortController();  // before the first await, so leaving the paper meanwhile cancels it
    fullAbort.current = ctl;
    fullRun.current = true; setFullBusy(true); setErr("");
    let st: TranslationStatus;
    try { st = await api.translationStatus(id); } catch (e: any) { fullRun.current = false; setFullBusy(false); setErr(e.message || String(e)); return; }
    if (ctl.signal.aborted) { setFullBusy(false); return; }
    const done = new Set(st.done);
    const todo = Array.from({ length: st.total }, (_, i) => i + 1).filter((n) => !done.has(n));
    setFull(st);
    // A page the hover or translated-PDF view already asked for is shared, without this run's signal: Stop then
    // stops waiting for it (the view still gets its answer).
    const stopped = new Promise<never>((_, no) => ctl.signal.addEventListener("abort", () => no(new DOMException("", "AbortError"))));
    stopped.catch(() => {});
    const failed: number[] = [];
    let streak = 0, why = "";
    const worker = async () => {
      while (fullRun.current && todo.length) {
        const n = todo.shift()!;
        try {
          await Promise.race([loadBlocks(n, false, ctl.signal), stopped]); done.add(n); streak = 0;
          setFull((f) => f && { ...f, done: [...done].sort((a, b) => a - b) });
        } catch (e: any) {
          if (ctl.signal.aborted) return;
          failed.push(n); why = e.message || String(e);
          if (++streak >= 3) fullRun.current = false;
        }
      }
    };
    await Promise.all([worker(), worker()]);
    fullRun.current = false; setFullBusy(false);
    if (failed.length) setErr(t("reader.fullFailedPages", { pages: failed.sort((a, b) => a - b).join(", "), message: why }));
    try { setFull(await api.exportTranslation(id)); } catch (e: any) { setErr(e.message || String(e)); }
    setTrVersion(Date.now());
  };
  const askSel = (s: Selection) => { setQuote({ text: s.text, page: s.page }); setTab("ai"); setPanelOpen(true); setSel(null); setTimeout(() => composer.current?.focus(), 0); };
  const highlightSel = (s: Selection, color: string) => {
    saveMine([...myHl, { id: "m_" + Math.random().toString(36).slice(2, 10), text: s.text, page: s.page, category: "mine", color, mine: true }]);
    window.getSelection()?.removeAllRanges(); setSel(null);
  };

  const sendChat = async () => {
    const msg = draft.trim();
    if (!msg && !attach) return;
    let cid = chatId;
    if (!cid) { const c = await api.newChat(id); setChats((cs) => [c, ...cs]); cid = c.id; setChatId(c.id); }
    const q = quote, a = attach;
    followChat.current = true;
    const text = msg || t("reader.explainRegionPrompt");
    setDraft(""); setQuote(null); setAttach(null);
    // optimistic user bubble
    setChats((cs) => cs.map((c) => c.id === cid ? { ...c, messages: [...c.messages, { role: "user", content: (q ? `> ${q.text}\n\n` : "") + text, has_image: !!a }] } : c));
    const res = await run("chat", async () => {
      setLiveKey("chat", { text: "", status: "" });
      try {
        return await api.streamChat(id, cid!, text, {
          quote: q?.text, page: q?.page ?? a?.page, images: a ? [a.image] : undefined, use: chatPick ?? undefined }, {
          onDelta: (_, full) => setLiveKey("chat", { text: full }),
          onStatus: (s) => setLiveKey("chat", { status: s }),
        });
      } finally { setLive((l) => { const n = { ...l }; delete n.chat; return n; }); }
    });
    if (res) setChats((cs) => cs.map((c) => (c.id === res.id ? res : c)));
    else setChats((cs) => cs.map((c) => c.id === cid ? { ...c, messages: c.messages.slice(0, -1) } : c));
    setTimeout(() => { followChat.current = false; }, 300);
  };

  const curChat = chats.find((c) => c.id === chatId);
  useEffect(() => { localStorage.setItem("snowlit.trmode", transMode); localStorage.removeItem("snowlit.para"); }, [transMode]);
  useEffect(() => {
    if (!trMenu) return;
    const close = (e: MouseEvent) => { if (!(e.target as HTMLElement).closest(".trmenu-wrap")) setTrMenu(false); };
    addEventListener("mousedown", close);
    return () => removeEventListener("mousedown", close);
  }, [trMenu]);
  // explained passages come last, so a highlight or a translated selection on the same words wins
  const shownHl = useMemo(() => [...(showAiHl ? aiHl : []), ...myHl,
    ...notes.filter((n) => n.page).map((n) => ({ id: n.id, text: n.source, page: n.page!, category: "tr" }) as Highlight),
    ...(showEx ? expls.filter((e) => e.page && e.kind === "text").map((e) => ({ id: e.id, text: e.source, page: e.page!, category: "ex" }) as Highlight) : [])],
  [showAiHl, aiHl, myHl, notes, showEx, expls]);
  useEffect(() => { try { localStorage.setItem("snowlit.exmarks", showEx ? "on" : "off"); } catch { /* ignore */ } }, [showEx]);
  const paraWho = useMemo(() => (p?: Answered) => whoRef.current("translate", p), []);
  selKeys.current = (e) => {
    if (!sel || e.metaKey || e.ctrlKey || e.altKey) return;
    const el = e.target as HTMLElement;
    if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
    // e.code is the physical key, so E/T/H also work with a Korean (or any non-Latin) input source.
    if (e.code === "KeyE") { e.preventDefault(); explainSel(sel); }
    else if (e.code === "KeyT") { e.preventDefault(); translateSel(sel); }
    else if (e.code === "KeyH") { e.preventDefault(); highlightSel(sel, "yellow"); }
    else if (e.key === "Enter") { e.preventDefault(); askSel(sel); }
  };
  if (!paper) return <div className="center-msg">{err ? <p className="err">{err}</p> : <span className="spin" />}</div>;
  const runHighlights = (use?: Use) => run("hl", () => api.ai<Answered & { items: Highlight[] }>(id, "highlights", use ? { use } : {}, aiHl.length > 0 || !!use)).then((r) => { if (r) { setAiHl(r.items); setHlBy(r); setShowAiHl(true); } });
  const b = paper.bib;

  return (
    <div className="reader">
      <nav className="rail left">
        <button className="logo" title={t("reader.back")} aria-label={t("reader.back")} onClick={() => go("/")}>S</button>
        <button className="icon" title={t("reader.back")} aria-label={t("reader.back")} onClick={() => go("/")}><LibraryIcon size={19} /></button>
        <button className={"icon" + (showOutline ? " on" : "")} title={t("reader.outlineTitle")} aria-label={t("reader.outlineTitle")} onClick={() => setShowOutline(!showOutline)}><ListTree size={19} /></button>
        <span className="spacer" />
        <button className="icon" title={t("reader.theme")} aria-label={t("reader.theme")} onClick={() => { setTheme(dark ? "light" : "dark"); setDark(!dark); }}>{dark ? <Sun size={18} /> : <Moon size={18} />}</button>
        <button className="icon" title={t("common.settings")} aria-label={t("common.settings")} onClick={() => onSettings()}><SettingsIcon size={18} /></button>
      </nav>

      <div className="rcenter">
        <header className="rbar">
          <div className="rtitle" title={paper.title}>{paper.title || t("common.untitled")}
            <small>{[paper.authors.length > 3 ? t("common.etAl", { authors: paper.authors.slice(0, 3).join(", ") }) : paper.authors.join(", "),
              [paper.venue, paper.venue?.includes(paper.year) ? "" : paper.year].filter(Boolean).join(" ")].filter(Boolean).join(" · ")}</small></div>
          <div className="rtools">
            {numPages > 0 && <>
              <span className="pager"><input aria-label={t("reader.pageInput")} value={page} onChange={(e) => { const n = +e.target.value; if (n >= 1 && n <= numPages) toPage(n); }} /> / {numPages}</span>
              <span className="vsep" />
            </>}
            <button className="icon" aria-label={t("reader.zoomOut")} title={t("reader.zoomOut")} onClick={() => setZoom((z) => Math.max(ZOOM_MIN, +(z - 0.1).toFixed(2)))}><Minus size={16} /></button>
            <span className="zoom">{Math.round(zoom * 100)}%</span>
            <button className="icon" aria-label={t("reader.zoomIn")} title={t("reader.zoomIn")} onClick={() => setZoom((z) => Math.min(ZOOM_MAX, +(z + 0.1).toFixed(2)))}><Plus size={16} /></button>
            <span className="vsep" />
            <button className={aiHl.length && showAiHl ? "ghost" : "ai"} disabled={!!busy.hl} title={t("reader.aiHighlights") + " · " + who("highlights")}
              onClick={() => aiHl.length ? setShowAiHl(!showAiHl) : runHighlights()}>
              {busy.hl ? <span className="spin" /> : <Sparkles size={15} aria-hidden />}<span className="lbl">{t("reader.aiHighlights")}</span></button>
            <button className={captureMode ? "" : "ghost"} title={t("reader.captureTitle")} onClick={() => setCaptureMode(!captureMode)}><Crop size={15} aria-hidden /><span className="lbl">{t("reader.capture")}</span></button>
            <span className="trmenu-wrap">
              <button className={transMode !== "off" ? "ai" : "ghost"} aria-haspopup="menu" aria-expanded={trMenu} title={who("translate")}
                onClick={() => setTrMenu(!trMenu)}><Languages size={15} aria-hidden /><span className="lbl">{t("reader.trTool")}</span><ChevronDown size={13} aria-hidden /></button>
              {trMenu && <div className="trmenu" role="menu">
                {TR_MODES.map(([m, l, h]) => <button key={m} role="menuitemradio" aria-checked={transMode === m} className={transMode === m ? "on" : ""}
                  onClick={() => { setTransMode(m); setTrMenu(false); }}><span className="l">{t(l)}</span><small>{t(h)}</small></button>)}
              </div>}
            </span>
          </div>
          <div className="rend"><CopyBibButton paper={paper} /></div>
        </header>
        <div className="rbody">
          <div className="rpdf" ref={rpdfRef}>
            {paper.has_pdf ? (
              <PdfView ref={pdf} url={transMode === "overlay" && trFile ? trFile : api.pdfUrl(id)} zoom={zoom} onZoom={setZoom} highlights={shownHl} captureMode={captureMode}
                onPage={setPage} onNumPages={setNumPages} onSelect={setSel}
                onCapture={(c) => setCap(c)} onCaptureEnd={() => setCaptureMode(false)} onLink={onLink} onCite={onCite}
                previewText={async (l) => entryAt(await references(), l.page, l.x, l.y, l.name)?.text ?? null}
                showOutline={showOutline} onCloseOutline={() => setShowOutline(false)} initialPage={saved?.page}
                equations={eqs} onEquation={(c) => { setSel(null); setCap(null); setEqCap(c); }}
              onPageTranslated={pageTranslated}
              transMode={transMode} getBlocks={getBlocks} translateBlocks={translateBlocks} paraWho={paraWho} onNote={openNote} />
            ) : (
              <div className="center-msg">
                <p>{t("reader.noPdf")}</p>
                {paper.url && <p><a href={paper.url} target="_blank" rel="noreferrer">{t("reader.openSource")}</a></p>}
                <label className="btn">{t("reader.attachPdf")}<input type="file" accept="application/pdf" hidden
                  onChange={async (e) => { const f = e.target.files?.[0]; if (f) setPaper(await api.attachPdf(id, f)); }} /></label>
              </div>
            )}
            {sel && (
              <div className="selmenu" role="menu" style={{ left: Math.min(innerWidth - 220, Math.max(8, sel.rect.left)), top: Math.min(innerHeight - 200, sel.rect.bottom + 8) }}
                onMouseDown={(e) => e.preventDefault()}>
                <button role="menuitem" onClick={() => explainSel(sel)}><Lightbulb size={15} aria-hidden /><span className="l">{t("reader.sel.explain")}</span><kbd>E</kbd></button>
                <button role="menuitem" onClick={() => translateSel(sel)}><Languages size={15} aria-hidden /><span className="l">{t("reader.sel.translate")}</span><kbd>T</kbd></button>
                <button role="menuitem" onClick={() => highlightSel(sel, "yellow")}><Highlighter size={15} aria-hidden /><span className="l">{t("reader.highlight")}</span>
                  <span className="swatches">{COLORS.map((c) => <span key={c} className="swatch" role="button" aria-label={t("reader.highlight")} style={{ background: SWATCH[c] }}
                    onClick={(e) => { e.stopPropagation(); highlightSel(sel, c); }} />)}</span><kbd>H</kbd></button>
                <button role="menuitem" onClick={() => askSel(sel)}><MessageSquare size={15} aria-hidden /><span className="l">{t("reader.sel.ask")}</span><kbd>Enter</kbd></button>
                <button role="menuitem" onClick={() => { copyText(sel.text); setSel(null); }}><Copy size={15} aria-hidden /><span className="l">{t("common.copy")}</span><kbd>{MAC ? "⌘C" : "Ctrl+C"}</kbd></button>
              </div>
            )}
            {cap && (
              <div className="popover" style={{ left: Math.min(innerWidth - 300, cap.rect.left), top: Math.min(innerHeight - 60, cap.rect.bottom + 8) }}>
                <img className="cap-thumb" src={"data:image/png;base64," + cap.image} />
                <button onClick={() => explainSel({ text: t("reader.regionImageText"), page: cap.page, rect: cap.rect }, cap.image, cap.frac)}>{t("reader.sel.explain")}</button>
                <button onClick={() => { setEqCap(cap); setCap(null); }} title={t("reader.latexTitle")}>LaTeX</button>
                <button onClick={() => { setAttach({ image: cap.image, page: cap.page }); setTab("ai"); setPanelOpen(true); setCap(null); }}>{t("reader.attachToChat")}</button>
                <button className="icon" aria-label={t("common.close")} onClick={() => setCap(null)}><X size={15} /></button>
              </div>
            )}
            {eqCap && <EquationDialog paperId={id} cap={eqCap} onClose={() => setEqCap(null)} />}
            {cite && <CitationCard paperId={id} entry={cite.entry} at={{ x: cite.x, y: cite.y }} onClose={() => setCite(null)}
              onJump={(e) => { setCite(null); pdf.current?.scrollToPage(e.page, undefined, e.rect[1]); }}
              onOpen={(pid) => { setCite(null); go(`/paper/${pid}`); }} />}
            {card && (
              <div className="card-float" style={{ left: card.x, top: card.y }}>
                <div className="sec-h drag" title={t("reader.cardDrag")} onPointerDown={dragCard}
                  onDoubleClick={(e) => { if (!(e.target as HTMLElement).closest("button")) cardPos.current = null; }}><GripVertical size={14} aria-hidden className="grip" /><h3>{card.title}</h3>
                  {!card.loading && card.text && <button className="icon" aria-label={t("common.copy")} title={t("common.copy")} onClick={() => copyText(card.text)}><Copy size={15} /></button>}
                  {!card.loading && card.expl?.kind === "text" && <button className="icon" aria-label={t("reader.explAgain")} title={t("reader.explAgain")} onClick={() => explainAgain(card.expl!)}><RotateCw size={15} /></button>}
                  {card.noteId && <button className="icon" aria-label={t("reader.noteDelete")} title={t("reader.noteDelete")} onClick={() => deleteNote(card.noteId!)}><Trash2 size={15} /></button>}
                  {!card.loading && card.expl && <button className="icon" aria-label={t("reader.explDelete")} title={t("reader.explDelete")} onClick={() => deleteExpl(card.expl!.id)}><Trash2 size={15} /></button>}
                  <button className="icon" aria-label={t("common.close")} title={t("common.close")} onClick={() => setCard(null)}><X size={15} /></button></div>
                {card.loading ? <LiveText live={{ text: card.text, status: card.status || "" }} onPage={(n) => toPage(n)} /> : <Markdown text={card.text} onPage={(n) => toPage(n)} />}
                <Who text={who(card.feature, card.by) + (card.keptAt ? " · " + t("reader.explKept", { date: new Date(card.keptAt * 1000).toLocaleDateString() }) : "")}
                  cfg={cfg} feature="explain" onPick={!card.loading && card.expl?.kind === "text" ? (u) => explainAgain(card.expl!, u) : undefined} />
              </div>
            )}
          </div>

          {panelOpen && <div className="resizer" onMouseDown={(e) => {
            const x0 = e.clientX, w0 = panelW;
            const mv = (ev: MouseEvent) => setPanelW(Math.min(800, Math.max(300, w0 - (ev.clientX - x0))));
            const up = () => { removeEventListener("mousemove", mv); removeEventListener("mouseup", up); localStorage.setItem("snowlit.panelW", String(panelW)); };
            addEventListener("mousemove", mv); addEventListener("mouseup", up);
          }} />}

          {panelOpen && <aside className="rpanel" style={{ width: panelW }}>
            <div className="panel-h">{t(TABS.find((x) => x[0] === tab)![1])}</div>
            <div className="tabbody">
              {err && <div className="notice warn">{err} <button className="link" onClick={() => onSettings("ai")}>{t("reader.openAISettings")}</button>
                <button className="link" onClick={() => setErr("")}>{t("common.close")}</button></div>}

              {tab === "ai" && <>
                <section className="bibcard">
                  <div className="sec-h"><h3>{t("reader.bibCard")}</h3>
                    <button className="link" onClick={() => setTab("bib")}>{t("reader.bibMore")}</button></div>
                  <div className="row wrap"><BibBadge status={b.status} preprint={b.is_preprint} />{b.key && <code className="key">{b.key}</code>}</div>
                </section>
                <AIBlock title={t("reader.summary3")} data={s3} loading={!!busy.s3} live={live.s3} cta={t("reader.summary3Cta")} onPage={toPage} who={(s) => who("summary", s)}
                  cfg={cfg} feature="summary" onRun={(f, u) => runStream("s3", "summary3", u ? { use: u } : {}, f).then((r) => r && setS3(r))} />
                <AIBlock title={t("reader.summary")} data={sum} loading={!!busy.sum} live={live.sum} cta={t("reader.summaryCta")} onPage={toPage} who={(s) => who("summary", s)}
                  cfg={cfg} feature="summary" onRun={(f, u) => runStream("sum", "summary", u ? { use: u } : {}, f).then((r) => r && setSum(r))} />
                {paper.abstract && <section className="aiblock"><details><summary className="muted">{t("reader.abstract")}</summary><p className="abstract">{paper.abstract}</p></details></section>}
                <section className="chat">
                  <div className="sec-h chat-head"><h3>{t("reader.tab.chat")}</h3>
                    <select value={chatId || ""} onChange={(e) => setChatId(e.target.value || null)}>
                      {!chats.length && <option value="">{t("reader.newChat")}</option>}
                      {chats.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}
                    </select>
                    <button className="icon" title={t("reader.newChat")} aria-label={t("reader.newChat")} onClick={async () => { const c = await api.newChat(id); setChats([c, ...chats]); setChatId(c.id); }}><Plus size={15} /></button>
                    {chatId && <button className="icon" title={t("common.delete")} aria-label={t("common.delete")} onClick={async () => { if (!(await confirmBox(t("reader.deleteChatConfirm"), { ok: t("common.delete"), danger: true }))) return; await api.deleteChat(id, chatId); const rest = chats.filter((c) => c.id !== chatId); setChats(rest); setChatId(rest[0]?.id || null); }}><X size={15} /></button>}
                  </div>
                  <div className="msgs">
                    {!curChat?.messages.length && <p className="hint">{t("reader.chatHint")}</p>}
                    {curChat?.messages.map((m, i) => (
                      <div key={i} className={"msg " + m.role}>
                        {m.role === "assistant" ? <Markdown text={m.content} onPage={toPage} /> : <div className="utext">{m.has_image && <span className="badge muted">{t("reader.image")}</span>} {m.content}</div>}
                        {m.role === "assistant" && <Who text={who("chat", m) + (m.routed ? " · " + t("reader.routed", { weight: t(m.routed === "light" ? "reader.routedLight" : "reader.routedStrong") }) : "")} />}
                      </div>
                    ))}
                    {busy.chat && <div className="msg assistant"><LiveText live={live.chat} onPage={toPage} hint={t("reader.answering")} /></div>}
                    <div ref={chatEnd} />
                  </div>
                </section>
              </>}

              {tab === "highlights" && <>
                <section className="aiblock">
                  <div className="sec-h"><h3>{t("reader.aiHighlights")}</h3>
                    <label className="check"><input type="checkbox" checked={showAiHl} onChange={(e) => setShowAiHl(e.target.checked)} /> {t("reader.showInText")}</label></div>
                  <div className="legend">{Object.entries(CAT_LABEL).map(([k, l]) => <span key={k} className={"hl hl-" + k}>{t(l)}</span>)}</div>
                  {busy.hl ? <p className="muted"><span className="spin" /> {t("reader.picking")}</p>
                    : <button className={aiHl.length ? "link" : "ai"} onClick={() => runHighlights()}>
                        {!aiHl.length && <Sparkles size={15} aria-hidden />}{t(aiHl.length ? "reader.repick" : "reader.autoHighlight")}</button>}
                  <Who text={who("highlights", hlBy)} cfg={cfg} feature="highlights" onPick={busy.hl ? undefined : runHighlights} />
                  {Object.keys(CAT_LABEL).map((cat) => {
                    const xs = aiHl.filter((h) => h.category === cat);
                    if (!xs.length) return null;
                    return <div key={cat}><h4>{t(CAT_LABEL[cat])}</h4>
                      {xs.map((h) => <div key={h.id} className={"hlitem hlb-" + cat} onClick={() => toPage(h.page, h.text)}>{h.text}<small> p.{h.page}</small></div>)}</div>;
                  })}
                </section>
                <section className="aiblock">
                  <h3>{t("reader.myHighlights")}</h3>
                  {!myHl.length && <p className="hint">{t("reader.myHighlightsHint")}</p>}
                  {myHl.map((h) => (
                    <div key={h.id} className={"hlitem hlb-" + (h.color || "yellow")}>
                      <div onClick={() => toPage(h.page, h.text)}>{h.text}<small> p.{h.page}</small></div>
                      <input className="note" placeholder={t("reader.note")} value={h.note || ""} onChange={(e) => saveMine(myHl.map((x) => x.id === h.id ? { ...x, note: e.target.value } : x))} />
                      <button className="link danger" onClick={() => saveMine(myHl.filter((x) => x.id !== h.id))}>{t("common.delete")}</button>
                    </div>
                  ))}
                </section>
                <section className="aiblock">
                  <div className="sec-h"><h3>{t("reader.explHeading")}</h3>
                    {expls.length > 0 && <label className="check"><input type="checkbox" checked={showEx} onChange={(e) => setShowEx(e.target.checked)} /> {t("reader.showInText")}</label>}</div>
                  {!expls.length && <p className="hint">{t("reader.explHint")}</p>}
                  {[...expls].reverse().map((e) => (
                    <div key={e.id} className="note-item">
                      <button type="button" className="src jump" title={t("reader.explJump")} disabled={!e.page} onClick={() => jumpExpl(e)}>
                        <span>{e.kind === "region" ? <i>{t("reader.explRegion")}</i> : e.source}{e.page ? <small> p.{e.page}</small> : null}</span></button>
                      {(() => {
                        const long = e.text.length > 280, open = openEx.has(e.id), folded = long && !open;
                        const toggle = () => setOpenEx((o) => { const n = new Set(o); if (!n.delete(e.id)) n.add(e.id); return n; });
                        return <>
                          {/* folded: a preview only; its links stay out of the Tab order until it is opened */}
                          <div id={"expl-" + e.id} className={"expl-ans" + (folded ? " folded" : "")}
                            ref={(el) => { if (el) { if (folded) el.setAttribute("inert", ""); else el.removeAttribute("inert"); } }}>
                            <Markdown text={e.text} onPage={toPage} /></div>
                          {long && <button type="button" className="link more" aria-expanded={open} aria-controls={"expl-" + e.id} onClick={toggle}>
                            {t(open ? "reader.explLess" : "reader.explMore")}</button>}
                        </>;
                      })()}
                      <div className="row between"><Who text={who("explain", e)} />
                        <button className="icon" title={t("reader.explDelete")} aria-label={t("reader.explDelete")} onClick={() => deleteExpl(e.id)}><Trash2 size={14} /></button></div>
                    </div>
                  ))}
                </section>
              </>}

              {tab === "translate" && <>
                <section className="aiblock">
                  <div className="sec-h"><h3>{t("reader.trHeading")}</h3>
                  </div>
                  <div className="seg">{TR_MODES.map(([m, l]) => <button key={m} className={transMode === m ? "on" : ""} onClick={() => setTransMode(m)}>{t(l)}</button>)}</div>
                  <p className="hint">{t("reader.paraHint")}</p>
                  <Who text={who("translate")} />
                </section>
                <section className="aiblock">
                  <div className="sec-h"><h3>{t("reader.fullHeading")}</h3>
                    {full && <span className="muted">{t("reader.fullProgress", { done: full.done.length, total: full.total })}</span>}</div>
                  <p className="hint">{t("reader.fullHint")}</p>
                  {full && full.total > 0 && <div className="progress"><span style={{ width: `${(full.done.length / full.total) * 100}%` }} /></div>}
                  <div className="row wrap">
                    {fullBusy ? <button className="ghost" onClick={stopFull}><Square size={13} aria-hidden />{t("reader.fullStop")}</button>
                      : full && full.total > 0 && full.done.length >= full.total ? null
                      : <button className="ai" onClick={runFull}><Sparkles size={15} aria-hidden />{t(full?.done.length ? "reader.fullResume" : "reader.fullStart")}</button>}
                    {fullBusy && <span className="muted"><span className="spin" /></span>}
                  </div>
                  {full?.file && !fullBusy && <details className="fullread">
                    <summary>{t("reader.fullRead")} <small className="muted">{t("reader.fullSaved")}</small></summary>
                    <Markdown text={full.file} onPage={toPage} />
                  </details>}
                  <Who text={who("translate")} />
                </section>
                <section className="aiblock">
                  <h3>{t("reader.notesHeading")}</h3>
                  {!notes.length && <p className="hint">{t("reader.notesHint")}</p>}
                  {[...notes].reverse().map((n) => (
                    <div key={n.id} className="note-item">
                      <div className="src" onClick={() => n.page && toPage(n.page, n.source)}>{n.source}{n.page ? <small> p.{n.page}</small> : null}</div>
                      <Markdown text={n.text} onPage={toPage} />
                      <div className="row between"><Who text={who("translate", n)} />
                        <button className="icon" title={t("reader.noteDelete")} aria-label={t("reader.noteDelete")} onClick={() => deleteNote(n.id)}><Trash2 size={14} /></button></div>
                    </div>
                  ))}
                </section>
              </>}

              {tab === "bib" && <>
                <section className="aiblock"><h3>BibTeX</h3><BibPanel paper={paper} onChange={setPaper} /></section>
                <section className="aiblock">
                  <h3>{t("common.folders")}</h3>
                  <div className="folderpick">
                    {folders.map((f) => (
                      <label key={f.id} className="check">
                        <input type="checkbox" checked={paper.folders.includes(f.id)} onChange={async (e) => {
                          const next = e.target.checked ? [...paper.folders, f.id] : paper.folders.filter((x) => x !== f.id);
                          setPaper(await api.patchPaper(id, { folders: next }));
                        }} /> {pathOf(f, folders)}
                      </label>
                    ))}
                    {!folders.length && <p className="hint">{t("reader.noFolders")}</p>}
                  </div>
                </section>
              </>}
            </div>
            {tab === "ai" && <div className="dock composer">
              {quote && <div className="quote">“{quote.text.slice(0, 220)}{quote.text.length > 220 ? "…" : ""}” <small>p.{quote.page}</small><button className="icon" aria-label={t("common.close")} onClick={() => setQuote(null)}><X size={13} /></button></div>}
              {attach && <div className="quote"><img className="cap-thumb" src={"data:image/png;base64," + attach.image} /> <small>p.{attach.page}</small><button className="icon" aria-label={t("common.close")} onClick={() => setAttach(null)}><X size={13} /></button></div>}
              <div className="box">
                <textarea ref={composerRef} rows={1} value={draft} placeholder={t("reader.chatPlaceholder")} onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); sendChat(); } }} />
                <button onClick={sendChat} disabled={!!busy.chat} aria-label={t("reader.send")} title={t("reader.send")}><Send size={15} /></button>
              </div>
              <Who text={chatPick ? t("reader.chatUses", { model: whoUse(chatPick) })
                : who("chat") + (decisionUse(cfg, "route").api !== "off" ? " · " + t("reader.routedBy", { model: decisionLabel(cfg, "route") }) : "")}
                cfg={cfg} feature="chat" current={chatPick} onPick={pickChatUse} onReset={() => pickChatUse(null)} title={t("reader.chatModelPick")} />
              {onPlan && usageUrl && <div className="who plan-usage">
                {tn("reader.onPlan", { manage: <a href={usageUrl} target="_blank" rel="noreferrer">{t("ai.acct.manageUsage")}</a> })}</div>}
            </div>}
          </aside>}
        </div>
      </div>

      <nav className="rail right" aria-label={t("reader.panels")}>
        {TABS.map(([k, l, Icon]) =>
          <button key={k} className={"icon" + (panelOpen && tab === k ? " on" : "")} title={t(l)} aria-label={t(l)} aria-pressed={panelOpen && tab === k} onClick={() => openTab(k)}><Icon size={19} /></button>)}
      </nav>
    </div>
  );
}

function pathOf(f: Folder, all: Folder[]): string {
  const parts = [f.name];
  let p = f.parent;
  let guard = 0;
  while (p && guard++ < 20) { const x = all.find((y) => y.id === p); if (!x) break; parts.unshift(x.name); p = x.parent; }
  return parts.join(" / ");
}

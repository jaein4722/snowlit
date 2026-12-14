import { forwardRef, memo, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Document, Outline, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";
import "react-pdf/dist/Page/AnnotationLayer.css";
import type { Answered, EqRegion, Highlight, PageBlocks } from "./api";
import Markdown from "./Markdown";
import { t } from "./i18n";

pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();

// PDF.js errors can include the full URL, including the server token. Show only known causes.
function pdfLoadMessage(error: Error & { status?: number }) {
  if (error.message?.startsWith("Setting up fake worker failed")) return t("pdf.workerError");
  if (error.name === "MissingPDFException") return t("pdf.missing");
  if (error.name === "InvalidPDFException") return t("pdf.invalid");
  if (error.name === "PasswordException") return t("pdf.password");
  if (error.status) return t("pdf.httpError", { status: error.status });
  if (/failed to fetch|networkerror|load failed/i.test(error.message)) return t("pdf.fetchError");
  return t("pdf.loadError");
}

export type PdfHandle = { scrollToPage: (n: number, text?: string, y?: number) => void };
export const ZOOM_MIN = 0.4, ZOOM_MAX = 3;
/** At most this many canvas pixels per page (about 64 MB): high zoom on a high-DPI screen stays bounded. */
const MAX_CANVAS_PIXELS = 16_777_216;
const clampZoom = (z: number) => Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, +z.toFixed(3)));
/** Where an internal link or a printed citation points: page and position as page fractions. */
/** name: the named destination (e.g. "cite.brown2020language"), when the link has one. */
export type LinkTarget = { page: number; x: number | null; y: number; clientX: number; clientY: number; name?: string };
export type CiteClick = { number: number; page: number; clientX: number; clientY: number };
export type Selection = { text: string; page: number; rect: DOMRect };
/** frac = [x, y, w, h] as fractions of the page: a stable key for the same region at any zoom. */
export type Capture = { image: string; page: number; rect: DOMRect; frac: number[]; label?: string };

// Compatibility forms and accents folded: a ligature "ﬁ" matches "fi", a math letter "𝑥" an "x", "é" an "e"
const squash = (s: string) => s.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]/g, "");
const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]!));

type Range = { a: number; b: number; cls: string; id: string };

/** Map highlight sentences onto pdf.js text items (character ranges per item). */
function computeRanges(items: string[], hls: Highlight[]): Map<number, Range[]> {
  const starts: number[] = [];
  let S = "";
  items.forEach((s) => { starts.push(S.length); S += s + " "; });
  const sq: string[] = [];
  const idx: number[] = [], ends: number[] = [];  // where each letter's character starts and ends in S
  for (let i = 0; i < S.length;) {  // by code point ("𝑥" is two UTF-16 units); "ﬁ" gives two letters at one place
    const ch = String.fromCodePoint(S.codePointAt(i)!);
    for (const c of squash(ch)) { sq.push(c); idx.push(i); ends.push(i + ch.length); }
    i += ch.length;
  }
  const sqs = sq.join("");
  const out = new Map<number, Range[]>();
  for (const h of hls) {
    const key = squash(h.text);
    if (key.length < 8) continue;
    let pos = sqs.indexOf(key);
    let len = key.length;
    if (pos < 0 && key.length > 60) { pos = sqs.indexOf(key.slice(0, 60)); len = Math.min(key.length, sqs.length - pos); }
    if (pos < 0) continue;
    const a = idx[pos], b = ends[Math.min(pos + len - 1, idx.length - 1)];
    const cls = "hl " + (h.mine ? "hl-" + (h.color || "yellow") : "hl-" + h.category);
    items.forEach((s, i) => {
      const st = starts[i], en = st + s.length;
      if (en <= a || st >= b || !s) return;
      const r = { a: Math.max(a, st) - st, b: Math.min(b, en) - st, cls, id: h.id };
      out.set(i, [...(out.get(i) || []), r]);
    });
  }
  return out;
}

/** A text item's HTML in the text layer: its highlights as <mark>s, inside a <data> element that names the PDF font
 * the item is set in (fitTextLayer reads it; not a span, which pdf.js's text-layer CSS would position on its own). */
function renderItem(str: string, ranges: Range[] | undefined, font: string) {
  const open = `<data value="${esc(font)}">`;
  if (!ranges?.length) return open + esc(str) + "</data>";
  const rs = [...ranges].sort((x, y) => x.a - y.a);
  let out = "", cur = 0;
  for (const r of rs) {
    if (r.a < cur) continue;
    out += esc(str.slice(cur, r.a)) + `<mark class="${r.cls}" data-hl="${r.id}">` + esc(str.slice(r.a, r.b)) + "</mark>";
    cur = r.b;
  }
  return open + out + esc(str.slice(cur)) + "</data>";
}

/** pdf.js sets each run of the text layer in a generic font (often sans-serif for a serif paper) and stretches it to
 * the run's width on the page. Only the run's ends then sit right: inside it the letters drift from the canvas, by
 * up to a letter mid-line, so highlights and the selection miss the words. Once the PDF's own fonts are loaded (the
 * canvas uses them), set each run in its own font and stretch that instead. Widths are measured the way pdf.js
 * does, on a canvas: no layout, and the same on rotated pages. */
let measurer: CanvasRenderingContext2D | null = null;
function fitTextLayer(page: HTMLElement | null) {
  if (!page) return;
  const ctx = measurer || (measurer = document.createElement("canvas").getContext("2d"));
  if (!ctx) return;
  const loaded = new Set<string>();
  document.fonts.forEach((f) => { if (f.status === "loaded") loaded.add(f.family); });
  const width = (text: string, family: string) => { ctx.font = `100px ${family}`; return ctx.measureText(text).width; };
  page.querySelectorAll<HTMLElement>(".textLayer span[role=presentation]").forEach((el) => {
    const font = (el.firstElementChild as HTMLDataElement | null)?.value;
    if (!font || !loaded.has(font) || el.dataset.fit) return;
    const text = el.textContent || "", generic = el.style.fontFamily || "sans-serif";
    const was = width(text, generic), now = width(text, `"${font}"`);
    if (!(was > 0 && now > 0)) return;
    const tf = el.style.transform, m = /scaleX\(([^)]+)\)/.exec(tf);
    const sx = `scaleX(${(m ? parseFloat(m[1]) || 1 : 1) * was / now})`;
    el.style.fontFamily = `"${font}", ${generic}`;
    el.style.transform = m ? tf.replace(m[0], sx) : `${tf} ${sx}`.trim();
    el.dataset.fit = "1";
  });
}

/** The display equation under the pointer (page fractions), with room on the left for its fx button
 * (the left of a display is white space; the equation number sits on the right). */
function eqUnder(eqs: EqRegion[], el: HTMLElement, e: React.PointerEvent) {
  const r = el.getBoundingClientRect();
  const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
  const padX = 34 / r.width, padY = 4 / r.height;
  return eqs.findIndex(({ rect: [ex, ey, ew, eh] }) => x >= ex - padX && x <= ex + ew + padY && y >= ey - padY && y <= ey + eh + padY);
}

const NO_HL: Highlight[] = [];

// Memoised: a page re-renders only when its own props change. Re-rendering the text layer replaces its DOM,
// which drops the reader's text selection and makes scrolling stutter, so every prop here must be stable.
/** The paragraph under the pointer and which of its boxes: [paragraph, box], or [-1, -1]. */
function blockUnder(b: PageBlocks, el: HTMLElement, e: React.PointerEvent): [number, number] {
  const r = el.getBoundingClientRect();
  const x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height, p = 3 / r.height;
  for (let i = 0; i < b.blocks.length; i++) {
    const rs = b.blocks[i].rects || [b.blocks[i].rect];
    const k = rs.findIndex(([bx, by, bw, bh]) => x >= bx - p && x <= bx + bw + p && y >= by - p && y <= by + bh + p);
    if (k >= 0) return [i, k];
  }
  return [-1, -1];
}

const PdfPage = memo(function PdfPage({ n, width, visible, highlights, aspect, onAspect, equations, onEquation, blocks, hoverBlock, onParaMove, busy, onRetry, failedWhy }: {
  n: number; width: number; visible: boolean; highlights: Highlight[]; aspect: number; onAspect: (n: number, a: number) => void;
  equations?: EqRegion[]; onEquation?: (n: number, eq: EqRegion, button: DOMRect) => void;
  /** paragraph translation mode: this page's paragraphs (null while loading), the hovered one, and the hover callback */
  blocks?: PageBlocks | null; hoverBlock?: number; onParaMove?: (n: number, i: number, page: HTMLElement, k?: number) => void;
  /** this page is being translated (shown as a small badge) */
  busy?: boolean;
  /** its translation failed (why): the badge offers to try again */
  onRetry?: (n: number) => void; failedWhy?: string;
}) {
  const [items, setItems] = useState<string[]>([]);
  const [hoverEq, setHoverEq] = useState(-1);
  const ranges = useMemo(() => computeRanges(items, highlights), [items, highlights]);
  const renderer = useCallback(({ str, itemIndex, fontName }: { str: string; itemIndex: number; fontName?: string }) =>
    renderItem(str, ranges.get(itemIndex), fontName || ""), [ranges]);
  const box = useRef<HTMLDivElement>(null);
  // after the text layer (its runs) and after the canvas (the fonts are loaded by then), whichever comes last
  const fit = useCallback(() => fitTextLayer(box.current), []);
  useEffect(() => setHoverEq(-1), [equations]);
  const eq = equations?.[hoverEq];
  // The rendered page (canvas + text layer) is kept apart from hover state: re-rendering <Page> with new
  // callbacks redraws its text layer, which drops the selection and costs time on every pointer move.
  const onLoad = useCallback((p: any) => onAspect(n, p.originalHeight / p.originalWidth), [n, onAspect]);
  const onText = useCallback((tc: any) => setItems(tc.items.map((it: any) => ("str" in it ? it.str : ""))), []);
  const dpr = Math.min(window.devicePixelRatio || 1, Math.sqrt(MAX_CANVAS_PIXELS / (width * width * aspect)));
  const pageEl = useMemo(() => (
    <Page
      pageNumber={n}
      width={width}
      devicePixelRatio={dpr}
      renderAnnotationLayer
      renderTextLayer
      customTextRenderer={renderer}
      onLoadSuccess={onLoad}
      onGetTextSuccess={onText}
      onRenderTextLayerSuccess={fit}
      onRenderSuccess={fit}
      loading={<div className="page-loading" style={{ height: Math.round(width * aspect) }} />}
    />
  ), [n, width, dpr, renderer, onLoad, onText, fit]);
  return (
    <div ref={box} className="pdf-page" data-page={n} style={{ width, minHeight: Math.round(width * aspect) }}
      onPointerMove={equations?.length || blocks ? (e) => {
        if (equations?.length) { const i = eqUnder(equations, e.currentTarget, e); if (i !== hoverEq) setHoverEq(i); }
        // not while dragging a selection or with text selected (the selection menu is up)
        if (blocks && onParaMove && !e.buttons && !String(window.getSelection() || "").trim()) {
          const [i, k] = blockUnder(blocks, e.currentTarget, e);
          onParaMove(n, i, e.currentTarget, k);
        }
      } : undefined}
      onPointerLeave={() => { setHoverEq(-1); if (blocks && onParaMove) onParaMove(n, -1, null as any); }}>
      {visible ? pageEl : <div className="page-loading" style={{ height: Math.round(width * aspect) }}>{n}</div>}
      {visible && eq && onEquation && (
        <>
          <div className="eq-zone" style={{ left: `${eq.rect[0] * 100}%`, top: `${eq.rect[1] * 100}%`,
            width: `${eq.rect[2] * 100}%`, height: `${eq.rect[3] * 100}%` }} />
          <button className="eq-fx" title={t("eq.fxTitle")} aria-label={eq.number ? t("eq.fxLabelNumbered", { label: `(${eq.number})` }) : t("eq.fxLabel")}
            style={{ left: `${eq.rect[0] * 100}%`, top: `${(eq.rect[1] + eq.rect[3] / 2) * 100}%` }}
            onMouseUp={(e) => e.stopPropagation()}
            onClick={(e) => onEquation(n, eq, e.currentTarget.getBoundingClientRect())}>fx</button>
        </>
      )}
      {visible && blocks && hoverBlock != null && hoverBlock >= 0 && blocks.blocks[hoverBlock] &&
        (blocks.blocks[hoverBlock].rects || [blocks.blocks[hoverBlock].rect]).map(([x, y, w, h], k) =>
          <div key={k} className="para-outline" style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` }} />)}
      {visible && busy && <div className="tr-busy"><span className="spin" /> {t("reader.paraLoading")}</div>}
      {visible && onRetry && <div className="tr-busy failed" role="status" title={failedWhy}>{t("reader.pageFailed")}{" "}
        <button className="link" onClick={() => onRetry(n)}>{t("reader.retry")}</button></div>}
      <div className="page-num">{n}</div>
    </div>
  );
});

const PdfView = forwardRef<PdfHandle, {
  url: string; zoom: number; highlights: Highlight[]; captureMode: boolean;
  onPage: (n: number) => void; onNumPages: (n: number) => void;
  onSelect: (s: Selection | null) => void; onCapture: (c: Capture) => void; onCaptureEnd: () => void;
  /** return true when the link was handled (e.g. a citation card opened) so the view doesn't jump */
  onLink?: (t: LinkTarget) => Promise<boolean> | boolean; onCite?: (c: CiteClick) => void;
  /** text to preview instead of a page crop (e.g. the bibliography entry at that target) */
  previewText?: (t: LinkTarget) => Promise<string | null>;
  showOutline?: boolean; onCloseOutline?: () => void;
  /** page to open at (restored reading position) */
  initialPage?: number;
  /** display equations per page ("1": [...]) and what to do with one, rendered sharp */
  equations?: Record<string, EqRegion[]>; onEquation?: (c: Capture) => void;
  /** pinch, Ctrl/Cmd+wheel and Ctrl/Cmd +/-/0 zoom the PDF only (not the whole page) */
  onZoom?: (z: number) => void;
  /** paragraph translation: when on, visible pages load their paragraphs (and translation) and hovering a
   * paragraph shows its translation next to it */
  /** translation view: off, the translated PDF (overlay: `url` is then the translated file and pages being read get
   * translated), or one paragraph at a time on hover */
  transMode?: "off" | "overlay" | "hover"; paraWho?: (stored?: Answered) => string;
  /** a page's paragraphs were just translated (the translated PDF can be reloaded) */
  onPageTranslated?: (n: number) => void;
  /** the page's paragraph boxes (and translation if cached): no AI */
  getBlocks?: (n: number) => Promise<PageBlocks>;
  /** translate the page's paragraphs (an AI call, only when the reader points at an untranslated paragraph) */
  translateBlocks?: (n: number, force?: boolean) => Promise<PageBlocks>;
  /** a click on an underlined (translated) passage: the note's id */
  onNote?: (id: string, rect: DOMRect) => void;
}>(function PdfView({ url, zoom, highlights, captureMode, onPage, onNumPages, onSelect, onCapture, onCaptureEnd, onLink, onCite, previewText, showOutline, onCloseOutline, initialPage, equations, onEquation, onZoom, transMode = "off", getBlocks, translateBlocks, paraWho, onNote, onPageTranslated }, ref) {
  const paraMode = transMode === "hover", overlayMode = transMode === "overlay";
  const [hasOutline, setHasOutline] = useState<boolean | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const pdfDoc = useRef<any>(null);
  const pointer = useRef({ x: 0, y: 0 });
  const [num, setNum] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [boxW, setBoxW] = useState(800);
  const [visible, setVisible] = useState<Set<number>>(new Set([1, 2]));
  const [cur, setCur] = useState(1);
  const [aspects, setAspects] = useState<Record<number, number>>({});
  const [drag, setDrag] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const width = Math.max(320, Math.min(boxW - 64, 1100) * zoom);
  const defAspect = Object.values(aspects)[0] || 1.294;

  useEffect(() => {
    const el = box.current!;
    const ro = new ResizeObserver(() => setBoxW(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Keep a page anchored while page sizes change (restored position on open, zoom changes, the
  // panel next to the PDF settling). The anchor is dropped as soon as the reader scrolls, clicks or types.
  const anchor = useRef<number | null>(null);
  const currentRef = useRef(1);
  const startPage = useRef(initialPage);
  const holdAt = (n: number) => {
    const el = box.current, p = el?.querySelector<HTMLElement>(`.pdf-page[data-page="${n}"]`);
    if (el && p && Math.abs(el.scrollTop - (p.offsetTop - 12)) > 2) el.scrollTop = p.offsetTop - 12;
  };
  useEffect(() => {
    const el = box.current!;
    const release = () => { anchor.current = null; };
    el.addEventListener("wheel", release, { passive: true });
    el.addEventListener("touchstart", release, { passive: true });
    el.addEventListener("pointerdown", release);
    window.addEventListener("keydown", release);
    const ro = new ResizeObserver(() => { if (anchor.current) holdAt(anchor.current); });
    ro.observe(el);
    const doc = el.querySelector(".react-pdf__Document");
    if (doc) ro.observe(doc);
    return () => {
      ro.disconnect();
      el.removeEventListener("wheel", release); el.removeEventListener("touchstart", release);
      el.removeEventListener("pointerdown", release); window.removeEventListener("keydown", release);
    };
  }, [num]);
  useEffect(() => {  // open at the restored page
    if (!num) return;
    const n = startPage.current;
    startPage.current = undefined;
    if (n && n > 1 && n <= num) { anchor.current = n; requestAnimationFrame(() => holdAt(n)); }
  }, [num]);
  useEffect(() => { startPage.current = initialPage; }, [url]);
  // A new file for the same paper (the translated PDF with more pages, or back to the original): stay on the page
  // being read once the new file is loaded.
  const restoreTo = useRef<number | null>(null);
  const [loads, setLoads] = useState(0);
  // The file shown. If the file changes while react-pdf is still loading one, it resolves that document late and then
  // destroys it while the pages use it, and the app goes blank (opening a paper in the translated view did this: the
  // original, then the translated file mid-load). So a new file waits until the one loading has loaded or failed, and
  // then the latest one asked for is shown.
  const [shownFile, setShownFile] = useState(url);
  const fileLoading = useRef(true);
  const wantedFile = useRef(url);
  wantedFile.current = url;
  useEffect(() => {
    if (!fileLoading.current && url !== shownFile) { fileLoading.current = true; setShownFile(url); }
  }, [url, shownFile]);
  const fileSettled = () => {
    fileLoading.current = false;
    if (wantedFile.current !== shownFile) { fileLoading.current = true; setShownFile(wantedFile.current); }
  };
  const prevUrl = useRef(url);
  if (prevUrl.current !== url) {
    if (currentRef.current > 1) restoreTo.current = currentRef.current;
    prevUrl.current = url;
  }
  useEffect(() => {
    const n = restoreTo.current;
    if (!loads || !n) return;
    restoreTo.current = null;
    anchor.current = n;
    requestAnimationFrame(() => holdAt(n));
  }, [loads]);
  // ---- zoom the PDF only, like a desktop PDF viewer: pinch / Ctrl or Cmd + wheel / Ctrl or Cmd + (+, -, 0).
  // While the gesture runs the pages are scaled with a CSS transform (cheap, smooth); when it pauses the new
  // zoom is committed, pages re-render sharp, and the point under the cursor stays where it was.
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const onZoomRef = useRef(onZoom);
  onZoomRef.current = onZoom;
  const gesture = useRef<{ z: number; target: number; ox: number; oy: number; cx: number; cy: number; timer?: number } | null>(null);
  const cursorHold = useRef<{ ox: number; oy: number; cx: number; cy: number; r: number } | null>(null);
  const docEl = () => box.current?.querySelector<HTMLElement>(".react-pdf__Document") ?? null;
  const commitZoom = () => {
    const g = gesture.current;
    gesture.current = null;
    if (!g) return;
    if (Math.abs(g.target - g.z) < 0.001) { const d = docEl(); if (d) d.style.transform = ""; return; }
    cursorHold.current = { ox: g.ox, oy: g.oy, cx: g.cx, cy: g.cy, r: g.target / g.z };
    onZoomRef.current?.(g.target);
  };
  const previewZoom = (next: number, cx: number, cy: number) => {
    const el = box.current, d = docEl();
    if (!el || !d || !onZoomRef.current) return;
    let g = gesture.current;
    if (!g) {
      anchor.current = null;
      g = gesture.current = { z: zoomRef.current, target: zoomRef.current, cx, cy,
        ox: el.scrollLeft + cx - d.offsetLeft, oy: el.scrollTop + cy - d.offsetTop };
    }
    g.target = clampZoom(next);
    d.style.transformOrigin = `${g.ox}px ${g.oy}px`;
    d.style.transform = `scale(${g.target / g.z})`;
    window.clearTimeout(g.timer);
    g.timer = window.setTimeout(commitZoom, 160);
  };
  useEffect(() => {
    const el = box.current!;
    const at = (x: number, y: number) => { const r = el.getBoundingClientRect(); return [x - r.left, y - r.top] as const; };
    const wheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();  // keep the browser/webview from zooming the whole UI
      const dy = Math.max(-25, Math.min(25, e.deltaMode ? e.deltaY * 16 : e.deltaY));
      const [cx, cy] = at(e.clientX, e.clientY);
      previewZoom((gesture.current?.target ?? zoomRef.current) * Math.exp(-dy * 0.01), cx, cy);
    };
    // Safari reports trackpad pinch as gesture events instead of ctrl+wheel.
    let start = 1;
    const gStart = (e: any) => { e.preventDefault(); start = gesture.current?.target ?? zoomRef.current; };
    const gChange = (e: any) => { e.preventDefault(); const [cx, cy] = at(e.clientX, e.clientY); previewZoom(start * e.scale, cx, cy); };
    const key = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      const cx = el.clientWidth / 2, cy = el.clientHeight / 2, cur = gesture.current?.target ?? zoomRef.current;
      if (e.key === "=" || e.key === "+") { e.preventDefault(); previewZoom(cur * 1.15, cx, cy); }
      else if (e.key === "-") { e.preventDefault(); previewZoom(cur / 1.15, cx, cy); }
      else if (e.key === "0") { e.preventDefault(); previewZoom(1, cx, cy); }
    };
    el.addEventListener("wheel", wheel, { passive: false });
    el.addEventListener("gesturestart", gStart as any);
    el.addEventListener("gesturechange", gChange as any);
    window.addEventListener("keydown", key);
    return () => {
      el.removeEventListener("wheel", wheel); el.removeEventListener("gesturestart", gStart as any);
      el.removeEventListener("gesturechange", gChange as any); window.removeEventListener("keydown", key);
    };
  }, []);
  useLayoutEffect(() => {  // a new zoom: drop the preview transform and keep the right spot in view, before paint
    const d = docEl();
    if (d) d.style.transform = "";
    const h = cursorHold.current, el = box.current;
    if (h && el && d) {
      cursorHold.current = null;
      el.scrollTop = d.offsetTop + h.oy * h.r - h.cy;
      el.scrollLeft = d.offsetLeft + h.ox * h.r - h.cx;
      return;
    }
    // zoom from the toolbar keeps the page being read in view
    if (num) { anchor.current = anchor.current ?? currentRef.current; requestAnimationFrame(() => anchor.current && holdAt(anchor.current)); }
  }, [zoom]);

  // lazy rendering + current-page tracking
  useEffect(() => {
    const el = box.current!;
    const update = () => {
      const top = el.scrollTop, bottom = top + el.clientHeight;
      const vis = new Set<number>();
      let current = 1, best = -1;
      el.querySelectorAll<HTMLElement>(".pdf-page").forEach((p) => {
        const n = +p.dataset.page!;
        const pt = p.offsetTop, pb = pt + p.offsetHeight;
        if (pb > top - el.clientHeight && pt < bottom + el.clientHeight) vis.add(n);
        const overlap = Math.min(pb, bottom) - Math.max(pt, top);
        if (overlap > best) { best = overlap; current = n; }
      });
      setVisible((old) => (old.size === vis.size && [...vis].every((v) => old.has(v)) ? old : vis));
      setPara((h) => (h ? null : h));  // the card is placed for the old scroll position
      currentRef.current = anchor.current ?? current;  // while anchored, the anchored page is the one being read
      onPage(currentRef.current);
      setCur(currentRef.current);
    };
    update();
    el.addEventListener("scroll", update, { passive: true });
    return () => el.removeEventListener("scroll", update);
  }, [num, width]);

  useImperativeHandle(ref, () => ({
    scrollToPage(n: number, text?: string, y?: number) {
      anchor.current = null;
      const el = box.current!;
      const p = el.querySelector<HTMLElement>(`.pdf-page[data-page="${n}"]`);
      if (!p) return;
      el.scrollTo({ top: p.offsetTop - 12 + (y ? Math.max(0, y * p.offsetHeight - 60) : 0), behavior: "smooth" });
      if (text) {
        // after render, scroll the highlighted mark into view
        setTimeout(() => {
          const key = squash(text).slice(0, 40);
          const marks = p.querySelectorAll<HTMLElement>("mark.hl");
          for (const m of Array.from(marks)) {
            if (key.startsWith(squash(m.textContent || "").slice(0, 10)) && m.textContent!.length > 3) {
              // Scroll the PDF box only: scrollIntoView would also scroll the page's text layer (overflow
              // hidden is still scrollable), which leaves every mark on the page off its printed line.
              const top = m.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
              el.scrollTo({ top: top - el.clientHeight / 2, behavior: "smooth" });
              m.classList.add("flash"); setTimeout(() => m.classList.remove("flash"), 1500);
              break;
            }
          }
        }, 600);
      }
    },
  }), []);

  // Where a PDF destination lands: page + position (fractions), from the page's own coordinates.
  const locate = async (dest: any, pageNumber: number): Promise<LinkTarget> => {
    const base = { page: pageNumber, x: null as number | null, y: 0, clientX: pointer.current.x, clientY: pointer.current.y,
                   name: typeof dest === "string" ? dest : undefined };
    try {
      const d = typeof dest === "string" ? await pdfDoc.current?.getDestination(dest) : dest;
      if (!Array.isArray(d) || !pdfDoc.current) return base;
      const page = await pdfDoc.current.getPage(pageNumber);
      const [vx0, vy0, vx1, vy1] = page.view;
      const kind = d[1]?.name;
      let x: number | null = null, y: number | null = null;
      if (kind === "XYZ") { x = d[2]; y = d[3]; } else if (kind === "FitH" || kind === "FitBH") y = d[2];
      else if (kind === "FitR") { x = d[2]; y = d[5]; }
      return { ...base, x: typeof x === "number" ? (x - vx0) / (vx1 - vx0) : null,
               y: typeof y === "number" ? Math.min(1, Math.max(0, (vy1 - y) / (vy1 - vy0))) : 0 };
    } catch { return base; }
  };
  // ---- hover preview of internal links (figures, sections, equations, bibliography entries)
  // Adapted from a colleague's private project (used with permission).
  const [preview, setPreview] = useState<null | { x: number; y: number; img?: string; text?: string }>(null);
  const hoverTimer = useRef<number>();
  const annots = useRef(new Map<number, Promise<any[]>>());
  const shots = useRef(new Map<number, Promise<HTMLCanvasElement>>());
  const destOf = async (pageNo: number, annotId: string) => {
    if (!annots.current.has(pageNo)) annots.current.set(pageNo, pdfDoc.current.getPage(pageNo).then((p: any) => p.getAnnotations()));
    const a = (await annots.current.get(pageNo)!).find((x: any) => x.id === annotId);
    if (!a?.dest) return null;
    const d = typeof a.dest === "string" ? await pdfDoc.current.getDestination(a.dest) : a.dest;
    if (!Array.isArray(d)) return null;
    const target = typeof d[0] === "number" ? d[0] + 1 : (await pdfDoc.current.getPageIndex(d[0])) + 1;
    return { dest: d, page: target, name: typeof a.dest === "string" ? a.dest as string : undefined };
  };
  const pageShot = (n: number) => {  // the target page rendered off screen, 3 kept
    if (!shots.current.has(n)) {
      if (shots.current.size >= 3) shots.current.delete(shots.current.keys().next().value!);
      shots.current.set(n, (async () => {
        const page = await pdfDoc.current.getPage(n);
        const vp = page.getViewport({ scale: (440 * (window.devicePixelRatio || 1)) / page.getViewport({ scale: 1 }).width });
        const c = document.createElement("canvas");
        c.width = Math.ceil(vp.width); c.height = Math.ceil(vp.height);
        await page.render({ canvasContext: c.getContext("2d")!, viewport: vp }).promise;
        return c;
      })());
    }
    return shots.current.get(n)!;
  };
  const captionAt = async (n: number, y: number) => {  // is the target a "Figure N" caption?
    const page = await pdfDoc.current.getPage(n);
    const [, vy0, , vy1] = page.view;
    const tc = await page.getTextContent();
    return tc.items.some((it: any) => /^\s*(fig(ure)?\.?)\s*\d/i.test(it.str || "") &&
      Math.abs((vy1 - it.transform[5]) / (vy1 - vy0) - y) < 0.035);
  };
  const showPreview = async (a: HTMLElement, x: number, y: number) => {
    const section = a.closest<HTMLElement>("[data-annotation-id]");
    const pageEl = a.closest<HTMLElement>(".pdf-page");
    if (!section || !pageEl || !pdfDoc.current) return;
    const hit = await destOf(+pageEl.dataset.page!, section.dataset.annotationId!);
    if (!hit) return;
    const target = { ...(await locate(hit.dest, hit.page)), name: hit.name };
    const text = previewText ? await previewText(target) : null;
    if (text) { setPreview({ x, y, text }); return; }
    // a figure caption sits under its figure: show up to half a page above it, ending just below it
    const caption = await captionAt(hit.page, target.y);
    const top = Math.max(0, caption ? target.y - 0.5 : target.y - 0.02);
    const bottom = Math.min(1, caption ? target.y + 0.07 : top + 0.4);
    const c = await pageShot(hit.page);
    const h = Math.max(20, Math.round(c.height * (bottom - top))), sy = Math.min(c.height - h, Math.round(top * c.height));
    const crop = document.createElement("canvas");
    crop.width = c.width; crop.height = h;
    crop.getContext("2d")!.drawImage(c, 0, sy, c.width, h, 0, 0, c.width, h);
    setPreview({ x, y, img: crop.toDataURL("image/png") });
  };
  const onLinkOver = (e: React.PointerEvent) => {
    const a = (e.target as HTMLElement).closest<HTMLElement>(".annotationLayer a[href='#']");
    window.clearTimeout(hoverTimer.current);
    if (!a) return;
    const x = e.clientX, y = e.clientY;
    hoverTimer.current = window.setTimeout(() => { showPreview(a, x, y).catch(() => {}); }, 320);
  };
  const onLinkOut = (e: React.PointerEvent) => {
    if ((e.target as HTMLElement).closest(".annotationLayer a")) { window.clearTimeout(hoverTimer.current); setPreview(null); }
  };

  const followLink = async ({ dest, pageNumber }: { dest?: any; pageNumber: number }) => {
    setPreview(null);
    const target = await locate(dest, pageNumber);
    if (onLink && await onLink(target)) return;
    (ref as any)?.current?.scrollToPage?.(target.page, undefined, target.y);
  };

  // A printed "[12]" (or "[3, 5-7]") that is not a link: the number nearest the click.
  // Adapted from a colleague's private project (used with permission).
  const citeAt = (clientX: number, clientY: number): number | null => {
    const doc: any = document;
    const r = doc.caretRangeFromPoint?.(clientX, clientY);
    const node = r?.startContainer, off = r?.startOffset ?? 0;
    if (!node || node.nodeType !== 3 || !(node.parentElement?.closest(".textLayer"))) return null;
    const line = node.parentElement!.closest("span")?.parentElement ?? node.parentElement!;
    const before = Array.from(line.childNodes).slice(0, Array.from(line.childNodes).indexOf(node.parentElement!.closest("span") ?? node.parentElement!));
    const prefix = before.map((n: any) => n.textContent || "").join("");
    const text = prefix + (node.textContent || "") ;
    const at = prefix.length + off;
    const groups = Array.from(text.matchAll(/\[([\d\s,;–—-]{1,40})\]/g));
    const g = groups.find((m) => m.index! <= at && at <= m.index! + m[0].length);
    if (!g) return null;
    const nums: { n: number; pos: number }[] = [];
    for (const m of g[1].matchAll(/(\d{1,4})(?:\s*[–—-]\s*(\d{1,4}))?/g)) {
      const a = +m[1], b = m[2] ? +m[2] : a, pos = g.index! + 1 + m.index!;
      for (let k = a; k <= Math.min(b, a + 50); k++) nums.push({ n: k, pos });
    }
    if (!nums.length) return null;
    return nums.reduce((best, c) => (Math.abs(c.pos - at) < Math.abs(best.pos - at) ? c : best)).n;
  };

  const handleMouseUp = (e: React.MouseEvent) => {
    if (captureMode) return;
    const cx = e.clientX, cy = e.clientY, target = e.target as HTMLElement;
    setTimeout(() => {
      const sel = window.getSelection();
      const text = sel?.toString().replace(/\s+/g, " ").trim() || "";
      if (!text && onCite && !target.closest("a")) {
        const n = citeAt(cx, cy);
        const pageEl = target.closest<HTMLElement>(".pdf-page");
        if (n && pageEl) { onCite({ number: n, page: +pageEl.dataset.page!, clientX: cx, clientY: cy }); return; }
      }
      if (!sel || !text || sel.rangeCount === 0) { onSelect(null); return; }
      const node = sel.anchorNode instanceof Element ? sel.anchorNode : sel.anchorNode?.parentElement;
      const pageEl = node?.closest<HTMLElement>(".pdf-page");
      if (!pageEl || !box.current?.contains(pageEl)) { onSelect(null); return; }
      onSelect({ text, page: +pageEl.dataset.page!, rect: sel.getRangeAt(0).getBoundingClientRect() });
    }, 10);
  };

  // An equation region rendered from the PDF itself (sharper than the page canvas at any zoom).
  const openEquation = async (n: number, eq: EqRegion, button: DOMRect) => {
    if (!pdfDoc.current || !onEquation) return;
    const page = await pdfDoc.current.getPage(n);
    const base = page.getViewport({ scale: 1 });
    const [x, y, w, h] = eq.rect;
    const vp = page.getViewport({ scale: Math.min(4, Math.max(2, 900 / (w * base.width))) });
    const c = document.createElement("canvas");
    c.width = Math.ceil(w * vp.width); c.height = Math.ceil(h * vp.height);
    await page.render({ canvasContext: c.getContext("2d")!, viewport: vp,
      transform: [1, 0, 0, 1, -x * vp.width, -y * vp.height] }).promise;
    onEquation({ image: c.toDataURL("image/png").split(",")[1], page: n, rect: button, frac: eq.rect,
      label: eq.number ? `(${eq.number})` : undefined });
  };

  // ---- paragraph translation (hover a paragraph, its translation shows beside it)
  // Boxes for visible pages are free (code); a page is translated only when the reader points at one of its
  // paragraphs, so turning the mode on and scrolling costs nothing.
  const [paraData, setParaData] = useState<Record<number, PageBlocks | null>>({});
  const [trState, setTrState] = useState<Record<number, "busy" | "failed">>({});
  const [para, setPara] = useState<{ n: number; i: number; k: number; rect: DOMRect } | null>(null);
  const hideTimer = useRef<number>();
  const fns = useRef({ getBlocks, translateBlocks });
  fns.current = { getBlocks, translateBlocks };
  const pageDone = useRef(onPageTranslated);
  pageDone.current = onPageTranslated;
  useEffect(() => {
    if (!paraMode) setPara(null);
    if (transMode === "off") return;
    for (const n of visible) {
      if (n in paraData || !fns.current.getBlocks) continue;
      setParaData((o) => ({ ...o, [n]: null }));
      fns.current.getBlocks(n).then((d) => setParaData((o) => ({ ...o, [n]: d })))
        .catch(() => setParaData((o) => { const c = { ...o }; delete c[n]; return c; }));
    }
  }, [transMode, visible]);
  // The translated-PDF view translates the page being read and the next one, once the reader has stayed on it a
  // moment (scrolling past pages costs nothing).
  useEffect(() => {
    if (!overlayMode) return;
    const timer = window.setTimeout(() => {
      for (const n of [cur, cur + 1]) {
        const d = dataRef.current.paraData[n];
        if (d && !d.items && !dataRef.current.trState[n]) translatePage(n);
      }
    }, 700);
    return () => window.clearTimeout(timer);
  }, [overlayMode, cur, paraData]);
  useEffect(() => { setParaData({}); setTrState({}); }, [url]);
  const trWhy = useRef<Record<number, string>>({});  // why a page failed, on its badge (the notice may be gone)
  const translatePage = useCallback((n: number, force = false) => {
    if (!fns.current.translateBlocks) return;
    setTrState((s) => ({ ...s, [n]: "busy" }));
    fns.current.translateBlocks(n, force)
      .then((d) => { setParaData((o) => ({ ...o, [n]: d })); setTrState((s) => { const c = { ...s }; delete c[n]; return c; }); pageDone.current?.(n); })
      // the reader shows why; no automatic retry (the page offers one). A cancelled request is not a failure.
      .catch((e) => {
        if (e?.name !== "AbortError") trWhy.current[n] = e?.message || String(e);
        setTrState((s) => { const c = { ...s }; if (e?.name === "AbortError") delete c[n]; else c[n] = "failed"; return c; });
      });
  }, []);
  const retryPage = useCallback((n: number) => translatePage(n), [translatePage]);
  // Choosing a translated view again gives its failed pages another try.
  useEffect(() => { setTrState((s) => Object.fromEntries(Object.entries(s).filter(([, v]) => v !== "failed"))); }, [transMode]);
  const dataRef = useRef({ paraData, trState });
  dataRef.current = { paraData, trState };
  const onParaMove = useCallback((n: number, i: number, pageEl: HTMLElement, k = 0) => {
    window.clearTimeout(hideTimer.current);
    if (i < 0) { hideTimer.current = window.setTimeout(() => setPara(null), 280); return; }
    const d = dataRef.current.paraData[n];
    if (d && !d.items && !dataRef.current.trState[n]) translatePage(n);
    setPara((h) => {
      if (h && h.n === n && h.i === i) return h;
      return { n, i, k, rect: pageEl.getBoundingClientRect() };
    });
  }, []);

  const hlByPage = useMemo(() => {
    const m = new Map<number, Highlight[]>();
    for (const h of highlights) m.set(h.page, [...(m.get(h.page) || []), h]);
    return m;
  }, [highlights]);
  const onAspect = useCallback((k: number, a: number) => setAspects((o) => (o[k] === a ? o : { ...o, [k]: a })), []);
  const eqRef = useRef(openEquation);
  eqRef.current = openEquation;
  const onEq = useCallback((n: number, eq: EqRegion, b: DOMRect) => { eqRef.current(n, eq, b).catch(() => {}); }, []);

  // region capture (figures / tables / equations)
  const pt = (e: React.MouseEvent) => ({ x: e.clientX, y: e.clientY });
  const finishCapture = () => {
    if (!drag) return;
    const x0 = Math.min(drag.x0, drag.x1), x1 = Math.max(drag.x0, drag.x1);
    const y0 = Math.min(drag.y0, drag.y1), y1 = Math.max(drag.y0, drag.y1);
    setDrag(null);
    if (x1 - x0 < 12 || y1 - y0 < 12) return;
    const pages = box.current!.querySelectorAll<HTMLElement>(".pdf-page");
    for (const p of Array.from(pages)) {
      const canvas = p.querySelector("canvas");
      if (!canvas) continue;
      const r = canvas.getBoundingClientRect();
      const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
      if (cx < r.left || cx > r.right || cy < r.top || cy > r.bottom) continue;
      const sx = canvas.width / r.width, sy = canvas.height / r.height;
      const left = Math.max(0, (x0 - r.left) * sx), top = Math.max(0, (y0 - r.top) * sy);
      const w = Math.min(canvas.width - left, (x1 - x0) * sx), h = Math.min(canvas.height - top, (y1 - y0) * sy);
      const out = document.createElement("canvas");
      out.width = Math.round(w); out.height = Math.round(h);
      out.getContext("2d")!.drawImage(canvas, left, top, w, h, 0, 0, out.width, out.height);
      const image = out.toDataURL("image/png").split(",")[1];
      const frac = [left / canvas.width, top / canvas.height, w / canvas.width, h / canvas.height];
      onCapture({ image, page: +p.dataset.page!, rect: new DOMRect(x0, y0, x1 - x0, y1 - y0), frac });
      break;
    }
    onCaptureEnd();
  };

  return (
    <div className="pdf-box" ref={box} onMouseUp={handleMouseUp}
      onClick={(e) => {
        const m = (e.target as HTMLElement).closest<HTMLElement>("mark.hl-tr, mark.hl-ex");
        if (m && onNote && !String(window.getSelection() || "").trim()) onNote(m.dataset.hl!, m.getBoundingClientRect());
      }}
      onPointerDownCapture={(e) => { pointer.current = { x: e.clientX, y: e.clientY }; }}
      onPointerOver={onLinkOver} onPointerOut={onLinkOut}>
      <Document file={shownFile} onLoadSuccess={(d) => { setLoadError(""); pdfDoc.current = d; setNum(d.numPages); onNumPages(d.numPages); setLoads((k) => k + 1); fileSettled(); }}
        onLoadError={(error) => { pdfDoc.current = null; setLoadError(pdfLoadMessage(error)); onNumPages(0); fileSettled(); }}
        onItemClick={followLink} externalLinkTarget="_blank" externalLinkRel="noopener noreferrer"
        loading={<div className="center-msg"><span className="spin" /> {t("pdf.loading")}</div>}
        error={<div className="center-msg err" role="alert">{loadError || t("pdf.loadError")}</div>}>
        <div className={"outline-panel" + (showOutline ? " open" : "")}>
          <div className="row between"><b>{t("pdf.outline")}</b><button className="link" onClick={onCloseOutline}>{t("common.close")}</button></div>
          {hasOutline === false && <p className="hint">{t("pdf.noOutline")}</p>}
          <Outline onItemClick={(a: any) => { followLink(a); }} onLoadSuccess={(o: any) => setHasOutline(!!o?.length)} />
        </div>
        {Array.from({ length: num }, (_, i) => i + 1).map((n) => (
          <PdfPage key={n} n={n} width={width} visible={visible.has(n)} aspect={aspects[n] || defAspect}
            highlights={hlByPage.get(n) || NO_HL} onAspect={onAspect}
            equations={captureMode ? undefined : equations?.[String(n)]}
            onEquation={onEquation ? onEq : undefined}
            blocks={paraMode ? paraData[n] : undefined} hoverBlock={para?.n === n ? para.i : undefined}
            onParaMove={paraMode ? onParaMove : undefined}
            busy={overlayMode && trState[n] === "busy"}
            onRetry={overlayMode && trState[n] === "failed" ? retryPage : undefined}
            failedWhy={overlayMode && trState[n] === "failed" ? trWhy.current[n] : undefined} />
        ))}
      </Document>
      {paraMode && para && (() => {
        const d = paraData[para.n], b = d?.blocks[para.i];
        if (d === undefined || (d && !b)) return null;
        // the hovered box together with the paragraph's other boxes in the same column (a wrapped title)
        const rs = b?.rects || (b ? [b.rect] : [[0, 0, 1, 0]]), hk = rs[para.k] || rs[0];
        const col = rs.filter(([bx, , bw]) => bx < hk[0] + hk[2] && hk[0] < bx + bw);
        const x = Math.min(...col.map((q) => q[0])), y = Math.min(...col.map((q) => q[1]));
        const w = Math.max(...col.map((q) => q[0] + q[2])) - x, h = Math.max(...col.map((q) => q[1] + q[3])) - y;
        const r = para.rect;
        const left = r.left + x * r.width, top = r.top + y * r.height, right = left + w * r.width, bottom = top + h * r.height;
        // Stay inside the PDF area: beside the paragraph when there is room, otherwise just below it.
        const B = box.current!.getBoundingClientRect();
        const W = Math.min(360, B.width - 24);
        const pos = B.right - right > W + 16 ? { left: right + 10, top: Math.max(B.top + 8, Math.min(top, B.bottom - 200)) }
          : { left: Math.max(B.left + 8, Math.min(left, B.right - W - 12)), top: Math.min(bottom + 8, B.bottom - 160) };
        const text = d && b ? d.items?.[b.id] : undefined;
        const st = trState[para.n];
        return (
          <div className="para-card" style={{ ...pos, width: W }}
            onPointerEnter={() => window.clearTimeout(hideTimer.current)}
            onPointerLeave={() => { hideTimer.current = window.setTimeout(() => setPara(null), 280); }}>
            {st === "failed" ? <p className="err">{t("reader.paraFailed")}</p>
              : !d || !d.items || st === "busy" ? <p className="muted"><span className="spin" /> {t("reader.paraLoading")}</p>
              : text ? <Markdown text={text} /> : <p className="muted">{t("reader.paraMissing")}</p>}
            <div className="row between">
              {d?.items && paraWho ? <div className="who">{paraWho(d)}</div> : <span />}
              {(st === "failed" || (d?.items && st !== "busy")) &&
                <button className="link" onClick={() => translatePage(para.n, true)}>{t("reader.paraRetry")}</button>}
            </div>
          </div>
        );
      })()}
      {preview && (
        <div className="link-preview" style={{ left: Math.max(8, Math.min(innerWidth - 470, preview.x - 40)),
          top: preview.y + 18 + 360 > innerHeight ? Math.max(8, preview.y - 380) : preview.y + 18 }}>
          {preview.img ? <img src={preview.img} alt={t("pdf.linkPreviewAlt")} /> : <p>{preview.text}</p>}
        </div>
      )}
      {captureMode && (
        <div className="capture-layer"
          onMouseDown={(e) => { const p = pt(e); setDrag({ x0: p.x, y0: p.y, x1: p.x, y1: p.y }); }}
          onMouseMove={(e) => drag && setDrag({ ...drag, x1: e.clientX, y1: e.clientY })}
          onMouseUp={finishCapture}>
          {drag && <div className="capture-rect" style={{
            left: Math.min(drag.x0, drag.x1), top: Math.min(drag.y0, drag.y1),
            width: Math.abs(drag.x1 - drag.x0), height: Math.abs(drag.y1 - drag.y0) }} />}
          {!drag && <div className="capture-hint">{t("pdf.captureHint")}</div>}
        </div>
      )}
    </div>
  );
});

export default PdfView;

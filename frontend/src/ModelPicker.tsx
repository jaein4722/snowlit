import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, Sparkles } from "lucide-react";
import { api, ModelList, ProviderStatus } from "./api";
import { typeLabel } from "./AISettings";
import { t } from "./i18n";

/** A connection and model asked for one paper ("ask again with ..."); model "" is the connection's own. */
export type Use = { connection: string; model: string };

// Readiness and model lists are asked again when settings change or a minute has passed (the server keeps model
// lists for a few minutes too), not on every opening of the menu.
const memo = new Map<string, { at: number; p: Promise<any> }>();
const once = <T,>(key: string, ask: () => Promise<T>): Promise<T> => {
  const hit = memo.get(key);
  if (hit && Date.now() - hit.at < 60_000) return hit.p;
  const p = ask();
  memo.set(key, { at: Date.now(), p });
  return p;
};
const readyFor = (providers: any) => once<Record<string, ProviderStatus>>("ready" + JSON.stringify(providers),
  () => api.providerStatus(providers).catch(() => ({})));
const listFor = (name: string, conf: any) => once<ModelList>("models" + name + JSON.stringify(conf),
  () => api.providerModels({ ...conf, _name: name })
    .catch((e) => ({ models: [], source: "none", error: e.message || String(e) } as ModelList)));
const SHORT = 10;  // a longer list (OpenRouter's hundreds) shows the models set in settings until a search
const modelName = (id: string) => (id === "@light" ? t("ai.lightModel") : id);

/** The answered-by line of an AI result. With `onPick` it is also the button that asks again with another of the
 * connections set up in AI settings, for this paper only (settings stay as they are). */
export function Who({ text, cfg, feature, onPick, current, onReset, title }: {
  text: string; cfg?: any; feature?: string; onPick?: (u: Use) => void; current?: Use | null; onReset?: () => void; title?: string;
}) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  if (!text) return null;
  if (!onPick || !cfg) return <div className="who"><Sparkles size={11} aria-hidden /> {text}</div>;
  return <div className="who">
    <button ref={btn} className="who-pick" aria-haspopup="menu" aria-expanded={open} title={title || t("reader.useAnother")}
      onClick={() => setOpen((o) => !o)}><Sparkles size={11} aria-hidden /> {text} <ChevronDown size={11} aria-hidden /></button>
    {open && <ModelMenu cfg={cfg} feature={feature || ""} anchor={btn.current} current={current}
      onPick={(u) => { setOpen(false); onPick(u); }} onReset={onReset && (() => { setOpen(false); onReset(); })} onClose={() => setOpen(false)} />}
  </div>;
}

function ModelMenu({ cfg, feature, anchor, current, onPick, onReset, onClose }: {
  cfg: any; feature: string; anchor: HTMLElement | null; current?: Use | null; onPick: (u: Use) => void; onReset?: () => void; onClose: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [got, setGot] = useState<Record<string, ModelList | undefined>>({});
  const [status, setStatus] = useState<Record<string, ProviderStatus> | null>(null);
  const [q, setQ] = useState("");
  const [pos, setPos] = useState<{ left: number; top?: number; bottom?: number }>({ left: -9999, top: 0 });
  // the feature's own connection first, then the others as they are listed in settings
  // only connections that can answer now (signed in, key present, program found), the feature's own first
  const mine = cfg?.features?.[feature];
  const all = useMemo(() => Object.keys(cfg?.providers || {}), [cfg]);
  const names = useMemo(() => !status ? [] : [...(mine && all.includes(mine) ? [mine] : []),
    ...all.filter((n) => n !== mine && status[n]?.ready)], [all, status, mine]);
  const hidden = status ? all.length - names.length : 0;
  useEffect(() => {
    let alive = true;
    readyFor(cfg.providers).then((st) => alive && setStatus(st));
    return () => { alive = false; };
  }, [cfg]);
  useEffect(() => {
    let alive = true;
    for (const n of names) listFor(n, cfg.providers[n]).then((l) => alive && setGot((g) => ({ ...g, [n]: l })));
    return () => { alive = false; };
  }, [names]);
  // the models settings already use on a connection (features' own models), kept in the short list
  const setUp = (n: string) => new Set(Object.entries(cfg?.feature_models || {})
    .filter(([f, o]: [string, any]) => cfg?.features?.[f] === n && o?.model).map(([, o]: [string, any]) => o.model as string));
  // below the line when there is room, else above it; kept inside the window
  useLayoutEffect(() => {
    if (!anchor) return;
    const r = anchor.getBoundingClientRect(), w = 320;
    const left = Math.max(8, Math.min(r.left, innerWidth - w - 8));
    setPos(innerHeight - r.bottom > 300 ? { left, top: r.bottom + 4 } : { left, bottom: innerHeight - r.top + 4 });
  }, [anchor]);
  useEffect(() => {
    const down = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node) && !anchor?.contains(e.target as Node)) onClose(); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    addEventListener("pointerdown", down, true); addEventListener("keydown", key, true);
    return () => { removeEventListener("pointerdown", down, true); removeEventListener("keydown", key, true); };
  }, [anchor, onClose]);
  useEffect(() => { box.current?.querySelector<HTMLElement>("input, button")?.focus(); }, []);

  const total = names.reduce((s, n) => s + (got[n]?.models.length || 0), 0);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = (s: string) => words.every((w) => s.toLowerCase().includes(w));
  const isCur = (u: Use) => !!current && current.connection === u.connection && current.model === u.model;
  const item = (u: Use, label: string, sub?: string) =>
    <button key={u.connection + "\u0000" + u.model} role="menuitem" className={"mm-item" + (isCur(u) ? " on" : "")} onClick={() => onPick(u)}>
      <span className="mm-check">{isCur(u) && <Check size={13} aria-hidden />}</span>
      <span className="mm-label">{label}</span>{sub && <small>{sub}</small>}</button>;

  return <div ref={box} className="model-menu" role="menu" style={{ left: pos.left, top: pos.top, bottom: pos.bottom }}>
    <div className="mm-head">{t("reader.useAnotherHead")}</div>
    {(total > 12 || names.some((n) => (got[n]?.models.length || 0) > SHORT)) && <input className="mm-filter" value={q} placeholder={t("reader.modelFilter")} aria-label={t("reader.modelFilter")}
      onChange={(e) => setQ(e.target.value)} />}
    {onReset && !q && <button role="menuitem" className="mm-item" onClick={onReset}>
      <span className="mm-check">{!current && <Check size={13} aria-hidden />}</span><span className="mm-label">{t("reader.useSettings")}</span></button>}
    {names.map((n) => {
      const p = cfg.providers[n], l = got[n];
      const own = p?.model ? modelName(p.model) : "";
      const rest = (l?.models || []).filter((m) => m.id !== p?.model);
      const used = setUp(n), long = rest.length > SHORT;
      const models = rest.filter((m) => words.length ? hit(n + " " + m.id + " " + (m.label || "")) : !long || used.has(m.id) || isCur({ connection: n, model: m.id }));
      const showOwn = !words.length || hit(n + " " + (own || "") + " " + typeLabel(p));
      if (words.length && !showOwn && !models.length) return null;
      return <div key={n} className="mm-group" role="group" aria-label={n}>
        <div className="mm-conn">{n} <small>{typeLabel(p)}</small></div>
        {showOwn && item({ connection: n, model: "" }, own || t("reader.connDefault"), own ? t("reader.connDefaultShort") : undefined)}
        {models.map((m) => item({ connection: n, model: m.id }, m.label || modelName(m.id),
          m.label && m.label.toLowerCase() !== m.id.toLowerCase() ? m.id : undefined))}
        {long && !words.length && <div className="mm-note">{t("reader.modelsMore", { n: rest.length - models.length })}</div>}
        {!l && <div className="mm-note"><span className="spin" /> {t("reader.modelsLoading")}</div>}
        {l?.error && <div className="mm-note" title={l.error}>{t("reader.modelsError")}</div>}
      </div>;
    })}
    {!status && <div className="mm-note"><span className="spin" /> {t("reader.modelsLoading")}</div>}
    {hidden > 0 && <div className="mm-note mm-foot">{t("reader.modelsHidden", { n: hidden })}</div>}
  </div>;
}

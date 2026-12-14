import { useEffect, useRef, useState } from "react";
import { t } from "./i18n";

// In-page replacements for window.prompt / confirm / alert. The desktop app's macOS webview (WKWebView via wry)
// shows none of those: prompt returns null and confirm false, so buttons that use them silently do nothing.
// Call ask() / confirmBox() / notify() anywhere; <DialogHost /> (mounted once in main.tsx) draws them.

type Body =
  | { kind: "ask"; message: string; value: string; done: (v: string | null) => void }
  | { kind: "confirm"; message: string; ok?: string; danger?: boolean; done: (v: boolean) => void }
  | { kind: "notify"; message: string; done: () => void }
  | { kind: "pick"; message: string; options: PickOption[]; done: (v: string | null) => void };
export type PickOption = { value: string; label: string; depth?: number };
type Req = Body & { id: number };

let show: ((r: Req) => void) | null = null;
const queue: Req[] = [];
let next = 0;
const open = (r: Body) => { const q: Req = { ...r, id: ++next }; if (show) show(q); else queue.push(q); };

/** A line of text, or null if cancelled. Empty or blank input counts as cancelled. */
export const ask = (message: string, value = "") =>
  new Promise<string | null>((done) => open({ kind: "ask", message, value, done }));

/** true when the user accepts. `ok` names the action ("Delete"); `danger` marks it as destructive. */
export const confirmBox = (message: string, opts: { ok?: string; danger?: boolean } = {}) =>
  new Promise<boolean>((done) => open({ kind: "confirm", message, ...opts, done }));

/** One of `options` (its value), or null if cancelled: e.g. a folder from the tree (depth indents it). */
export const pick = (message: string, options: PickOption[]) =>
  new Promise<string | null>((done) => open({ kind: "pick", message, options, done }));

export const notify = (message: string) => new Promise<void>((done) => open({ kind: "notify", message, done }));

export function DialogHost() {
  const [reqs, setReqs] = useState<Req[]>([]);
  useEffect(() => {
    show = (r) => setReqs((rs) => [...rs, r]);
    if (queue.length) setReqs(queue.splice(0));
    return () => { show = null; };
  }, []);
  const cur = reqs[0];
  if (!cur) return null;
  const close = () => setReqs((rs) => rs.slice(1));
  return <Dialog key={cur.id} req={cur} close={close} />;
}

function Dialog({ req, close }: { req: Req; close: () => void }) {
  const [value, setValue] = useState(req.kind === "ask" ? req.value : "");
  const input = useRef<HTMLInputElement>(null);
  const okBtn = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const first = list.current?.querySelector("button");
    if (input.current) { input.current.focus(); input.current.select(); } else if (first) first.focus(); else okBtn.current?.focus();
  }, []);
  const finish = (accept: boolean, chosen?: string) => {
    close();
    if (req.kind === "ask") req.done(accept && value.trim() ? value.trim() : null);
    else if (req.kind === "pick") req.done(accept && chosen ? chosen : null);
    else if (req.kind === "confirm") req.done(accept);
    else req.done();
  };
  return (
    <div className="modal-bg dialog-bg" onMouseDown={(e) => e.target === e.currentTarget && finish(false)}>
      <form className="modal dialog" role={req.kind === "notify" ? "alertdialog" : "dialog"} aria-modal="true"
        onSubmit={(e) => { e.preventDefault(); if (req.kind !== "pick") finish(true); }}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); finish(false); } }}>
        <p className="dialog-msg">{req.message}</p>
        {req.kind === "ask" && <input ref={input} value={value} onChange={(e) => setValue(e.target.value)} aria-label={req.message} />}
        {req.kind === "pick" && <div ref={list} className="dialog-pick" role="group" aria-label={req.message}
          onKeyDown={(e) => {  // arrow keys move between the choices
            if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
            e.preventDefault();
            const bs = Array.from(e.currentTarget.querySelectorAll("button"));
            const i = bs.indexOf(document.activeElement as HTMLButtonElement);
            bs[(i + (e.key === "ArrowDown" ? 1 : bs.length - 1)) % bs.length]?.focus();
          }}>
          {req.options.map((o) => <button key={o.value} type="button" className="ghost" style={{ paddingLeft: 10 + (o.depth || 0) * 14 }}
            onClick={() => finish(true, o.value)}>{o.label}</button>)}
        </div>}
        <div className="dialog-actions">
          {req.kind !== "notify" && <button type="button" className="ghost" onClick={() => finish(false)}>{t("common.cancel")}</button>}
          {req.kind !== "pick" && <button ref={okBtn} type="submit" className={req.kind === "confirm" && req.danger ? "danger" : ""}>
            {(req.kind === "confirm" && req.ok) || t("common.ok")}
          </button>}
        </div>
      </form>
    </div>
  );
}

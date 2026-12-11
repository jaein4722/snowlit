import { useEffect, useRef, useState } from "react";
import { api, ChatGPTAuth, conn, ProviderStatus } from "./api";
import { t, tn, type Key } from "./i18n";
import { ask, confirmBox, notify } from "./dialogs";

type P = Record<string, any>;

const FEATURES: [string, Key][] = [["summary", "ai.feature.summary"], ["explain", "ai.feature.explain"], ["translate", "ai.feature.translate"], ["chat", "ai.feature.chat"],
  ["highlights", "ai.feature.highlights"], ["equation", "ai.feature.equation"]];

/** What the "add connection" button offers. `name` is the suggested provider name. */
const CATALOG: { name: string; label: Key; desc: Key; make: () => P }[] = [
  { name: "codex", label: "ai.type.chatgpt", desc: "ai.catalog.chatgptDesc",
    make: () => ({ type: "chatgpt", model: "", effort: "medium" }) },
  { name: "claude", label: "ai.type.claudeCli", desc: "ai.catalog.claudeDesc",
    make: () => ({ type: "claude_cli", model: "", command: "claude", lean: true, extra_args: "" }) },
  { name: "anthropic", label: "ai.type.anthropic", desc: "ai.catalog.anthropicDesc",
    make: () => ({ type: "anthropic", model: "claude-sonnet-5-5", api_key: "env:ANTHROPIC_API_KEY", base_url: "https://api.anthropic.com" }) },
  { name: "openrouter", label: "ai.type.openrouter", desc: "ai.catalog.openrouterDesc",
    make: () => ({ type: "openai", model: "typesafe/jev-router", api_key: "env:OPENROUTER_API_KEY", base_url: "https://openrouter.ai/api/v1" }) },
  { name: "local", label: "ai.type.local", desc: "ai.catalog.localDesc",
    make: () => ({ type: "openai", model: "", api_key: "", base_url: "http://127.0.0.1:11434/v1" }) },
  { name: "openai", label: "ai.catalog.openai", desc: "ai.catalog.openaiDesc",
    make: () => ({ type: "openai", model: "", api_key: "env:OPENAI_API_KEY", base_url: "https://api.openai.com/v1" }) },
  { name: "custom", label: "ai.type.custom", desc: "ai.catalog.customDesc",
    make: () => ({ type: "custom_cli", model: "", command: "" }) },
];

// Reasoning effort is a Responses API request field; which values a model accepts varies.
// "" = the model's default; the others are shown as-is.
const EFFORTS = ["", "low", "medium", "high", "xhigh"];

const PRESETS: Record<string, { label: Key; patch: P; note?: Key }[]> = {
  chatgpt: [
    { label: "ai.preset.fast", patch: { effort: "low" }, note: "ai.preset.fastNote" },
    { label: "ai.preset.default", patch: { effort: "medium" } },
    { label: "ai.preset.deep", patch: { effort: "high" }, note: "ai.preset.deepNote" },
  ],
  claude_cli: [
    { label: "ai.preset.lean", patch: { lean: true }, note: "ai.preset.leanNote" },
    { label: "ai.preset.agent", patch: { lean: false } },
  ],
};

export function typeLabel(p: P): string {
  const base = String(p?.base_url || "");
  switch (p?.type) {
    case "chatgpt": return t("ai.type.chatgpt");
    case "claude_cli": return t("ai.type.claudeCli");
    case "custom_cli": return t("ai.type.custom");
    case "anthropic": return t("ai.type.anthropic");
    case "openai":
      if (base.includes("openrouter.ai")) return t("ai.type.openrouter");
      if (/\/\/(localhost|127\.0\.0\.1|\[::1\])/.test(base)) return t("ai.type.local");
      return t("ai.type.openaiCompat");
    default: return String(p?.type || "?");
  }
}

const isLocalPage = () => {
  const host = conn.server ? new URL(conn.server, location.href).hostname : location.hostname;
  return ["localhost", "127.0.0.1", "[::1]", "::1"].includes(host);
};

// ------------------------------------------------------------ ChatGPT account
function ChatGPTAccount({ onChange }: { onChange: (a: ChatGPTAuth) => void }) {
  const [a, setA] = useState<ChatGPTAuth | null>(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const [paste, setPaste] = useState("");
  const [busy, setBusy] = useState(false);
  const poll = useRef<number>();
  const update = (x: ChatGPTAuth) => { setA(x); onChange(x); };
  const refresh = () => api.chatgpt().then(update).catch((e) => setErr(e.message));
  useEffect(() => { refresh(); }, []);
  const waiting = !!a?.pending && !a.pending.error;
  useEffect(() => {
    window.clearInterval(poll.current);
    if (waiting) poll.current = window.setInterval(refresh, 1500);
    return () => window.clearInterval(poll.current);
  }, [waiting]);

  const run = async (f: () => Promise<ChatGPTAuth>) => {
    setErr(""); setNote(""); setBusy(true);
    try { const r = await f(); update(r); return r; } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const login = async (opts: { new_account?: boolean; consent?: boolean } = {}) => {
    setErr(""); setNote("");
    const w = window.open("", "_blank"); // open now, inside the click, so popup blockers allow it
    try {
      const r = await api.chatgptLogin(opts);
      update(r);
      if (w) w.location.href = r.auth_url; else window.open(r.auth_url, "_blank");
    } catch (e: any) { w?.close(); setErr(e.message); }
  };
  const logout = async () => {
    const r = await run(api.chatgptLogout);
    if (r && r.revoked === false) setNote(t("ai.acct.logoutUnconfirmed"));
  };

  if (!a) return <div className="ai-acct muted">{err || t("ai.acct.checking")}</div>;
  const pe = a.pending;
  const manage = <a href={a.usage_url} target="_blank" rel="noreferrer">{t("ai.acct.manageUsage")}</a>;
  return (
    <div className="ai-acct">
      <div className="row between wrap">
        <div className="row">
          <span className={"sdot " + (a.logged_in ? "on" : a.signed_in ? "off" : "")} />
          <div>
            <b>{t("ai.acct.title")}</b>
            <div className="muted">{a.logged_in
              ? tn("ai.acct.using", { email: a.email || t("ai.acct.loggedIn"), manage })
              : a.signed_in
                ? t("ai.acct.noConsent", { email: a.email })
                : t("ai.acct.intro")}</div>
          </div>
        </div>
        <div className="row">
          {waiting
            ? <button className="ghost" disabled={busy} onClick={() => run(api.chatgptCancel)}>{t("common.cancel")}</button>
            : a.logged_in
              ? <button className="ghost" disabled={busy} onClick={logout}>{t("ai.acct.logout")}</button>
              : a.signed_in
                ? <><button disabled={busy} onClick={() => login({ consent: true })}>{t("ai.acct.reconsent")}</button>
                  <button className="link" disabled={busy} onClick={logout}>{t("ai.acct.logout")}</button></>
                : <button className="chatgpt" disabled={busy} onClick={() => login()}>{t("ai.acct.login")}</button>}
        </div>
      </div>
      {a.welcome && <div className="notice">
        <b>{t("ai.acct.welcomeTitle")}</b> {tn("ai.acct.welcomeBody", { manage })}{" "}
        <button className="link" onClick={() => run(api.chatgptAck)}>{t("common.ok")}</button></div>}
      {waiting && pe && <div className="ai-acct-step">
        <div>{t("ai.acct.waiting")}{" "}
          {pe.auth_url && <a href={pe.auth_url} target="_blank" rel="noreferrer">{t("ai.acct.tabLink")}</a>}</div>
        <small className="muted">{isLocalPage()
          ? t("ai.acct.pasteLocal")
          : t("ai.acct.pasteRemote")}</small>
        <div className="row"><input className="grow" placeholder="http://127.0.0.1:1455/auth/callback?code=…" value={paste} onChange={(e) => setPaste(e.target.value)} />
          <button className="ghost" disabled={!paste.trim() || busy} onClick={async () => { if (await run(() => api.chatgptComplete(paste.trim()))) setPaste(""); }}>{t("ai.acct.complete")}</button></div>
      </div>}
      {pe?.error && <div className="notice warn">{t("ai.acct.loginFailed", { error: pe.error })}</div>}
      {err && <div className="notice warn">{err}</div>}
      {note && <div className="notice soft">{note}</div>}
      {!waiting && (a.logged_in || a.registered) && <div className="row end">
        <button className="link" disabled={busy} onClick={() => login({ new_account: true })}>{t("ai.acct.otherAccount")}</button></div>}
    </div>
  );
}

// ------------------------------------------------------------ one provider
function ProviderRow({ name, p, status, open, toggle, set, remove, rename }: {
  name: string; p: P; status?: ProviderStatus; open: boolean; toggle: () => void;
  set: (k: string, v: any) => void; remove: () => void; rename: () => void;
}) {
  const cli = String(p.type || "").endsWith("_cli");
  const [cmd, setCmd] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const timer = useRef<number>();
  useEffect(() => {
    if (!cli || !open) { setCmd(null); return; }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      api.previewCommand(p).then((r) => setCmd(r.command)).catch((e) => setCmd("⚠ " + e.message));
    }, 250);
  }, [JSON.stringify(p), open]);
  const runTest = async () => {
    setTest({ ok: true, text: t("ai.testing") });
    try {
      const r = await api.testProvider({ ...p, _name: name });
      setTest(r.ok
        ? { ok: true, text: t("ai.testOk", { reply: r.reply ?? "", first: r.first_token_seconds ?? "-", total: r.seconds }) }
        : { ok: false, text: t("ai.testFail", { seconds: r.seconds, error: r.error ?? "" }) });
    } catch (e: any) { setTest({ ok: false, text: t("ai.testError", { message: e.message }) }); }
  };
  const model = p.type === "chatgpt" && p.model === "@light" ? t("ai.lightModel")
    : p.model || (p.type === "chatgpt" ? t("ai.accountDefaultModel") : cli ? t("ai.cliDefault") : "");
  const effort = p.type === "chatgpt" && p.effort ? ` · ${p.effort}` : "";

  return (
    <div className={"ai-row" + (open ? " open" : "")}>
      <div className="ai-row-head" onClick={toggle}>
        <span className={"sdot " + (status?.ready ? "on" : status ? "off" : "")} title={status?.note} />
        <b>{name}</b>
        <span className="muted">{typeLabel(p)}</span>
        <span className="ai-row-model">{model}{effort}</span>
        <span className="grow" />
        {status && !status.ready && <span className="badge warn">{status.note}</span>}
        <button className="link" onClick={(e) => { e.stopPropagation(); runTest(); }}>{t("ai.test")}</button>
        <span className="chev">{open ? "▴" : "▾"}</span>
      </div>
      {test && <div className={"testres " + (test.ok ? "" : "danger")}>{test.text}</div>}
      {open && <div className="ai-row-body">
        {PRESETS[p.type] && <div className="presets"><small className="muted">{t("ai.presets")}</small>
          {PRESETS[p.type].map((x) => <button key={x.label} className="ghost" title={x.note && t(x.note)}
            onClick={() => Object.entries(x.patch).forEach(([k, v]) => set(k, v))}>{t(x.label)}</button>)}
        </div>}
        <div className="grid2">
          {p.type === "chatgpt" ? <>
            <label>{t("common.model")} <small>{t("ai.chatgptModelHint")}</small>
              <input list="chatgpt-models" value={p.model || ""} placeholder={t("ai.chatgptModelPlaceholder")} onChange={(e) => set("model", e.target.value)} /></label>
            <label>{t("ai.effort")}<select value={p.effort || ""} onChange={(e) => set("effort", e.target.value)}>
              {EFFORTS.map((v) => <option key={v} value={v}>{v || t("ai.effortDefault")}</option>)}</select></label>
          </> : <>
            <label>{t("common.model")} <small>{p.type === "custom_cli" ? t("ai.modelHintCustom") : cli ? t("ai.modelHintCli") : ""}</small>
              <input value={p.model || ""} onChange={(e) => set("model", e.target.value)} /></label>
            {p.type === "custom_cli" ? <span /> : cli
              ? <label>{t("ai.executable")}<input value={p.command || ""} onChange={(e) => set("command", e.target.value)} /></label>
              : <label>Base URL<input value={p.base_url || ""} onChange={(e) => set("base_url", e.target.value)} /></label>}
          </>}
          {p.type === "custom_cli" && <label style={{ gridColumn: "1 / -1" }}>{t("ai.command")} <small>{tn("ai.commandHint", { example: <code>ollama run {"{model}"}</code> })}</small>
            <input value={p.command || ""} onChange={(e) => set("command", e.target.value)} /></label>}
          {(p.type === "anthropic" || p.type === "openai") &&
            <label style={{ gridColumn: "1 / -1" }}>{t("ai.apiKey")} <small>{tn(p.type === "openai" ? "ai.apiKeyHintOpenai" : "ai.apiKeyHint", { env: <code>{t("ai.envName")}</code> })}</small>
              <input value={p.api_key || ""} onChange={(e) => set("api_key", e.target.value)} type="password" /></label>}
          {p.type === "claude_cli" && <>
            <label className="check" style={{ gridColumn: "1 / -1" }}><input type="checkbox" checked={!!p.lean} onChange={(e) => set("lean", e.target.checked)} /> {t("ai.lean")}</label>
            <label style={{ gridColumn: "1 / -1" }}>{t("ai.extraArgs")} <small>{t("ai.extraArgsHint")}</small>
              <input value={p.extra_args || ""} onChange={(e) => set("extra_args", e.target.value)} placeholder={t("ai.none")} /></label>
          </>}
        </div>
        {cmd && <><small className="muted">{t("ai.commandPreview")}</small><pre className="cmdpreview">{cmd}</pre></>}
        <div className="row end">
          <button className="link" onClick={rename}>{t("ai.rename")}</button>
          <button className="link danger" onClick={remove}>{t("common.delete")}</button>
        </div>
      </div>}
    </div>
  );
}

// ------------------------------------------------------------ section
export default function AISettings({ s, setS }: { s: any; setS: (f: (old: any) => any) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState<Record<string, ProviderStatus>>({});
  const [authTick, setAuthTick] = useState(0);
  const lastLogin = useRef<boolean | null>(null);
  const names = Object.keys(s.providers);
  const timer = useRef<number>();

  useEffect(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      api.providerStatus(s.providers).then(setStatus).catch(() => setStatus({}));
    }, 300);
  }, [JSON.stringify(s.providers), authTick]);

  const [models, setModels] = useState<{ slug: string; display_name: string }[]>([]);
  const onAuth = (a: ChatGPTAuth) => {
    if (lastLogin.current !== a.logged_in) {
      lastLogin.current = a.logged_in; setAuthTick((n) => n + 1);
      if (a.logged_in) api.chatgptModels().then(setModels).catch(() => setModels([])); else setModels([]);
    }
  };

  const update = (f: (n: any) => void) => setS((old: any) => { const n = structuredClone(old); f(n); return n; });
  const setField = (name: string, k: string, v: any) => update((n) => { n.providers[name][k] = v; });
  const used = (n: any, name: string) => [
    ...FEATURES.filter(([k]) => n.features[k] === name).map(([, l]) => t(l)),
    ...(n.jev?.enabled && n.jev?.route_chat ? (["light", "strong"] as const).filter((k) => n.jev[k] === name).map((k) => t(k === "light" ? "ai.jevLight" : "ai.jevStrong")) : []),
  ];

  const remove = async (name: string) => {
    const u = used(s, name);
    if (u.length && !(await confirmBox(t("ai.removeConfirm", { name, features: u.join(", ") }), { ok: t("common.delete"), danger: true }))) return;
    update((n) => { delete n.providers[name]; });
  };
  const rename = async (name: string) => {
    const to = await ask(t("ai.newName"), name);
    if (!to || to === name) return;
    if (s.providers[to]) { await notify(t("ai.nameExists", { name: to })); return; }
    update((n) => {
      n.providers = Object.fromEntries(Object.entries(n.providers).map(([k, v]) => [k === name ? to : k, v]));
      for (const [k] of FEATURES) if (n.features[k] === name) n.features[k] = to;
      for (const k of ["light", "strong"]) if (n.jev?.[k] === name) n.jev[k] = to;
    });
    setOpen(to);
  };
  const add = (c: typeof CATALOG[number]) => {
    let name = c.name, i = 2;
    while (s.providers[name]) name = `${c.name}-${i++}`;
    update((n) => { n.providers[name] = c.make(); });
    setAdding(false); setOpen(name);
  };
  const opt = (n: string) => <option key={n} value={n}>{n} · {typeLabel(s.providers[n])}</option>;

  return <>
    <h3>{t("ai.title")}</h3>
    <ChatGPTAccount onChange={onAuth} />
    <datalist id="chatgpt-models"><option value="@light">{t("ai.lightModel")}</option>
        {models.map((m) => <option key={m.slug} value={m.slug}>{m.display_name}</option>)}</datalist>
    <div className="ai-list">
      {names.map((n) => <ProviderRow key={n} name={n} p={s.providers[n]} status={status[n]} open={open === n}
        toggle={() => setOpen(open === n ? null : n)} set={(k, v) => setField(n, k, v)}
        remove={() => remove(n)} rename={() => rename(n)} />)}
    </div>
    {adding
      ? <div className="ai-kinds">
        {CATALOG.map((c) => <button key={c.label} className="ai-kind" onClick={() => add(c)}><b>{t(c.label)}</b><small>{t(c.desc)}</small></button>)}
        <button className="ai-kind cancel" onClick={() => setAdding(false)}>{t("common.cancel")}</button>
      </div>
      : <button className="ghost" onClick={() => setAdding(true)}>{t("ai.addConnection")}</button>}
    <p className="hint">{tn("ai.hint", { test: <b>{t("ai.test")}</b> })}</p>

    <h3>{t("ai.featuresTitle")}</h3>
    <div className="grid2">
      {FEATURES.map(([k, l]) => (
        <label key={k}>{t(l)}
          <select value={s.features[k]} onChange={(e) => update((n) => { n.features[k] = e.target.value; })}>
            {!names.includes(s.features[k]) && <option value={s.features[k]}>{t("ai.missingProvider", { name: s.features[k] ?? "" })}</option>}
            {names.map(opt)}
          </select></label>
      ))}
    </div>
  </>;
}

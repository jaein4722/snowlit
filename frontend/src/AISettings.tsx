import { useEffect, useRef, useState } from "react";
import { api, AICatalog, ChatGPTAuth, CliInfo, conn, ModelList, ProviderStatus, type Usage, type UsageSum } from "./api";
import { t, tn, type Key } from "./i18n";
import { ask, confirmBox, notify } from "./dialogs";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Fold, Row, RowStatus, Seg } from "./settings/ui";
import { decisionUse } from "./decisions";

type P = Record<string, any>;

const FEATURES: [string, Key][] = [["summary", "ai.feature.summary"], ["explain", "ai.feature.explain"], ["translate", "ai.feature.translate"], ["chat", "ai.feature.chat"],
  ["highlights", "ai.feature.highlights"], ["equation", "ai.feature.equation"]];

/** Labels of the templates "add connection" offers (the templates themselves come from the server's catalog). */
const TEMPLATE_TEXT: Record<string, [Key, Key]> = {
  codex: ["ai.type.chatgpt", "ai.catalog.chatgptDesc"], claude: ["ai.type.claudeCli", "ai.catalog.claudeDesc"],
  anthropic: ["ai.type.anthropic", "ai.catalog.anthropicDesc"], openrouter: ["ai.type.openrouter", "ai.catalog.openrouterDesc"],
  local: ["ai.type.local", "ai.catalog.localDesc"], openai: ["ai.catalog.openai", "ai.catalog.openaiDesc"],
  custom: ["ai.type.custom", "ai.catalog.customDesc"],
};

/** The kind decides which models a connection lists. Address, key and command count when the user leaves the
 *  field (fieldsDone), never while typing: a saved key must not go to a half-typed address. */
const listKey = (p: P) => JSON.stringify([p?.type]);

/** Effort levels for a model of a connection: the model's own when the list knows it, else the kind's. */
function effortsFor(cat: AICatalog | null, p: P, list: ModelList | undefined, model: string): { levels: string[]; known: boolean } {
  const m = list?.models.find((x) => x.id === model);
  if (m) return { levels: m.efforts, known: true };
  return { levels: cat?.kinds[p?.type]?.efforts || [], known: false };
}

const modelText = (p: P, model?: string) => {
  const m = model ?? p?.model;
  if (m === "@light") return t("ai.lightModel");
  return m || (p?.type === "chatgpt" ? t("ai.accountDefaultModel") : String(p?.type || "").endsWith("_cli") ? t("ai.cliDefault") : "");
};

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
function ChatGPTAccount({ onChange, inCard }: { onChange: (a: ChatGPTAuth) => void; inCard?: boolean }) {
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
          {!inCard && <span className={"sdot " + (a.logged_in ? "on" : a.signed_in ? "off" : "")} />}
          <div>
            {!inCard && <b>{t("ai.acct.title")}</b>}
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
function ProviderRow({ name, p, status, open, toggle, set, remove, rename, cat, list, fieldsDone }: {
  name: string; p: P; status?: ProviderStatus; open: boolean; toggle: () => void;
  set: (k: string, v: any) => void; remove: () => void; rename: () => void; cat: AICatalog | null; list?: ModelList;
  fieldsDone: () => void;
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
  const hasEffort = !!cat?.kinds[p.type]?.effort;
  const effort = hasEffort && p.effort ? ` · ${p.effort}` : "";
  const ef = effortsFor(cat, p, list, p.model || "");
  const models = <datalist id={"models-" + name}>
    {(list?.models || []).map((m) => <option key={m.id} value={m.id}>{m.id === "@light" ? t("ai.lightModel") : m.label}</option>)}</datalist>;
  const modelHint = p.type === "chatgpt" ? t("ai.chatgptModelHint") : p.type === "custom_cli" ? t("ai.modelHintCustom") : cli ? t("ai.modelHintCli") : "";

  return (
    <div className={"ai-row" + (open ? " open" : "")} data-row={"conn-" + name}>
      <div className="ai-row-head" onClick={(e) => { if (e.target === e.currentTarget) toggle(); }}>
        <button type="button" className="ai-row-toggle" aria-expanded={open} onClick={toggle}>
          <span className={"sdot " + (status?.ready ? "on" : status ? "off" : "")} title={status?.note} />
          <b>{name}</b>
          <span className="muted">{typeLabel(p)}</span>
          <span className="ai-row-model">{modelText(p)}{effort}</span>
          {status && !status.ready && <span className="badge warn">{status.note}</span>}
          <span className="chev" aria-hidden>{open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}</span>
        </button>
        <RowStatus id={"conn-" + name} />
        <button type="button" className="link" onClick={runTest} aria-label={t("ai.testName", { name })}>{t("ai.test")}</button>
      </div>
      {test && <div className={"testres " + (test.ok ? "" : "danger")}>{test.text}</div>}
      {open && <div className="ai-row-body">
        {PRESETS[p.type] && <div className="presets"><small className="muted">{t("ai.presets")}</small>
          {PRESETS[p.type].map((x) => <button key={x.label} className="ghost" title={x.note && t(x.note)}
            onClick={() => Object.entries(x.patch).forEach(([k, v]) => set(k, v))}>{t(x.label)}</button>)}
        </div>}
        {models}
        <div className="grid2">
          <label>{t("common.model")} <small>{modelHint}</small>
            <input list={"models-" + name} value={p.model || ""} placeholder={p.type === "chatgpt" ? t("ai.chatgptModelPlaceholder") : ""}
              onChange={(e) => set("model", e.target.value)} /></label>
          {hasEffort
            ? <label>{t("ai.effort")}<select value={p.effort || ""} onChange={(e) => set("effort", e.target.value)}>
              <option value="">{t("ai.effortDefault")}</option>
              {[...new Set([...ef.levels, ...(p.effort ? [p.effort] : [])])].map((v) => <option key={v} value={v}>{v}</option>)}</select></label>
            : p.type === "custom_cli" ? <span /> : cli
              ? <label>{t("ai.executable")}<input value={p.command || ""} onChange={(e) => set("command", e.target.value)} onBlur={fieldsDone} /></label>
              : <label>{t("ai.baseUrl")}<input value={p.base_url || ""} onChange={(e) => set("base_url", e.target.value)} onBlur={fieldsDone} /></label>}
          {hasEffort && cli && <label style={{ gridColumn: "1 / -1" }}>{t("ai.executable")} <small>{t("ai.executableHint")}</small>
            <input value={p.command || ""} onChange={(e) => set("command", e.target.value)} onBlur={fieldsDone} /></label>}
          {hasEffort && p.type === "anthropic" && <label style={{ gridColumn: "1 / -1" }}>{t("ai.baseUrl")}<input value={p.base_url || ""} onChange={(e) => set("base_url", e.target.value)} onBlur={fieldsDone} /></label>}
          {p.type === "custom_cli" && <label style={{ gridColumn: "1 / -1" }}>{t("ai.command")} <small>{tn("ai.commandHint", { example: <code>ollama run {"{model}"}</code> })}</small>
            <input value={p.command || ""} onChange={(e) => set("command", e.target.value)} onBlur={fieldsDone} /></label>}
          {(p.type === "anthropic" || p.type === "openai") &&
            <label style={{ gridColumn: "1 / -1" }}>{t("ai.apiKey")} <small>{tn(p.type === "openai" ? "ai.apiKeyHintOpenai" : "ai.apiKeyHint", { env: <code>{t("ai.envName")}</code> })}</small>
              <input value={p.api_key || ""} onChange={(e) => set("api_key", e.target.value)} onBlur={fieldsDone} type="password" /></label>}
          {p.type === "claude_cli" && <>
            <label className="check" style={{ gridColumn: "1 / -1" }}><input type="checkbox" checked={!!p.lean} onChange={(e) => set("lean", e.target.checked)} /> {t("ai.lean")}</label>
            <label style={{ gridColumn: "1 / -1" }}>{t("ai.extraArgs")} <small>{t("ai.extraArgsHint")}</small>
              <input value={p.extra_args || ""} onChange={(e) => set("extra_args", e.target.value)} placeholder={t("ai.none")} /></label>
          </>}
        </div>
        {hasEffort && p.effort && ef.known && !ef.levels.includes(p.effort) &&
          <div className="notice warn">{t("ai.effortUnlisted", { model: modelText(p), effort: p.effort })}</div>}
        {p.type === "claude_cli" && /(^|\s)--(model|effort)(\s|=|$)/.test(p.extra_args || "") &&
          <div className="notice warn">{t("ai.extraArgsOverlap")}</div>}
        {list?.error && <small className="muted">{t("ai.models.loadFailed", { error: list.error })}</small>}
        {cmd && <><small className="muted">{t("ai.commandPreview")}</small><pre className="cmdpreview">{cmd}</pre></>}
        <div className="row end">
          <button className="link" onClick={rename}>{t("ai.rename")}</button>
          <button className="link danger" onClick={remove}>{t("common.delete")}</button>
        </div>
      </div>}
    </div>
  );
}

// ------------------------------------------------------------ providers: one card per kind
/** The latest models a connection lists, as the provider gave them (asked again by "refresh"). */
function ModelChips({ list, refresh }: { list?: ModelList; refresh: () => void }) {
  const [all, setAll] = useState(false);
  const [q, setQ] = useState("");
  if (!list) return <div className="prov-models muted"><span className="spin" /> {t("ai.prov.modelsLoading")}</div>;
  const name = (m: ModelList["models"][number]) => m.id === "@light" ? t("ai.lightModel") : m.label || m.id;
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = list.models.filter((m) => words.every((w) => (m.id + " " + m.label).toLowerCase().includes(w)));
  const head = all ? shown : shown.slice(0, 8);
  return <div className="prov-models">
    <div className="row between"><small className="muted">{list.error
      ? t("ai.prov.modelsSeed", { n: list.models.length })
      : t(list.source === "api" || list.source === "discovered" ? "ai.prov.modelsLatest" : "ai.prov.modelsKnown", { n: list.models.length })}</small>
      <button className="link" onClick={refresh}>{t("ai.prov.refresh")}</button></div>
    {list.error && <small className="muted" title={list.error}>{t("ai.models.loadFailed", { error: list.error })}</small>}
    {all && list.models.length > 20 && <input className="prov-filter" value={q} placeholder={t("ai.prov.filter")} aria-label={t("ai.prov.filter")} onChange={(e) => setQ(e.target.value)} />}
    <div className="chips">{head.map((m) => <span key={m.id} className="chip" title={m.id}>{name(m)}</span>)}
      {!all && shown.length > head.length && <button className="link" onClick={() => setAll(true)}>{t("ai.prov.more", { n: shown.length - head.length })}</button>}
      {all && list.models.length > 8 && <button className="link" onClick={() => { setAll(false); setQ(""); }}>{t("ai.prov.less")}</button>}</div>
  </div>;
}

/** Which connection a provider card stands for: the one with the template's name, else the first other one of
 *  the same kind and address not taken by another card (a renamed or copied connection). */
function cardConnections(s: any, templates: AICatalog["templates"]): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = {}, taken = new Set<string>();
  const same = (p: P, c: P) => p?.type === c.type && (c.type !== "openai" || String(p.base_url || "").replace(/\/+$/, "") === String(c.base_url || "").replace(/\/+$/, ""))
    && !(c.type === "chatgpt" && p.model === "@light");
  for (const tpl of templates) if (s.providers[tpl.name] && same(s.providers[tpl.name], tpl.conf)) { out[tpl.name] = tpl.name; taken.add(tpl.name); }
  for (const tpl of templates) {
    if (out[tpl.name] || tpl.conf.type === "custom_cli") continue;
    const n = Object.keys(s.providers).find((k) => !taken.has(k) && same(s.providers[k], tpl.conf));
    if (n) { out[tpl.name] = n; taken.add(n); }
  }
  return out;
}

function ProviderCard({ tpl, name, p, status, list, cat, add, set, fieldsDone, refresh, onAuth }: {
  tpl: AICatalog["templates"][number]; name?: string; p?: P; status?: ProviderStatus; list?: ModelList; cat: AICatalog | null;
  add: () => void; set: (k: string, v: any) => void; fieldsDone: () => void; refresh: () => void; onAuth: (a: ChatGPTAuth) => void;
}) {
  const kind = tpl.conf.type, ready = !!status?.ready;
  const [label, desc] = TEMPLATE_TEXT[tpl.name] || ["ai.type.custom", "ai.catalog.customDesc"];
  const install = kind === "claude_cli" ? cat?.kinds[kind]?.cli?.install_url : "";
  const keyed = kind === "anthropic" || (kind === "openai" && tpl.name !== "local");
  // a key field only once asked for, or when a key (not just the default env: name) is there
  const [keyOpen, setKeyOpen] = useState(() => !!p?.api_key && !String(p.api_key).startsWith("env:"));
  return <div className={"prov-card" + (p ? "" : " absent")} data-row={"prov-" + tpl.name}>
    <div className="prov-head">
      <span className={"sdot " + (ready ? "on" : p && status ? "off" : "")} title={status?.note} />
      <div className="prov-title"><b>{t(label)}</b>{name && name !== tpl.name && <code className="muted">{name}</code>}
        <small className="muted">{t(desc)}</small></div>
      {p ? (ready ? <span className="badge ok">{t("ai.prov.ready")}</span> : status && kind !== "chatgpt" && !(keyed && !keyOpen) && <span className="badge">{status.note}</span>)
        : <button className="ghost" onClick={add}>{t("ai.prov.add")}</button>}
    </div>
    {p && <div className="prov-body">
      {kind === "chatgpt" && <ChatGPTAccount onChange={onAuth} inCard />}
      {install && !ready && <a href={install} target="_blank" rel="noreferrer">{t("ai.prov.install")}</a>}
      {keyed && !ready && !keyOpen && <div><button className="ghost" onClick={() => setKeyOpen(true)}>{t("ai.prov.enterKey")}</button></div>}
      {keyed && (ready || keyOpen) &&
        <label>{t("ai.apiKey")} <small>{tn("ai.apiKeyHint", { env: <code>{t("ai.envName")}</code> })}</small>
          <input value={p.api_key || ""} onChange={(e) => set("api_key", e.target.value)} onBlur={fieldsDone} type="password" autoComplete="off" autoFocus={!ready} /></label>}
      {tpl.name === "local" && <label>{t("ai.baseUrl")}<input value={p.base_url || ""} onChange={(e) => set("base_url", e.target.value)} onBlur={fieldsDone} /></label>}
      {kind === "custom_cli" && <label>{t("ai.command")} <small>{tn("ai.commandHint", { example: <code>ollama run {"{model}"}</code> })}</small>
        <input value={p.command || ""} onChange={(e) => set("command", e.target.value)} onBlur={fieldsDone} /></label>}
      {ready && <ModelChips list={list} refresh={refresh} />}
    </div>}
  </div>;
}

// ------------------------------------------------------------ command-line programs on this computer
function Programs({ providers, cat }: { providers: P; cat: AICatalog | null }) {
  const [clis, setClis] = useState<CliInfo[] | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const check = () => {
    setBusy(true); setErr("");
    api.aiClis(providers).then(setClis).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  };
  useEffect(check, []); // on opening Settings and on "check again" only: no polling
  const label = (c: CliInfo) => typeLabel({ type: c.kind });
  const found: Record<string, Key> = { path: "ai.cli.foundPath", folder: "ai.cli.foundFolder", typed: "ai.cli.foundTyped" };
  const signed = (c: CliInfo) => t(c.signed_in === true ? "ai.cli.signedIn" : c.signed_in === false ? "ai.cli.signedOut" : "ai.cli.signInUnknown");
  const installed = (clis || []).filter((c) => c.installed), missing = (clis || []).filter((c) => !c.installed);
  if (!cat) return null;
  return <div className="ai-clis">
    <div className="row between"><b>{t("ai.cli.title")}</b>
      <button className="link" disabled={busy} onClick={check}>{busy ? t("ai.cli.checking") : t("ai.cli.refresh")}</button></div>
    {err && <div className="notice warn">{err}</div>}
    {clis && <>
      {installed.length > 0 && <div><small className="muted">{t("ai.cli.installed")}</small>
        {installed.map((c) => <div key={c.kind} className="row ai-cli">
          <span className={"sdot " + (c.signed_in === false ? "off" : "on")} />
          <span>{label(c)}</span><code className="muted">{c.path}</code>
          <span className="muted">{c.found_by ? t(found[c.found_by]) : ""} · {signed(c)}</span></div>)}</div>}
      {missing.length > 0 && <div><small className="muted">{t("ai.cli.available")}</small>
        {missing.map((c) => <div key={c.kind} className="row ai-cli">
          <span className="sdot" /><span>{label(c)}</span><code className="muted">{c.binary}</code>
          {c.install_url && <a href={c.install_url} target="_blank" rel="noreferrer">{t("ai.cli.install")}</a>}</div>)}</div>}
      <small className="muted">{t("ai.cli.hint")}</small>
    </>}
  </div>;
}

// ------------------------------------------------------------ token usage (this machine only)
const USAGE_FEATURE: Record<string, Key> = { ...Object.fromEntries(FEATURES), equation: "ai.usage.equation",
  test: "ai.usage.test", verify: "ai.usage.verify", route: "ai.usage.route" };
type Period = "this_month" | "last_month" | "all_time";
const PERIODS: [Period, Key][] = [["this_month", "ai.usage.thisMonth"], ["last_month", "ai.usage.lastMonth"], ["all_time", "ai.usage.allTime"]];

/** A token count, "—" when the provider never reported one, and a mark when some calls in the group did not. */
function Tokens({ n, g }: { n: number | null; g: UsageSum }) {
  if (n === null) return <td className="num muted" title={t("ai.usage.unknownTitle")}>—</td>;
  return <td className="num" title={g.unknown ? t("ai.usage.partialTitle", { n: g.unknown }) : undefined}>
    {n.toLocaleString()}{g.unknown ? <span className="muted">+?</span> : null}</td>;
}

/** Cost in US dollars as the provider reported it (OpenRouter's Decisions API does); "—" when none was reported. */
function Cost({ n }: { n: number | null | undefined }) {
  if (n == null) return <td className="num muted" title={t("ai.usage.costUnknownTitle")}>—</td>;
  return <td className="num" title={t("ai.usage.costTitle")}>
    {n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumSignificantDigits: 3 })}</td>;
}

export function UsageTotals() {
  const [u, setU] = useState<Usage | null>(null);
  const [err, setErr] = useState("");
  const [period, setPeriod] = useState<Period>("this_month");
  const load = () => { setErr(""); api.usage().then(setU).catch((e) => setErr(e.message)); };
  useEffect(load, []); // on opening Settings and on "refresh" only: no polling
  const p = u?.[period];
  const priced = p?.total.cost != null; // the cost column only once some provider reported a cost
  const head = (first: Key) => <thead><tr><th>{t(first)}</th><th className="num">{t("ai.usage.calls")}</th>
    <th className="num">{t("ai.usage.input")}</th><th className="num">{t("ai.usage.output")}</th>
    {priced && <th className="num">{t("ai.usage.cost")}</th>}</tr></thead>;
  const cells = (g: UsageSum) => <><td className="num">{g.calls.toLocaleString()}</td><Tokens n={g.input} g={g} /><Tokens n={g.output} g={g} />
    {priced && <Cost n={g.cost} />}</>;
  return <Row id="usage" label={t("ai.usage.period")} desc={t("ai.usage.hint")} wide lazy>
    <div className="row between wrap">
      <Seg label={t("ai.usage.period")} value={period} onChange={setPeriod}
        options={PERIODS.map(([k, l]) => [k, <>{t(l)}{k !== "all_time" && u ? <small className="muted">&nbsp;{u.months[k]}</small> : null}</>])} />
      <button className="link" onClick={load}>{t("ai.usage.refresh")}</button></div>
    {err && <div className="notice warn">{err}</div>}
    {p && (p.total.calls === 0 ? <p className="muted">{t("ai.usage.none")}</p> : <div className="usage">
      <table>{head("ai.usage.byModel")}<tbody>
        {p.by_model.map((g) => <tr key={g.connection + "|" + g.model}>
          <td>{g.connection}{g.model ? <span className="muted"> · {g.model}</span> : null}</td>{cells(g)}</tr>)}
        <tr className="total"><td>{t("ai.usage.total")}</td>{cells(p.total)}</tr></tbody></table>
      <table>{head("ai.usage.byFeature")}<tbody>
        {p.by_feature.map((g) => <tr key={g.feature}>
          <td>{USAGE_FEATURE[g.feature] ? t(USAGE_FEATURE[g.feature]) : g.feature}</td>{cells(g)}</tr>)}</tbody></table>
    </div>)}
  </Row>;
}

// ------------------------------------------------------------ shared state of the AI sections
export type AIState = ReturnType<typeof useAI>;

/** State the AI connection and per-feature sections share (catalog, readiness, model lists). Lists and readiness
 *  are asked only while one of those sections is shown (`active`). */
export function useAI(s: any, setS: (f: (old: any) => any) => void, active: boolean) {
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState<Record<string, ProviderStatus>>({});
  const [authTick, setAuthTick] = useState(0);
  const [cat, setCat] = useState<AICatalog | null>(null);
  const [lists, setLists] = useState<Record<string, ModelList>>({});
  const [ticks, setTicks] = useState<Record<string, number>>({});
  const asked = useRef<Record<string, string>>({});
  const lastLogin = useRef<boolean | null>(null);
  const names = Object.keys(s.providers);
  const timer = useRef<number>();
  const listTimer = useRef<number>();

  useEffect(() => { api.aiCatalog().then(setCat).catch(() => setCat(null)); }, []);  // local and small: search results need it too
  useEffect(() => {
    if (!active) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      api.providerStatus(s.providers).then(setStatus).catch(() => setStatus({}));
    }, 300);
  }, [JSON.stringify(s.providers), authTick, active]);

  // Model lists of the connections in view (the open one, those features use and every one that can answer: the
  // provider cards and the per-feature menus show them), asked again only when what decides the list changes (the
  // server keeps them a few minutes).
  const wanted = active ? [...new Set([...(open ? [open] : []), ...FEATURES.map(([k]) => s.features[k]),
    ...names.filter((n) => status[n]?.ready)])].filter((n) => s.providers[n]) : [];
  useEffect(() => {
    window.clearTimeout(listTimer.current);
    listTimer.current = window.setTimeout(() => {
      for (const n of wanted) {
        const key = listKey(s.providers[n]) + authTick + ":" + (ticks[n] || 0);
        if (asked.current[n] === key) continue;
        asked.current[n] = key;
        api.providerModels({ ...s.providers[n], _name: n })
          .then((r) => setLists((old) => ({ ...old, [n]: r })))
          .catch((e) => setLists((old) => ({ ...old, [n]: { models: [], source: "none", error: e.message } })));
      }
    }, 400);
  }, [wanted.map((n) => n + listKey(s.providers[n]) + (ticks[n] || 0)).join("|"), authTick]);

  const onAuth = (a: ChatGPTAuth) => {
    if (lastLogin.current !== a.logged_in) { lastLogin.current = a.logged_in; setAuthTick((n) => n + 1); }
  };
  const update = (f: (n: any) => void) => setS((old: any) => { const n = structuredClone(old); f(n); return n; });
  const opt = (n: string) => <option key={n} value={n}>{n} · {typeLabel(s.providers[n])}</option>;
  const fieldsDone = (n: string) => setTicks((old) => ({ ...old, [n]: (old[n] || 0) + 1 }));
  // "refresh" on a provider card: the provider is asked again, not the server's list of the last few minutes
  const refresh = (n: string) => {
    setLists((old) => { const c = { ...old }; delete c[n]; return c; });
    api.providerModels({ ...s.providers[n], _name: n, _fresh: true })
      .then((r) => setLists((old) => ({ ...old, [n]: r })))
      .catch((e) => setLists((old) => ({ ...old, [n]: { models: [], source: "none", error: e.message } })));
  };
  return { open, setOpen, adding, setAdding, status, cat, lists, names, onAuth, update, opt, fieldsDone, refresh };
}

// ------------------------------------------------------------ AI connections
export function AIConnections({ s, ai }: { s: any; ai: AIState }) {
  const { open, setOpen, adding, setAdding, status, cat, lists, names, onAuth, update } = ai;
  const setField = (name: string, k: string, v: any) => update((n) => { n.providers[name][k] = v; });
  const used = (n: any, name: string) => [
    ...FEATURES.filter(([k]) => n.features[k] === name).map(([, l]) => t(l)),
    ...(decisionUse(n, "route").api !== "off" ? (["light", "strong"] as const).filter((k) => n.jev?.[k] === name).map((k) => t(k === "light" ? "ai.routeLight" : "ai.routeStrong")) : []),
  ];

  const remove = async (name: string) => {
    const u = used(s, name);
    // saved at once, key included: always ask
    const msg = u.length ? t("ai.removeConfirm", { name, features: u.join(", ") }) : t("ai.removeConfirmUnused", { name });
    if (!(await confirmBox(msg, { ok: t("common.delete"), danger: true }))) return;
    update((n) => { delete n.providers[name]; });
  };
  const rename = async (name: string) => {
    const to = await ask(t("ai.newName"), name);
    if (!to || to === name) return;
    if (s.providers[to]) { await notify(t("ai.nameExists", { name: to })); return; }
    update((n) => {
      // renamed_from tells the server which connection this was, so its saved key moves along (never stored)
      n.providers = Object.fromEntries(Object.entries(n.providers).map(([k, v]: [string, any]) =>
        [k === name ? to : k, k === name ? { ...v, renamed_from: v.renamed_from || name } : v]));
      for (const [k] of FEATURES) if (n.features[k] === name) n.features[k] = to;
      for (const k of ["light", "strong"]) if (n.jev?.[k] === name) n.jev[k] = to;
    });
    setOpen(to);
  };
  const add = (c: AICatalog["templates"][number]) => {
    let name = c.name, i = 2;
    while (s.providers[name]) name = `${c.name}-${i++}`;
    update((n) => { n.providers[name] = structuredClone(c.conf); });
    setAdding(false); setOpen(name);
  };

  const templates = cat?.templates || [];
  const cards = cardConnections(s, templates);
  const addTpl = (c: AICatalog["templates"][number]) => {
    let name = c.name, i = 2;
    while (s.providers[name]) name = `${c.name}-${i++}`;
    update((n) => { n.providers[name] = structuredClone(c.conf); });
  };
  return <>
    <Row id="providers" label={t("ai.prov.title")} desc={t("ai.prov.hint")} wide
      search={t("ai.acct.intro") + " " + templates.map((c) => TEMPLATE_TEXT[c.name] ? t(TEMPLATE_TEXT[c.name][0]) + " " + t(TEMPLATE_TEXT[c.name][1]) : c.name).join(" ")}>
      <div className="prov-list">
        {templates.map((c) => { const n = cards[c.name]; return <ProviderCard key={c.name} tpl={c} name={n} p={n ? s.providers[n] : undefined}
          status={n ? status[n] : undefined} list={n ? lists[n] : undefined} cat={cat} add={() => addTpl(c)}
          set={(k, v) => n && setField(n, k, v)} fieldsDone={() => n && ai.fieldsDone(n)} refresh={() => n && ai.refresh(n)} onAuth={onAuth} />; })}
      </div>
    </Row>
    <Fold id="ai-adv" label={t("ai.prov.advanced")}>
    <Row id="connections" label={t("ai.connections")} desc={tn("ai.hint", { test: <b>{t("ai.test")}</b> })} wide
      search={t("ai.hint", { test: t("ai.test") }) + " " + names.join(" ")}>
      <div className="ai-list">
        {names.map((n) => <ProviderRow key={n} name={n} p={s.providers[n]} status={status[n]} open={open === n}
          toggle={() => setOpen(open === n ? null : n)} set={(k, v) => setField(n, k, v)}
          remove={() => remove(n)} rename={() => rename(n)} cat={cat} list={lists[n]}
          fieldsDone={() => ai.fieldsDone(n)} />)}
      </div>
      {adding
        ? <div className="ai-kinds">
          {(cat?.templates || []).map((c) => <button key={c.name} className="ai-kind" onClick={() => add(c)}>
            <b>{TEMPLATE_TEXT[c.name] ? t(TEMPLATE_TEXT[c.name][0]) : c.name}</b>
            {TEMPLATE_TEXT[c.name] && <small>{t(TEMPLATE_TEXT[c.name][1])}</small>}</button>)}
          <button className="ai-kind cancel" onClick={() => setAdding(false)}>{t("common.cancel")}</button>
        </div>
        : <button className="ghost" disabled={!cat} onClick={() => setAdding(true)}>{t("ai.addConnection")}</button>}
    </Row>
      <Row id="clis" label={t("ai.cli.title")} desc={t("ai.cli.hint")} wide lazy>
        <Programs providers={s.providers} cat={cat} />
      </Row>
    </Fold>
  </>;
}

// ------------------------------------------------------------ AI per feature
export function AIFeatures({ s, ai }: { s: any; ai: AIState }) {
  const { cat, lists, names, update, status } = ai;
  // A feature's connection, and its own model and effort on top ("" = the connection's setting).
  const own = (k: string) => (s.feature_models || {})[k] || {};
  const setOwn = (k: string, field: "model" | "effort", v: string) => update((n) => {
    n.feature_models = n.feature_models || {};
    n.feature_models[k] = { model: "", effort: "", ...(n.feature_models[k] || {}), [field]: v };
    if (field === "model") n.feature_models[k].effort = "";  // levels differ per model: never carry one over silently
  });
  // one menu: a model of any connection that can answer (grouped by connection), or a connection's own setting
  const pick = (k: string, v: string) => update((n) => {
    const [conn, model] = JSON.parse(v) as [string, string];
    n.features[k] = conn;
    n.feature_models = n.feature_models || {};
    n.feature_models[k] = { model, effort: "" };  // levels differ per model: never carry one over silently
  });

  const featureRow = ([k, l]: [string, Key]) => {
    const name = s.features[k];
    const p = s.providers[name];
    const o = own(k);
    const list = lists[name];
    const model = o.model || p?.model || "";
    const hasEffort = !!(p && cat?.kinds[p.type]?.effort);
    const ef = effortsFor(cat, p, list, model);
    const effort = o.effort || (hasEffort ? p?.effort : "") || "";
    const what = p ? (hasEffort
      ? t("ai.feature.answersEffort", { connection: name, model: modelText(p, model), effort: effort || t("ai.effortDefault") })
      : t("ai.feature.answers", { connection: name, model: modelText(p, model) }))
      + (hasEffort && effort && ef.known && !ef.levels.includes(effort) ? " · " + t("ai.effortUnlisted", { model: modelText(p, model), effort }) : "")
      : t("ai.missingProvider", { name: name ?? "" });
    return <Row key={k} id={"feat-" + k} label={t(l)} desc={what} search={name} wide>
      <div className="ai-feat">
        <label className="ai-feat-model"><small aria-hidden>{t("common.model")}</small>
          <select value={JSON.stringify([name, o.model || ""])} aria-label={t("ai.feature.modelFor", { feature: t(l) })} onChange={(e) => pick(k, e.target.value)}>
            {!names.includes(name) && <option value={JSON.stringify([name, o.model || ""])}>{t("ai.missingProvider", { name: name ?? "" })}</option>}
            {names.filter((n) => n === name || status[n]?.ready).map((n) => {
              const q = s.providers[n];
              const ids = [...new Set([...(lists[n]?.models || []).map((m) => m.id), ...(n === name && o.model ? [o.model] : [])])].filter((id) => id !== q.model || !q.model);
              // the provider in every option, so the closed menu says where the answer comes from
              const prov = typeLabel(q) + ((cat?.templates || []).some((c) => c.name === n) ? "" : ` (${n})`);
              return <optgroup key={n} label={prov + (status[n] && !status[n].ready ? " · " + status[n].note : "")}>
                <option value={JSON.stringify([n, ""])}>{t("ai.feature.providerDefault", { provider: prov, model: modelText(q) })}</option>
                {ids.map((id) => <option key={id} value={JSON.stringify([n, id])}>{prov} · {modelText(q, id)}</option>)}
              </optgroup>;
            })}
          </select></label>
        {hasEffort
          ? <label><small aria-hidden>{t("ai.effort")}</small>
            <select value={o.effort || ""} aria-label={t("ai.feature.effortFor", { feature: t(l) })} onChange={(e) => setOwn(k, "effort", e.target.value)}>
              <option value="">{t("ai.feature.effortDefault", { effort: p?.effort || t("ai.effortDefault") })}</option>
              {[...new Set([...ef.levels, ...(o.effort ? [o.effort] : [])])].map((v) => <option key={v} value={v}>{v}</option>)}
            </select></label>
          : <span />}
      </div>
    </Row>;
  };

  return <>{FEATURES.map(featureRow)}</>;
}

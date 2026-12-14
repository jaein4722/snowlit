import { useEffect, useState } from "react";
import { api, DecisionInfo } from "./api";
import { t } from "./i18n";
import { DECISION_API_NAME, DECISION_DEFAULT_MODEL, decisionUse, keySourceText, refreshVerifier, type DecisionApi, type DecisionUse } from "./decisions";

type P = Record<string, any>;

/** Decision APIs (AI settings): which API and model check unclear dblp matches and route chat questions, each
 *  apart; off by default. The answer is a probability or a choice only, never text, and never written into
 *  bibliographic data. */
export default function DecisionSettings({ s, update, opt }: {
  s: P; update: (f: (n: any) => void) => void; opt: (name: string) => JSX.Element;
}) {
  const [info, setInfo] = useState<DecisionInfo | null>(null);
  const [models, setModels] = useState<Record<string, string[] | string>>({});
  useEffect(() => { api.decisions().then(setInfo).catch(() => setInfo(null)); }, []);
  const verify = decisionUse(s, "verify"), route = decisionUse(s, "route");
  const chosen = [...new Set([verify.api, route.api].filter((a) => a !== "off"))];
  // the model lists of the APIs in use, asked once when one is chosen (OpenRouter's list is a network call)
  useEffect(() => {
    for (const a of chosen) if (models[a] === undefined) {
      setModels((m) => ({ ...m, [a]: [] }));
      api.decisionModels(a).then((r) => setModels((m) => ({ ...m, [a]: r.models })))
        .catch((e) => setModels((m) => ({ ...m, [a]: e.message })));
    }
  }, [chosen.join(",")]);

  // Writing a choice makes it explicit in the new settings, so the older jev switches no longer decide it.
  const setUse = (use: DecisionUse, patch: P) => { refreshVerifier(); update((n) => {
    const cur = decisionUse(n, use);
    n.decisions = n.decisions || {};
    n.decisions[use] = { ...(n.decisions[use] || {}), api: cur.api, model: cur.model,
      ...(use === "verify" ? { threshold: cur.threshold } : {}), ...patch };
  }); };
  const keyRow = (a: string) => {
    const src = info?.apis.find((x) => x.id === a)?.key_source ?? "";
    const own = s.decisions?.[a]?.api_key || "";
    return <label key={a} style={{ gridColumn: "1 / -1" }}>{t("decision.ownKey", { api: DECISION_API_NAME[a] })}{" "}
      <small>{t("decision.keyNow", { source: keySourceText(src) })}</small>
      <input type="password" value={own} placeholder={t("decision.keyPlaceholder")}
        onChange={(e) => update((n) => { n.decisions = n.decisions || {}; n.decisions[a] = { ...(n.decisions[a] || {}), api_key: e.target.value }; })} /></label>;
  };

  const part = (use: DecisionUse, title: string, hint: string) => {
    const u = use === "verify" ? verify : route;
    const list = models[u.api];
    return <div className="ai-dec">
      <div className="ai-dec-head"><b>{title}</b><small className="muted">{hint}</small></div>
      <div className="grid2">
        <label>{t("decision.api")}<select value={u.api} onChange={(e) => {
          const a = e.target.value as DecisionApi;
          setUse(use, { api: a, model: "" });
        }}>
          <option value="off">{t("decision.off")}</option>
          <option value="openrouter">{DECISION_API_NAME.openrouter}</option>
          <option value="openai">{DECISION_API_NAME.openai}</option>
        </select></label>
        {u.api !== "off" ? <label>{t("common.model")}
          <input list={"dec-models-" + use} value={u.model} placeholder={DECISION_DEFAULT_MODEL[u.api]}
            onChange={(e) => setUse(use, { model: e.target.value })} />
          <datalist id={"dec-models-" + use}>{Array.isArray(list) && list.map((m) => <option key={m} value={m} />)}</datalist>
          {typeof list === "string" && <small className="muted">{t("decision.modelsFailed", { error: list })}</small>}
        </label> : <span />}
        {u.api !== "off" && use === "verify" &&
          <label>{t("decision.threshold")} <small>{t("decision.thresholdHint")}</small>
            <input type="number" step="0.01" min="0.5" max="1" value={u.threshold}
              onChange={(e) => setUse("verify", { threshold: +e.target.value })} /></label>}
        {u.api !== "off" && use === "verify" && <>
          <label className="check" style={{ gridColumn: "1 / -1" }}>
            <input type="checkbox" checked={s.decisions?.verify?.check_every === true}
              onChange={(e) => setUse("verify", { check_every: e.target.checked })} /> {t("decision.checkEvery")}
            <small className="muted"> {t("decision.checkEveryHint")}</small></label>
          <label className="check" style={{ gridColumn: "1 / -1" }}>
            <input type="checkbox" checked={s.decisions?.verify?.choose_auto === true}
              onChange={(e) => setUse("verify", { choose_auto: e.target.checked })} /> {t("decision.chooseAuto")}
            <small className="muted"> {t("decision.chooseAutoHint")}</small></label>
        </>}
        {u.api !== "off" && use === "route" && <>
          <label>{t("decision.light")}<select value={s.jev?.light || ""} onChange={(e) => update((n) => { n.jev = { ...(n.jev || {}), light: e.target.value }; })}>
            {Object.keys(s.providers).map(opt)}</select></label>
          <label>{t("decision.strong")}<select value={s.jev?.strong || ""} onChange={(e) => update((n) => { n.jev = { ...(n.jev || {}), strong: e.target.value }; })}>
            {Object.keys(s.providers).map(opt)}</select></label>
        </>}
      </div>
    </div>;
  };

  return <>
    <h3 id="set-decision" tabIndex={-1}>{t("decision.title")}</h3>
    <p className="hint">{t("decision.hint")}</p>
    {part("verify", t("decision.verify"), t("decision.verifyHint"))}
    {part("route", t("decision.route"), t("decision.routeHint"))}
    {chosen.length > 0 && <div className="grid2">{chosen.map(keyRow)}</div>}
  </>;
}

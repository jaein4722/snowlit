// Decision APIs as the settings hold them (backend: ai/decisions.py). `decisions.<use>.api` "" means "as the
// older jev section says" (OpenRouter/Jev), so a library set up before 0.3 keeps its choice.
import { useSyncExternalStore } from "react";
import { api, SETTINGS_SAVED } from "./api";
import { t } from "./i18n";

export type DecisionApi = "off" | "openrouter" | "openai";
export type DecisionUse = "verify" | "route";

export const DECISION_API_NAME: Record<string, string> = { openrouter: "OpenRouter Decisions", openai: "OpenAI Decisions" };
export const DECISION_DEFAULT_MODEL: Record<string, string> = { openrouter: "~typesafe/jev-latest", openai: "gpt-6-luna" };

/** The API and model a use runs on, following the older jev settings when the new ones are unset. */
export function decisionUse(s: any, use: DecisionUse): { api: DecisionApi; model: string; threshold: number } {
  const d = s?.decisions?.[use] || {};
  const j = s?.jev || {};
  const legacyThreshold = typeof j.accept_threshold === "number" ? j.accept_threshold : 0.9;
  const threshold = typeof d.threshold === "number" ? d.threshold : legacyThreshold;
  if (!d.api) {
    const on = !!j.enabled && !!(use === "verify" ? j.verify_bib : j.route_chat);
    return { api: on ? "openrouter" : "off", model: on ? j.model || "" : "", threshold };
  }
  if (d.api === "off") return { api: "off", model: "", threshold };
  return { api: d.api, model: d.model || "", threshold };
}

/** "OpenRouter Decisions · ~typesafe/jev-latest", for saying which model decides. */
export function decisionLabel(s: any, use: DecisionUse): string {
  const u = decisionUse(s, use);
  if (u.api === "off") return "";
  return `${DECISION_API_NAME[u.api] || u.api} · ${u.model || DECISION_DEFAULT_MODEL[u.api] || ""}`;
}

/** Where an API takes its key from, as GET /api/decisions reports it: own | jev | connection:<name> | env:<NAME> | "". */
export function keySourceText(src: string): string {
  if (src === "own" || src === "jev") return t("decision.key.own");
  if (src.startsWith("connection:")) return t("decision.key.connection", { name: src.slice(11) });
  if (src.startsWith("env:")) return t("decision.key.env", { name: src.slice(4) });
  return t("decision.key.none");
}

/** The model that checks matches, as the server has it now ("OpenRouter Decisions · ~typesafe/jev-latest"), and its
 *  threshold; null when verification is off. One state for the page, shared by every mounted review: it is asked
 *  again after each settings save (api.saveSettings sends SETTINGS_SAVED), and until the answer is in, `known` is
 *  false so a review holds its model actions instead of naming a model the server may no longer use. */
export type Verifier = { label: string; model: string; threshold: number } | null;
let verifier: Verifier = null;
let verifierKnown = false;
let verifierAsk = 0;  // the latest ask wins
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((f) => f());
let snapshot: { known: boolean; v: Verifier } = { known: verifierKnown, v: verifier };

function askVerifier() {
  const n = ++verifierAsk;
  api.decisions().catch(() => null).then((info) => {
    if (n !== verifierAsk) return;
    const u = info?.verify;
    const model = u?.model || DECISION_DEFAULT_MODEL[u?.api || ""] || "";
    verifier = u && u.api !== "off" ? { label: `${DECISION_API_NAME[u.api] || u.api} · ${model}`, model,
      threshold: u.threshold ?? 0.9 } : null;
    verifierKnown = true;
    snapshot = { known: true, v: verifier };
    tell();
  });
}

/** Forget the verifier and ask the server again; mounted reviews wait for the answer. */
export function refreshVerifier() {
  verifierKnown = false;
  snapshot = { known: false, v: verifier };
  tell();
  askVerifier();
}
addEventListener(SETTINGS_SAVED, refreshVerifier);

export function useVerifier(): { known: boolean; v: Verifier } {
  return useSyncExternalStore((f) => {
    listeners.add(f);
    if (!verifierKnown && listeners.size === 1 && !verifierAsk) askVerifier();
    return () => { listeners.delete(f); };
  }, () => snapshot);
}

/** Open Settings where `section` is (DecisionSettings: "decision"); App falls back to the AI settings. */
export const OPEN_SETTINGS = "snowlit:open-settings";
export function openSettings(section: string) { dispatchEvent(new CustomEvent(OPEN_SETTINGS, { detail: section })); }

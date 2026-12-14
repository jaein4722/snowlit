import { getSettings, requestHost, saveSettings, serverAddress } from "./access.js";

const $ = (id) => document.getElementById(id);
const settings = await getSettings();
$("server").value = settings.server;
$("token").value = settings.token;
$("server").oninput = () => { $("token").value = ""; };
$("save").onclick = async () => {
  const token = $("token").value.trim();
  let server;
  $("msg").textContent = "";
  try {
    server = serverAddress($("server").value);
    await requestHost(new URL(server));
    await saveSettings(server, token);
  } catch (e) {
    $("msg").textContent = e.message;
    return;
  }
  try {
    const r = await fetch(server + "/api/health", { redirect: "error", headers: token ? { "x-snowlit-token": token } : {} });
    $("msg").textContent = r.ok ? chrome.i18n.getMessage("optionsSavedOk") : chrome.i18n.getMessage("optionsSavedFail", [String(r.status)]);
  } catch { $("msg").textContent = chrome.i18n.getMessage("optionsSavedOffline"); }
};

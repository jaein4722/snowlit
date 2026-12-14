import { importUrl } from "./common.js";
import { migrateSettings } from "./access.js";

chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "update") migrateSettings();
  chrome.contextMenus.create({ id: "snowlit-link", title: chrome.i18n.getMessage("actionTitle"), contexts: ["link"] });
  chrome.contextMenus.create({ id: "snowlit-page", title: chrome.i18n.getMessage("menuPage"), contexts: ["page"] });
});

// The popup may close while Chrome asks for site access. Finish the import in the worker.
chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.url !== chrome.runtime.getURL("popup.html") || message.type !== "import") return;
  importUrl(message.url, message.folder).then(reply, (e) => reply({ error: e.message }));
  return true;
});

async function run(url, tabId) {
  try {
    chrome.action.setBadgeText({ text: "…", tabId });
    await importUrl(url);
    chrome.action.setBadgeText({ text: "", tabId });
    chrome.action.setTitle({ title: chrome.i18n.getMessage("actionTitle"), tabId });
  } catch (e) {
    chrome.action.setBadgeText({ text: "!", tabId });
    chrome.action.setTitle({ title: chrome.i18n.getMessage("errorTitle", [e.message]), tabId });
  }
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  run(info.menuItemId === "snowlit-link" ? info.linkUrl : (info.pageUrl || tab?.url), tab?.id);
});

chrome.commands.onCommand.addListener(async (cmd, tab) => {
  if (cmd !== "import-current") return;
  if (!tab?.url) [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab?.url) run(tab.url, tab.id);
});

const ENDPOINT = "http://127.0.0.1:47831/api/colab/sync";
const ALARM_NAME = "cabindash_heartbeat";
const tabStates = new Map();
let lastSyncOk = false;
let lastSyncTime = 0;

async function pruneClosedTabs() {
  try {
    const openTabs = await chrome.tabs.query({ url: "https://colab.research.google.com/*" });
    const openIds = new Set(openTabs.map((t) => t.id));
    for (const id of Array.from(tabStates.keys())) {
      if (!openIds.has(id)) {
        tabStates.delete(id);
      }
    }
  } catch (_) {}
}

async function pushSync() {
  await pruneClosedTabs();
  const tabs = Array.from(tabStates.entries()).map(([tabId, st]) => ({
    tabId,
    ...st,
  }));
  try {
    const resp = await fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tabs }),
    });
    lastSyncOk = resp.ok;
    lastSyncTime = Date.now();
  } catch (_) {
    lastSyncOk = false;
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.type === "colab_state" && sender.tab && sender.tab.id != null) {
    tabStates.set(sender.tab.id, msg.state);
    pushSync();
    sendResponse({ ok: true });
    return true;
  }
  if (msg && msg.type === "get_popup_status") {
    pruneClosedTabs().then(() => {
      sendResponse({
        ok: lastSyncOk,
        lastSyncTime,
        tabs: Array.from(tabStates.entries()).map(([tabId, st]) => ({ tabId, ...st })),
      });
    });
    return true;
  }
  if (msg && msg.type === "force_sync") {
    pushSync().then(() => {
      sendResponse({ ok: lastSyncOk, lastSyncTime });
    });
    return true;
  }
  return false;
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabStates.has(tabId)) {
    tabStates.delete(tabId);
    pushSync();
  }
});

chrome.alarms.create(ALARM_NAME, { periodInMinutes: 0.35 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) {
    pushSync();
  }
});

pushSync();

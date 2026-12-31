const connEl = document.getElementById("conn");
const listEl = document.getElementById("list");
const syncBtn = document.getElementById("syncBtn");

function render(res) {
  if (!res || !res.ok) {
    connEl.textContent = "● Offline";
    connEl.className = "status err";
  } else {
    connEl.textContent = "● Connected";
    connEl.className = "status ok";
  }

  const tabs = (res && res.tabs) || [];
  if (!tabs.length) {
    listEl.innerHTML = '<div class="empty">No Colab tabs open.<br>Open colab.research.google.com to track live runs.</div>';
    return;
  }

  listEl.innerHTML = "";
  for (const t of tabs) {
    const div = document.createElement("div");
    div.className = "item";
    const title = document.createElement("div");
    title.className = "title";
    title.textContent = t.title || "Colab Notebook";
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `${(t.status || "idle").toUpperCase()} · ${t.runtime || "Colab"}`;
    div.appendChild(title);
    div.appendChild(meta);
    listEl.appendChild(div);
  }
}

function refresh() {
  chrome.runtime.sendMessage({ type: "get_popup_status" }, (res) => {
    void chrome.runtime.lastError;
    render(res);
  });
}

syncBtn.addEventListener("click", () => {
  syncBtn.textContent = "Pinging…";
  chrome.runtime.sendMessage({ type: "force_sync" }, () => {
    void chrome.runtime.lastError;
    syncBtn.textContent = "Ping CabinDash";
    refresh();
  });
});

refresh();

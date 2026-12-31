(() => {
  const REPORT_INTERVAL_MS = 5000;
  let lastStatus = "idle";
  let startedAt = null;
  let finishedAt = null;
  let durationSec = null;
  let hadRun = false;

  function queryAllDeep(selector, root = document) {
    const results = [];
    const seen = new Set();

    function walk(node) {
      if (!node || seen.has(node)) return;
      seen.add(node);
      if (node.querySelectorAll) {
        try {
          node.querySelectorAll(selector).forEach((el) => results.push(el));
        } catch (_) {}
      }
      const children = node.querySelectorAll ? node.querySelectorAll("*") : [];
      for (const el of children) {
        if (el.shadowRoot) {
          walk(el.shadowRoot);
        }
      }
    }

    walk(root);
    return results;
  }

  function getTitle() {
    const docInput = document.querySelector("#doc-name");
    if (docInput && typeof docInput.value === "string" && docInput.value.trim()) {
      return docInput.value.trim();
    }
    const t = (document.title || "Colab Notebook").replace(/\s*-\s*(Google\s+)?Colab\s*$/i, "").trim();
    return t || "Colab Notebook";
  }

  function getRuntimeLabel() {
    const nodes = queryAllDeep("colab-connect-button, colab-ram-disk-meter, [aria-label*='GPU'], [aria-label*='TPU']");
    const combined = nodes.map((el) => ((el.innerText || el.textContent || "") + " " + (el.getAttribute("aria-label") || ""))).join(" ");
    const accel = combined.match(/\b(A100|H100|L4|V100|T4|TPU)\b/i);
    if (accel) return `${accel[1].toUpperCase()} runtime`;
    if (/connecting/i.test(combined)) return "Connecting";
    if (/busy/i.test(combined)) return "Busy";
    if (/ram|disk|connected/i.test(combined)) return "Connected";
    return "Colab";
  }

  function inspectCells() {
    const runningSet = new Set();
    const queuedSet = new Set();
    let hasError = false;

    const directRunning = queryAllDeep(".cell.running, .codecell-input-output.running, colab-run-button[running]");
    directRunning.forEach((el) => runningSet.add(el));

    const directQueued = queryAllDeep(".cell.pending, .codecell-input-output.pending, colab-run-button[pending], colab-run-button[queued]");
    directQueued.forEach((el) => queuedSet.add(el));

    const runButtons = queryAllDeep("colab-run-button");
    for (const rb of runButtons) {
      if (rb.hasAttribute("running")) runningSet.add(rb);
      if (rb.hasAttribute("pending") || rb.hasAttribute("queued")) queuedSet.add(rb);
      if (rb.hasAttribute("error")) hasError = true;
      const root = rb.shadowRoot;
      if (root) {
        const innerBtns = root.querySelectorAll("button, [role='button'], [aria-label]");
        for (const b of innerBtns) {
          const label = ((b.getAttribute("aria-label") || "") + " " + (b.getAttribute("title") || "")).toLowerCase();
          if (/(interrupt|cancel execution|stop execution|executing)/.test(label)) {
            runningSet.add(rb);
          } else if (/(queued|pending)/.test(label)) {
            queuedSet.add(rb);
          }
        }
      }
    }

    if (queryAllDeep(".cell.error, .output_error").length > 0) {
      hasError = true;
    }

    return {
      runningCells: runningSet.size,
      queuedCells: queuedSet.size,
      hasError,
    };
  }

  function buildPayload(forceIdle = false) {
    const { runningCells, queuedCells, hasError } = inspectCells();
    const now = Date.now();
    let status = "idle";

    if (runningCells > 0) {
      if (lastStatus !== "running") {
        startedAt = startedAt || now;
        finishedAt = null;
        durationSec = null;
        hadRun = true;
      }
      status = "running";
    } else if (queuedCells > 0) {
      if (lastStatus !== "running" && lastStatus !== "queued") {
        startedAt = now;
        hadRun = true;
      }
      status = "queued";
    } else if (lastStatus === "running" || lastStatus === "queued") {
      finishedAt = now;
      durationSec = startedAt ? Math.max(1, (now - startedAt) / 1000) : null;
      status = hasError ? "error" : "finished";
    } else if (hadRun && (lastStatus === "finished" || lastStatus === "error")) {
      status = lastStatus;
    } else if (!forceIdle) {
      status = "idle";
    }

    const changed = status !== lastStatus;
    lastStatus = status;

    return {
      changed,
      state: {
        title: getTitle(),
        url: location.href,
        status,
        runtime: getRuntimeLabel(),
        runningCells,
        queuedCells,
        startedAt,
        finishedAt,
        durationSec,
        updatedAt: now,
      },
    };
  }

  function sendState(force = false) {
    const { changed, state } = buildPayload();
    if (!force && !changed) return;
    try {
      chrome.runtime.sendMessage({ type: "colab_state", state }, () => {
        void chrome.runtime.lastError;
      });
    } catch (_) {}
  }

  sendState(true);
  setInterval(() => sendState(true), REPORT_INTERVAL_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) sendState(true);
  });
})();

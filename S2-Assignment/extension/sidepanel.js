const BACKEND_URL = "http://127.0.0.1:8000/analyze/stream";

const analyzeBtn = document.getElementById("analyzeBtn");
const pickBtn = document.getElementById("pickBtn");
const statusBar = document.getElementById("statusBar");
const thinkingBox = document.getElementById("thinkingBox");
const thinkingText = document.getElementById("thinkingText");
const resultEl = document.getElementById("result");
const contentTypeBadge = document.getElementById("contentTypeBadge");
const sourceModeBadge = document.getElementById("sourceModeBadge");
const resultTitle = document.getElementById("resultTitle");
const tldrText = document.getElementById("tldrText");
const keyPointsList = document.getElementById("keyPointsList");
const actionItemsList = document.getElementById("actionItemsList");
const noActionsMsg = document.getElementById("noActionsMsg");
const copyMdBtn = document.getElementById("copyMdBtn");

let lastAnalysis = null;

function setStatus(message, isError = false) {
  statusBar.textContent = message;
  statusBar.classList.toggle("error", isError);
  statusBar.classList.remove("hidden");
}

function clearStatus() {
  statusBar.classList.add("hidden");
}

function setLoading(loading, message = "Analyzing with Gemini...") {
  analyzeBtn.disabled = loading;
  pickBtn.disabled = loading;
  if (loading) {
    setStatus(message, false);
  }
}

async function getActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function ensureContentScript(tabId) {
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ["content.js"]
    });
  } catch (err) {
    throw new Error("Cannot access this page (restricted URL or browser page).");
  }
}

async function callBackend(payload) {
  setLoading(true, "Streaming response from Gemini...");
  resultEl.classList.add("hidden");
  thinkingText.textContent = "";
  thinkingBox.classList.add("hidden");

  try {
    const res = await fetch(BACKEND_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Backend error (${res.status})`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let charCount = 0;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const events = buffer.split("\n\n");
      buffer = events.pop() || "";

      for (const rawEvent of events) {
        const line = rawEvent.trim();
        if (!line.startsWith("data:")) continue;
        const evt = JSON.parse(line.slice(5).trim());

        if (evt.type === "thought") {
          thinkingBox.classList.remove("hidden");
          thinkingText.textContent += evt.text;
          thinkingText.scrollTop = thinkingText.scrollHeight;
        } else if (evt.type === "chunk") {
          charCount += evt.text.length;
          setStatus(`Streaming structured output... (${charCount} chars)`);
        } else if (evt.type === "result") {
          lastAnalysis = evt.data;
          renderResult(evt.data, payload.source_mode);
          clearStatus();
        } else if (evt.type === "error") {
          throw new Error(evt.message || "Streaming error");
        }
      }
    }
  } catch (err) {
    setStatus(err.message || "Failed to connect to backend.", true);
  } finally {
    setLoading(false);
  }
}

function renderResult(data, sourceMode) {
  contentTypeBadge.textContent = data.content_type;
  sourceModeBadge.textContent = sourceMode;
  resultTitle.textContent = data.title;
  tldrText.textContent = data.tldr;

  keyPointsList.innerHTML = "";
  data.key_points.forEach((point) => {
    const li = document.createElement("li");
    li.textContent = point;
    keyPointsList.appendChild(li);
  });

  actionItemsList.innerHTML = "";
  if (data.action_items && data.action_items.length > 0) {
    noActionsMsg.classList.add("hidden");
    data.action_items.forEach((item) => {
      const li = document.createElement("li");
      li.className = "action-item";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.addEventListener("change", () => {
        li.classList.toggle("done", checkbox.checked);
      });

      const body = document.createElement("div");
      body.className = "action-body";

      const text = document.createElement("span");
      text.className = "action-text";
      text.textContent = item.task;

      const meta = document.createElement("div");
      meta.className = "action-meta";

      const priority = document.createElement("span");
      priority.className = `priority ${item.priority}`;
      priority.textContent = item.priority;
      meta.appendChild(priority);

      if (item.due_date) {
        const due = document.createElement("span");
        due.textContent = `Due: ${item.due_date}`;
        meta.appendChild(due);
      }

      body.appendChild(text);
      body.appendChild(meta);
      li.appendChild(checkbox);
      li.appendChild(body);
      actionItemsList.appendChild(li);
    });
  } else {
    noActionsMsg.classList.remove("hidden");
  }

  resultEl.classList.remove("hidden");
}

analyzeBtn.addEventListener("click", async () => {
  try {
    const tab = await getActiveTab();
    if (!tab?.id) throw new Error("No active tab found.");
    await ensureContentScript(tab.id);

    const response = await chrome.tabs.sendMessage(tab.id, { type: "GET_CONTENT" });
    if (!response?.content) {
      throw new Error("No readable text found on this page.");
    }
    await callBackend(response);
  } catch (err) {
    setStatus(err.message, true);
  }
});

pickBtn.addEventListener("click", async () => {
  try {
    const tab = await getActiveTab();
    if (!tab?.id) throw new Error("No active tab found.");
    await ensureContentScript(tab.id);
    await chrome.tabs.sendMessage(tab.id, { type: "START_PICKER" });
    setStatus("Hover over any section on the page and click it (Esc to cancel).");
  } catch (err) {
    setStatus(err.message, true);
  }
});

copyMdBtn.addEventListener("click", async () => {
  if (!lastAnalysis) return;
  const lines = [
    `# ${lastAnalysis.title}`,
    `**Type:** ${lastAnalysis.content_type}`,
    "",
    `## TL;DR`,
    lastAnalysis.tldr,
    "",
    `## Key Points`,
    ...lastAnalysis.key_points.map((p) => `- ${p}`),
    "",
    `## Action Items`,
    ...(lastAnalysis.action_items.length
      ? lastAnalysis.action_items.map(
          (a) => `- [ ] **${a.task}** (${a.priority}${a.due_date ? `, Due: ${a.due_date}` : ""})`
        )
      : ["_None_"])
  ];
  await navigator.clipboard.writeText(lines.join("\n"));
  copyMdBtn.textContent = "Copied!";
  setTimeout(() => {
    copyMdBtn.textContent = "Copy Markdown";
  }, 1500);
});

chrome.runtime.onMessage.addListener(async (msg) => {
  if (msg.type === "SECTION_PICKED") {
    if (!msg.content) {
      setStatus("Selected section had no text.", true);
      return;
    }
    await callBackend({
      content: msg.content,
      url: msg.url,
      page_title: msg.page_title,
      source_mode: "section"
    });
  } else if (msg.type === "TRIGGER_ANALYZE") {
    const tab = await getActiveTab();
    if (!tab?.id) return;
    if (msg.selectionText) {
      await callBackend({
        content: msg.selectionText,
        url: tab.url,
        page_title: tab.title,
        source_mode: "selection"
      });
    } else {
      analyzeBtn.click();
    }
  }
});

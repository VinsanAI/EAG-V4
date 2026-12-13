chrome.sidePanel
  .setPanelBehavior({ openPanelOnActionClick: true })
  .catch((error) => console.error("SidePanel behavior error:", error));

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "summarize-selection",
    title: "Summarize & Extract Actions",
    contexts: ["selection", "page"]
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "summarize-selection" || !tab?.id) return;

  await chrome.sidePanel.open({ tabId: tab.id });

  // Give the side panel a moment to load if it was closed
  setTimeout(() => {
    chrome.runtime.sendMessage({
      type: "TRIGGER_ANALYZE",
      selectionText: info.selectionText || null
    }).catch(() => {});
  }, 300);
});

chrome.runtime.onMessage.addListener((message) => {
  if (message.type === "SECTION_PICKED") {
    chrome.runtime.sendMessage(message).catch(() => {});
  }
});

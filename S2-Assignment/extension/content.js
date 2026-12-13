(() => {
  let pickerActive = false;
  let hoveredEl = null;
  let originalOutline = "";

  function cleanupPicker() {
    pickerActive = false;
    if (hoveredEl) {
      hoveredEl.style.outline = originalOutline;
      hoveredEl = null;
    }
    document.removeEventListener("mouseover", onMouseOver, true);
    document.removeEventListener("mouseout", onMouseOut, true);
    document.removeEventListener("click", onClick, true);
    document.removeEventListener("keydown", onKeyDown, true);
  }

  function onMouseOver(e) {
    if (!pickerActive) return;
    if (hoveredEl && hoveredEl !== e.target) {
      hoveredEl.style.outline = originalOutline;
    }
    hoveredEl = e.target;
    originalOutline = hoveredEl.style.outline;
    hoveredEl.style.outline = "2px solid #2563eb";
  }

  function onMouseOut(e) {
    if (!pickerActive || !hoveredEl) return;
    if (e.target === hoveredEl) {
      hoveredEl.style.outline = originalOutline;
    }
  }

  function onClick(e) {
    if (!pickerActive) return;
    e.preventDefault();
    e.stopPropagation();
    const text = (e.target.innerText || "").trim();
    cleanupPicker();
    chrome.runtime.sendMessage({
      type: "SECTION_PICKED",
      content: text,
      url: window.location.href,
      page_title: document.title
    });
  }

  function onKeyDown(e) {
    if (pickerActive && e.key === "Escape") {
      cleanupPicker();
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === "GET_CONTENT") {
      const selection = (window.getSelection()?.toString() || "").trim();
      const content = selection || (document.body?.innerText || "").trim();
      sendResponse({
        content,
        url: window.location.href,
        page_title: document.title,
        source_mode: selection ? "selection" : "page"
      });
      return true;
    }

    if (msg.type === "START_PICKER") {
      if (pickerActive) cleanupPicker();
      pickerActive = true;
      document.addEventListener("mouseover", onMouseOver, true);
      document.addEventListener("mouseout", onMouseOut, true);
      document.addEventListener("click", onClick, true);
      document.addEventListener("keydown", onKeyDown, true);
      sendResponse({ started: true });
      return true;
    }
  });
})();

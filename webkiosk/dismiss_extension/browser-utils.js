// Shared by the content script and its dependency-free regression tests.
globalThis.LaunchpadBrowserUtils = Object.freeze({
  addressUrl(value) {
    const text = String(value || "").trim();
    if (!text) throw new Error("Enter a website address or search term.");
    const localHost = /^(localhost|\d{1,3}(?:\.\d{1,3}){3}|\[[\da-f:]+\])(?::\d+)?(?:[/?#]|$)/i.test(text);
    const hostWithPort = /^[\w.-]+:\d+(?:[/?#]|$)/.test(text);
    const explicitScheme = /^[a-z][a-z\d+.-]*:/i.test(text) && !hostWithPort;
    if (explicitScheme && !/^https?:\/\//i.test(text)) {
      throw new Error("Use an http:// or https:// website address.");
    }
    if (!explicitScheme && !localHost && !hostWithPort && (!text.includes(".") || /\s/.test(text))) {
      return `https://www.google.com/search?q=${encodeURIComponent(text)}`;
    }
    try {
      const url = new URL(explicitScheme ? text : `${localHost ? "http" : "https"}://${text.replace(/^\/\//, "")}`);
      if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password) throw new Error();
      return url.href;
    } catch (_error) {
      throw new Error("Check the website address and try again.");
    }
  },

  downloadProgress(downloads) {
    const active = downloads.filter((item) => item.state === "in_progress");
    const received = active.reduce((sum, item) => sum + Math.max(0, Number(item.bytesReceived) || 0), 0);
    const total = active.reduce((sum, item) => sum + Math.max(0, Number(item.totalBytes) || 0), 0);
    const known = active.length > 0 && active.every((item) => item.totalBytes > 0);
    return {
      active,
      received,
      total,
      // Receiving all bytes is not completion: Chromium can still be checking
      // or finalising the file. Only its 'complete' state means finished.
      percent: known ? Math.min(99, Math.floor(received / total * 100)) : null,
      paused: active.length > 0 && active.every((item) => item.paused),
    };
  },

  formatBytes(value) {
    const bytes = Math.max(0, Number(value) || 0);
    if (bytes < 1024) return `${Math.round(bytes)} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  },

  downloadFailureAdvice(error) {
    if (error === "USER_CANCELED") return "Download cancelled.";
    if (String(error).startsWith("FILE_NO_SPACE")) return "Free up storage, then try downloading again.";
    if (String(error).startsWith("FILE_")) return "Check storage and permissions, then try again.";
    if (String(error).startsWith("NETWORK_")) return "Check your connection, then try downloading again.";
    if (String(error).startsWith("SERVER_")) return "The server could not complete the download. Try again later.";
    return "Try downloading again; check your connection and storage.";
  },
});

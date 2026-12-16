const LAUNCHPAD_HOME_URL = "http://127.0.0.1:8764/";
const LAUNCHPAD_HEALTH_URL = "http://127.0.0.1:8764/api/health";
const LAUNCHPAD_KIOSK_HOME_URL = "http://127.0.0.1:8764/api/kiosk/home";
const LAUNCHPAD_AUDIO_URL = "http://127.0.0.1:8764/api/audio/ensure";
const LAUNCHPAD_AUDIO_VOLUME_URL = "http://127.0.0.1:8764/api/audio/volume";
const LAUNCHPAD_FAVORITE_URL = "http://127.0.0.1:8764/api/websites/favorite";
const LAUNCHPAD_LOG_URL = "http://127.0.0.1:8764/api/log";
const LAUNCHPAD_OSK_SHOW_URL = "http://127.0.0.1:8764/api/osk/show";
const LAUNCHPAD_OSK_HIDE_URL = "http://127.0.0.1:8764/api/osk/hide";
const LAUNCHPAD_FOOTSWITCH_POLL_URL = "http://127.0.0.1:8764/api/footswitch/poll";
const MESSAGE_FOOTSWITCH_POLL = "launchpad-footswitch-poll";
const MESSAGE_AUDIO_VOLUME = "launchpad-audio-volume";
const MESSAGE_FAVORITE = "launchpad-website-favorite";
const MESSAGE_DOWNLOAD_CHOICE = "launchpad-download-choice";
const MESSAGE_LOG = "launchpad-log";
const MESSAGE_DOWNLOAD_STATUS = "launchpad-download-status";
const DOWNLOAD_TIMEOUT_MS = 60000;
const DOWNLOAD_WATCH_ALARM = "launchpad-download-watch";
const DOWNLOAD_WATCH_MINUTES = 0.5;
let downloadTelemetryPromise = null;
let downloadTelemetryAt = 0;

async function launchpadIsAvailable() {
  try {
    const response = await fetch(LAUNCHPAD_HEALTH_URL, { cache: "no-store" });
    return response.ok;
  } catch (_error) {
    return false;
  }
}

function closeTabOrWindow(tab) {
  if (!tab) {
    return;
  }
  if (Number.isInteger(tab.windowId)) {
    chrome.windows.remove(tab.windowId, () => {
      if (chrome.runtime.lastError && Number.isInteger(tab.id)) {
        chrome.tabs.remove(tab.id);
      }
    });
    return;
  }
  if (Number.isInteger(tab.id)) {
    chrome.tabs.remove(tab.id);
  }
}

async function dismissToLaunchpad(tab) {
  if (!tab || !Number.isInteger(tab.id)) {
    return;
  }
  logEvent("dismiss_to_launchpad", {
    tabId: tab.id,
    windowId: tab.windowId,
    url: tab.url || "",
  });
  await postLocal(LAUNCHPAD_KIOSK_HOME_URL, {
    source: "extension-background",
    url: tab.url || "",
  });
  if (await launchpadIsAvailable()) {
    chrome.tabs.update(tab.id, { url: LAUNCHPAD_HOME_URL }, () => {
      if (chrome.runtime.lastError) {
        logEvent("dismiss_update_error", { error: chrome.runtime.lastError.message });
        chrome.tabs.create({ windowId: tab.windowId, url: LAUNCHPAD_HOME_URL, active: true }, () => {
          if (chrome.runtime.lastError) {
            logEvent("dismiss_create_tab_error", { error: chrome.runtime.lastError.message });
          } else {
            logEvent("dismiss_create_tab_sent", { windowId: tab.windowId });
          }
        });
      } else {
        logEvent("dismiss_update_sent", { tabId: tab.id });
      }
    });
    return;
  }
  logEvent("dismiss_close_window", { tabId: tab.id, windowId: tab.windowId });
  closeTabOrWindow(tab);
}

async function getLocal(url) {
  try {
    const response = await fetch(url, { cache: "no-store" });
    return await response.json().catch(() => ({ ok: response.ok }));
  } catch (error) {
    return { ok: false, message: String(error) };
  }
}

async function postLocal(url, body) {
  try {
    const options = {
      method: "POST",
      cache: "no-store",
    };
    if (body !== undefined) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    return await response.json().catch(() => ({ ok: response.ok }));
  } catch (error) {
    return { ok: false, message: String(error) };
  }
}

function logEvent(event, fields = {}) {
  postLocal(LAUNCHPAD_LOG_URL, {
    category: "webkiosk-extension",
    event,
    fields,
  });
}

logEvent("background_boot", {
  version: chrome.runtime.getManifest?.().version_name || chrome.runtime.getManifest?.().version || "",
  workerScript: globalThis.location?.href || "",
});

function filenameFromUrl(value) {
  try {
    const url = new URL(value);
    const tail = decodeURIComponent(url.pathname.split("/").filter(Boolean).pop() || "");
    return tail || "download";
  } catch (_error) {
    return "download";
  }
}

function extensionForDownload(downloadItem) {
  const sourceName = String(downloadItem.filename || filenameFromUrl(downloadItem.finalUrl || downloadItem.url || ""));
  const match = sourceName.toLowerCase().match(/\.([a-z0-9]+)(?:[?#].*)?$/);
  if (match) {
    return `.${match[1]}`;
  }
  const mime = String(downloadItem.mime || "").toLowerCase();
  if (mime.includes("wav") || mime.includes("wave")) {
    return ".wav";
  }
  if (mime.includes("zip")) {
    return ".zip";
  }
  return "";
}

function safeFilename(downloadItem) {
  const raw = String(downloadItem.filename || filenameFromUrl(downloadItem.finalUrl || downloadItem.url || "") || "download")
    .split(/[\\/]/)
    .filter(Boolean)
    .pop() || "download";
  const cleaned = raw
    .replace(/[\x00-\x1f<>:"|?*]+/g, "_")
    .replace(/^\.+$/, "download")
    .replace(/^\.+/, "")
    .trim();
  return cleaned || "download";
}

function routedFilename(directory, downloadItem) {
  return `${directory}/${safeFilename(downloadItem)}`;
}

function isTone3000Download(downloadItem) {
  return [downloadItem.referrer, downloadItem.url, downloadItem.finalUrl].some((value) => {
    try {
      const url = new URL(String(value || ""));
      // Downloads assembled by the website can use a blob URL whose origin
      // identifies the website even when the network request went to a CDN.
      const origin = url.protocol === "blob:" ? new URL(url.origin) : url;
      if (!["http:", "https:"].includes(origin.protocol)) {
        return false;
      }
      const hostname = origin.hostname.toLowerCase().replace(/\.$/, "");
      return hostname === "tone3000.com" || hostname.endsWith(".tone3000.com");
    } catch (_error) {
      return false;
    }
  });
}

function routedDownloadFilenameSync(downloadItem) {
  const extension = extensionForDownload(downloadItem);
  const isAsset = [".nam", ".wav", ".wave", ".aif", ".aiff", ".flac", ".zip"].includes(extension);
  if (isAsset && isTone3000Download(downloadItem)) {
    // The sorter publishes provenance before the asset becomes visible to
    // Houston. Posting metadata after download completion races its importer.
    // Chromium rejects hidden path components in onDeterminingFilename and
    // silently falls back to the download root, outside the importer's inbox.
    return routedFilename("Downloads/tone3000-web", downloadItem);
  }
  if (extension === ".zip") {
    return routedFilename("Imports", downloadItem);
  }
  if (extension === ".nam") {
    return routedFilename("Imports/NAM", downloadItem);
  }
  if ([".wav", ".wave", ".aif", ".aiff", ".flac"].includes(extension)) {
    return routedFilename("Imports/IR", downloadItem);
  }
  return routedFilename("Downloads", downloadItem);
}

async function pollFootswitch(after, timeout) {
  const url = new URL(LAUNCHPAD_FOOTSWITCH_POLL_URL);
  url.searchParams.set("after", String(Number.isFinite(Number(after)) ? Number(after) : 0));
  url.searchParams.set("timeout", String(Number.isFinite(Number(timeout)) ? Number(timeout) : 25));
  try {
    const response = await fetch(url.toString(), { cache: "no-store" });
    const payload = await response.json().catch(() => ({ ok: response.ok }));
    return {
      ok: response.ok && payload.ok !== false,
      ...payload,
    };
  } catch (error) {
    return { ok: false, message: String(error), event: null };
  }
}

function handleZoom(message, tab, sendResponse) {
  if (!tab || !Number.isInteger(tab.id)) {
    sendResponse({ ok: false, message: "No active tab." });
    return;
  }

  chrome.tabs.getZoom(tab.id, (currentZoom) => {
    if (chrome.runtime.lastError) {
      sendResponse({ ok: false, message: chrome.runtime.lastError.message });
      return;
    }
    const action = message.action || "get";
    const requested = action === "step"
      ? currentZoom + Number(message.value || 0)
      : action === "set"
        ? Number(message.value || currentZoom)
        : currentZoom;
    const nextZoom = Math.min(2, Math.max(0.67, requested));
    if (action === "get") {
      sendResponse({ ok: true, zoom: currentZoom });
      return;
    }
    // Let Chromium scale the page and keep the change local to this tab.
    const apply = () => chrome.tabs.setZoom(tab.id, nextZoom, () => {
      if (chrome.runtime.lastError) {
        sendResponse({ ok: false, message: chrome.runtime.lastError.message, zoom: currentZoom });
        return;
      }
      chrome.tabs.getZoom(tab.id, (appliedZoom) => {
        if (chrome.runtime.lastError) {
          sendResponse({ ok: false, message: chrome.runtime.lastError.message, zoom: currentZoom });
          return;
        }
        sendResponse({ ok: Math.abs(appliedZoom - nextZoom) < 0.001, zoom: appliedZoom });
      });
    });
    if (chrome.tabs.setZoomSettings) {
      chrome.tabs.setZoomSettings(tab.id, { mode: "automatic", scope: "per-tab" }, () => {
        if (chrome.runtime.lastError) {
          sendResponse({ ok: false, message: chrome.runtime.lastError.message, zoom: currentZoom });
          return;
        }
        apply();
      });
    } else {
      apply();
    }
  });
}

function reportDownloadSnapshot(snapshot) {
  if (!snapshot?.ok || !Array.isArray(snapshot.downloads)) return snapshot;
  const active = snapshot.downloads.filter((item) => item.state === "in_progress");
  logEvent("downloads_snapshot", {
    activeDownloads: active.map((item) => ({
      id: item.id,
      filename: item.filename,
      bytesReceived: item.bytesReceived,
      totalBytes: item.totalBytes,
      paused: item.paused,
    })),
  });
  return snapshot;
}

function refreshDownloadTelemetry() {
  if (downloadTelemetryPromise) return downloadTelemetryPromise;
  if (Date.now() - downloadTelemetryAt < 1000) return Promise.resolve(null);
  downloadTelemetryPromise = downloadStatus().then(reportDownloadSnapshot).finally(() => {
    downloadTelemetryAt = Date.now();
    downloadTelemetryPromise = null;
  });
  return downloadTelemetryPromise;
}

async function downloadStatus() {
  try {
    // Query active files separately so long transfers cannot fall out of a
    // limited list of recent downloads. Chromium persists this across worker
    // restarts and page navigation; no background timer or in-memory counter.
    const [active, recent] = await Promise.all([
      chrome.downloads.search({ state: "in_progress" }),
      chrome.downloads.search({ orderBy: ["-startTime"], limit: 20, startedAfter: new Date(Date.now() - 86400000).toISOString() }),
    ]);
    const items = new Map([...recent, ...active].map((item) => [item.id, item]));
    return {
      ok: true,
      downloads: [...items.values()].map((item) => ({
        id: item.id,
        filename: safeFilename(item),
        state: item.state,
        paused: Boolean(item.paused),
        bytesReceived: item.bytesReceived,
        totalBytes: item.totalBytes,
        startTime: item.startTime,
        endTime: item.endTime,
        error: item.error || "",
      })),
    };
  } catch (_error) {
    return { ok: false, downloads: [] };
  }
}

function notifyDownloadStatus() {
  // This is the dedicated kiosk profile. Inform its top-level website views;
  // byte progress is polled because downloads.onChanged does not emit it.
  chrome.tabs?.query({ url: ["http://*/*", "https://*/*"] }, (tabs) => {
    for (const tab of tabs || []) {
      chrome.tabs.sendMessage(tab.id, { type: MESSAGE_DOWNLOAD_STATUS }, { frameId: 0 }, () => {
        void chrome.runtime.lastError; // A navigating tab may not have a script yet.
      });
    }
  });
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message.type !== "string") {
    return false;
  }

  if (message.type === "launchpad-dismiss-kiosk") {
    dismissToLaunchpad(sender.tab);
    sendResponse({ ok: true });
    return false;
  }

  if (message.type === "launchpad-kiosk-zoom") {
    handleZoom(message, sender.tab, sendResponse);
    return true;
  }

  if (message.type === MESSAGE_DOWNLOAD_STATUS) {
    downloadStatus().then(sendResponse);
    return true;
  }

  if (message.type === "launchpad-audio-monitor") {
    postLocal(LAUNCHPAD_AUDIO_URL).then(sendResponse);
    return true;
  }

  if (message.type === MESSAGE_LOG) {
    logEvent(message.event || "client_event", message.fields || {});
    sendResponse({ ok: true });
    return false;
  }

  if (message.type === MESSAGE_AUDIO_VOLUME) {
    if (message.action === "get") {
      getLocal(LAUNCHPAD_AUDIO_VOLUME_URL).then(sendResponse);
    } else {
      postLocal(LAUNCHPAD_AUDIO_VOLUME_URL, {
        volume: message.volume,
        muted: message.muted,
        mode: message.mode,
      }).then(sendResponse);
    }
    return true;
  }

  if (message.type === MESSAGE_FAVORITE) {
    postLocal(LAUNCHPAD_FAVORITE_URL, {
      action: message.action || "status",
      url: message.url,
      title: message.title,
    }).then(sendResponse);
    return true;
  }

  if (message.type === "launchpad-system-osk") {
    const url = message.action === "show" ? LAUNCHPAD_OSK_SHOW_URL : LAUNCHPAD_OSK_HIDE_URL;
    postLocal(url).then(sendResponse);
    return true;
  }

  if (message.type === MESSAGE_FOOTSWITCH_POLL) {
    pollFootswitch(message.after, message.timeout).then(sendResponse);
    return true;
  }

  return false;
});

function reportWebkioskNavigation(details) {
  if (details.frameId !== 0) {
    return;
  }
  const url = String(details.url || "");
  if (!url || url.startsWith(LAUNCHPAD_HOME_URL)) {
    return;
  }
  // Navigation events are emitted by Chromium outside the page renderer. They
  // bridge normal full-page and SPA transitions while the next content-script
  // heartbeat is being installed.
  postLocal(LAUNCHPAD_LOG_URL, {
    category: "webkiosk-extension",
    event: "runtime_heartbeat",
    fields: { topFrame: true, source: "web-navigation", url },
  });
}

if (chrome.webNavigation) {
  // Keep site-created tabs and authentication popups in the kiosk experience.
  // Moving the actual tab preserves window.opener and popup messaging, unlike
  // reopening its URL in the source tab. Chromium cannot move tabs out of
  // popup windows, so make those fullscreen instead.
  chrome.webNavigation.onCreatedNavigationTarget?.addListener((details) => {
    chrome.tabs.get(details.sourceTabId, (source) => {
      if (chrome.runtime.lastError || !source) return;
      chrome.tabs.get(details.tabId, (target) => {
        if (chrome.runtime.lastError || !target || target.windowId === source.windowId) return;
        chrome.windows.update(target.windowId, { state: "fullscreen" }, () => {
          if (chrome.runtime.lastError) {
            logEvent("popup_fullscreen_failed", { error: chrome.runtime.lastError.message });
          }
        });
        chrome.tabs.move(target.id, { windowId: source.windowId, index: -1 }, (moved) => {
          if (chrome.runtime.lastError || !moved) return;
          chrome.tabs.update(target.id, { active: true }, () => {
            if (chrome.runtime.lastError) return;
            chrome.windows.update(source.windowId, { focused: true }, () => {
              void chrome.runtime.lastError;
            });
          });
        });
      });
    });
  });
  chrome.webNavigation.onBeforeNavigate.addListener(reportWebkioskNavigation);
  chrome.webNavigation.onCommitted.addListener((details) => {
    reportWebkioskNavigation(details);
    if (details.frameId !== 0) return;
    let origin;
    try {
      origin = new URL(details.url).origin;
    } catch (_error) {
      return;
    }
    if (["http://127.0.0.1:8764", "http://localhost:8764"].includes(origin)) {
      // Back can restore Launchpad from the page cache without mounting its
      // React UI again. Release the website lease just as the home bar does.
      postLocal(LAUNCHPAD_KIOSK_HOME_URL, { source: "browser-navigation", url: details.url });
    }
  });
  chrome.webNavigation.onCompleted.addListener(reportWebkioskNavigation);
  chrome.webNavigation.onHistoryStateUpdated.addListener(reportWebkioskNavigation);
}

if (chrome.webNavigation?.onErrorOccurred) {
  chrome.webNavigation.onErrorOccurred.addListener((details) => {
    if (details.frameId !== 0 || details.error === "net::ERR_ABORTED") {
      return;
    }
    const failedUrl = String(details.url || "");
    if (failedUrl.startsWith(LAUNCHPAD_HOME_URL)) {
      return;
    }
    logEvent("navigation_failed", {
      tabId: details.tabId,
      url: failedUrl,
      error: details.error || "",
    });
    chrome.tabs.get(details.tabId, (tab) => {
      if (chrome.runtime.lastError || !tab) {
        return;
      }
      dismissToLaunchpad(tab);
    });
  });
}

if (chrome.downloads?.onDeterminingFilename) {
  if (chrome.downloads.onCreated) {
    chrome.downloads.onCreated.addListener((downloadItem) => {
      notifyDownloadStatus();
      logEvent("download_created", {
        id: downloadItem.id,
        filename: downloadItem.filename,
        url: downloadItem.finalUrl || downloadItem.url || "",
        mime: downloadItem.mime,
        state: downloadItem.state || "in_progress",
      });
    });
  }
  if (chrome.downloads.onChanged) {
    chrome.downloads.onChanged.addListener((delta) => {
      if (delta.state || delta.filename || delta.error || delta.paused) notifyDownloadStatus();
      if (delta.state?.current || delta.filename?.current || delta.error?.current || delta.paused) {
        logEvent("download_changed", {
          id: delta.id,
          state: delta.state?.current || "",
          filename: delta.filename?.current || "",
          error: delta.error?.current || "",
          paused: delta.paused?.current,
        });
      }
      if (delta.bytesReceived || delta.totalBytes) void refreshDownloadTelemetry();
    });
  }
  chrome.downloads.onDeterminingFilename.addListener((downloadItem, suggest) => {
    const synchronousFilename = routedDownloadFilenameSync(downloadItem);
    if (synchronousFilename) {
      logEvent("download_route_sync", {
        id: downloadItem.id,
        originalFilename: downloadItem.filename,
        url: downloadItem.finalUrl || downloadItem.url || "",
        mime: downloadItem.mime,
        routedFilename: synchronousFilename,
        source: isTone3000Download(downloadItem) ? "t3k" : "other",
      });
      suggest({ filename: synchronousFilename, conflictAction: "uniquify" });
      return false;
    }

    return false;
  });
  logEvent("downloads_listener_registered", {});
  void refreshDownloadTelemetry();
  if (chrome.alarms) {
    chrome.alarms.create(DOWNLOAD_WATCH_ALARM, { periodInMinutes: DOWNLOAD_WATCH_MINUTES });
    chrome.alarms.onAlarm.addListener((alarm) => {
      if (alarm.name === DOWNLOAD_WATCH_ALARM) void refreshDownloadTelemetry();
    });
  }
} else {
  logEvent("downloads_listener_unavailable", {
    hasDownloadsApi: Boolean(chrome.downloads),
  });
}

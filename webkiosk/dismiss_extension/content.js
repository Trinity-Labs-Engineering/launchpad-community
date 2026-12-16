(() => {
  const LAUNCHPAD_BASE_URL = "http://127.0.0.1:8764";
  const LAUNCHPAD_HOME_URL = `${LAUNCHPAD_BASE_URL}/`;
  const LAUNCHPAD_ORIGINS = new Set([LAUNCHPAD_BASE_URL, "http://localhost:8764"]);
  if (LAUNCHPAD_ORIGINS.has(window.location.origin)) {
    return;
  }

  const DEFAULT_ZOOM = 2;
  const TOOLBAR_HEIGHT = 108;
  const COLLAPSED_TOOLBAR_HEIGHT = 64;
  const DOWNLOAD_STATUS_HEIGHT = 56;
  const { addressUrl, downloadProgress, formatBytes, downloadFailureAdvice } = globalThis.LaunchpadBrowserUtils;
  const MESSAGE_DISMISS = "launchpad-dismiss-kiosk";
  const MESSAGE_ZOOM = "launchpad-kiosk-zoom";
  const MESSAGE_SYSTEM_OSK = "launchpad-system-osk";
  const MESSAGE_AUDIO_MONITOR = "launchpad-audio-monitor";
  const MESSAGE_AUDIO_VOLUME = "launchpad-audio-volume";
  const MESSAGE_FAVORITE = "launchpad-website-favorite";
  const MESSAGE_FOOTSWITCH_POLL = "launchpad-footswitch-poll";
  const MESSAGE_DOWNLOAD_CHOICE = "launchpad-download-choice";
  const MESSAGE_DOWNLOAD_STATUS = "launchpad-download-status";
  const MESSAGE_LOG = "launchpad-log";
  const DOWNLOAD_CHOICE_TIMEOUT_MS = 58000;

  let footswitchPressedSwitches = new Set();
  let footswitchPolling = false;
  let footswitchPollGeneration = 0;
  let footswitchLastSequence = 0;
  let dismissed = false;
  let controlsVisible = true;
  let openPanel = "";
  let favoriteSaved = false;
  let currentZoom = DEFAULT_ZOOM;
  let audioVolume = 88;
  let audioMuted = false;
  let audioMode = "mono";
  let downloadChoiceHost = null;
  let runtimeHeartbeatTimer = 0;
  let controlsIntegrityTimer = 0;
  let scrollPositions = new WeakMap();
  let lastScrollTarget = null;
  let scrollTravel = 0;
  let pageUrl = window.location.href;
  let layoutScrollPending = false;
  let layoutScrollFrame = 0;
  let pageLayoutInstalled = false;
  const pinnedElements = new WeakMap();
  let addressEditing = false;
  let downloadStatusVisible = false;
  let downloadPollTimer = 0;
  let downloadPollPending = false;
  let downloadPolling = false;
  let downloadStates = new Map();
  let downloadItems = [];
  let downloadNotice = null;
  let multiTouchBlocked = false;

  const isKioskControlEvent = (event) => (
    event.composedPath?.().some((target) => (
      target instanceof Element
      && (
        target.id === "launchpad-kiosk-controls"
        || target.id === "launchpad-kiosk-keyboard"
        || target.id === "launchpad-download-choice"
      )
    )) || false
  );

  const localJson = async (path, options = {}) => {
    const response = await fetch(`${LAUNCHPAD_BASE_URL}${path}`, {
      cache: "no-store",
      ...options,
      headers: {
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
      },
    });
    return response.json().catch(() => ({ ok: response.ok }));
  };

  const postLocalJson = (path, body = {}) => localJson(path, {
    method: "POST",
    body: JSON.stringify(body),
  });

  const localResponseForMessage = async (message) => {
    if (!message || typeof message.type !== "string") {
      return null;
    }
    if (message.type === MESSAGE_DISMISS) {
      return postLocalJson("/api/kiosk/home", {
        source: "content-script",
        url: window.location.href,
      });
    }
    if (message.type === MESSAGE_LOG) {
      return postLocalJson("/api/log", {
        category: "webkiosk-extension",
        event: message.event || "client_event",
        fields: message.fields || {},
      });
    }
    if (message.type === MESSAGE_AUDIO_MONITOR) {
      return postLocalJson("/api/audio/ensure");
    }
    if (message.type === MESSAGE_AUDIO_VOLUME) {
      if (message.action === "get") {
        return localJson("/api/audio/volume");
      }
      return postLocalJson("/api/audio/volume", {
        volume: message.volume,
        muted: message.muted,
        mode: message.mode,
      });
    }
    if (message.type === MESSAGE_FAVORITE) {
      return postLocalJson("/api/websites/favorite", {
        action: message.action || "status",
        url: message.url,
        title: message.title,
      });
    }
    if (message.type === MESSAGE_FOOTSWITCH_POLL) {
      const params = new URLSearchParams();
      params.set("after", String(Number.isFinite(Number(message.after)) ? Number(message.after) : 0));
      params.set("timeout", String(Number.isFinite(Number(message.timeout)) ? Number(message.timeout) : 25));
      return localJson(`/api/footswitch/poll?${params.toString()}`);
    }
    if (message.type === MESSAGE_SYSTEM_OSK) {
      return postLocalJson(message.action === "show" ? "/api/osk/show" : "/api/osk/hide");
    }
    return null;
  };

  const sendMessage = (message) => new Promise((resolve) => {
    let settled = false;
    const settle = (response) => {
      if (settled) {
        return;
      }
      settled = true;
      resolve(response || {});
    };
    const fallback = () => {
      localResponseForMessage(message)
        .then((response) => settle(response || {}))
        .catch((error) => settle({ ok: false, message: String(error) }));
    };

    const timer = window.setTimeout(fallback, 700);
    try {
      chrome.runtime.sendMessage(message, (response) => {
        if (settled) {
          return;
        }
        window.clearTimeout(timer);
        if (chrome.runtime.lastError || !response || Object.keys(response).length === 0) {
          fallback();
          return;
        }
        settle(response);
      });
    } catch (_error) {
      window.clearTimeout(timer);
      fallback();
    }
  });

  const logEvent = (event, fields = {}) => {
    sendMessage({
      type: MESSAGE_LOG,
      event,
      fields: {
        url: window.location.href,
        topFrame: window.top === window,
        ...fields,
      },
    });
  };

  const dismissKiosk = () => {
    if (dismissed) {
      return;
    }
    dismissed = true;
    logEvent("dismiss_requested");
    let navigated = false;
    const returnHome = () => {
      if (navigated) {
        return;
      }
      navigated = true;
      window.location.assign(LAUNCHPAD_HOME_URL);
    };
    sendMessage({ type: MESSAGE_DISMISS }).then((response) => {
      if (!response?.ok) {
        returnHome();
      }
    });
    window.setTimeout(returnHome, 250);
  };

  const rootScroller = () => (
    document.scrollingElement
    || document.documentElement
    || document.body
  );

  const scrollMetrics = () => {
    const scroller = rootScroller();
    const viewport = window.innerHeight || scroller.clientHeight || 1;
    const scrollHeight = Math.max(scroller.scrollHeight || 0, document.body?.scrollHeight || 0, viewport);
    const maxScroll = Math.max(0, scrollHeight - viewport);

    return {
      scroller,
      viewport,
      scrollTop: window.scrollY || scroller.scrollTop || 0,
      maxScroll,
    };
  };

  const isRootScrollTarget = (target) => (
    target === rootScroller()
    || target === document.documentElement
    || target === document.body
  );

  const isScrollableElement = (element) => {
    if (!(element instanceof HTMLElement)) {
      return false;
    }
    const style = window.getComputedStyle(element);
    const overflowY = style.overflowY || style.overflow;
    return ["auto", "scroll"].includes(overflowY) && element.scrollHeight - element.clientHeight > 4;
  };

  const visibleArea = (element) => {
    const rect = element.getBoundingClientRect();
    const width = Math.max(0, Math.min(rect.right, window.innerWidth) - Math.max(rect.left, 0));
    const height = Math.max(0, Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0));
    return width * height;
  };

  const activeScrollableAncestor = () => {
    let current = document.activeElement;
    while (current && current !== document.body && current !== document.documentElement) {
      if (isScrollableElement(current)) {
        return current;
      }
      current = current.parentElement;
    }
    return null;
  };

  const fallbackScrollableElement = () => {
    const candidates = Array.from(document.querySelectorAll("*"))
      .filter(isScrollableElement)
      .filter((element) => visibleArea(element) > 12000)
      .sort((left, right) => visibleArea(right) - visibleArea(left));
    return candidates[0] || null;
  };

  const currentScrollTarget = () => {
    const root = scrollMetrics();
    if (root.maxScroll > 0) {
      return root.scroller;
    }
    return activeScrollableAncestor() || fallbackScrollableElement() || root.scroller;
  };

  const scrollMetricsForTarget = (target) => {
    if (!target || isRootScrollTarget(target)) {
      return scrollMetrics();
    }
    const viewport = target.clientHeight || 1;
    const scrollHeight = Math.max(target.scrollHeight || 0, viewport);
    const maxScroll = Math.max(0, scrollHeight - viewport);
    return {
      scroller: target,
      viewport,
      scrollTop: target.scrollTop || 0,
      maxScroll,
    };
  };

  const scrollTargetBy = (target, top) => {
    if (!target || isRootScrollTarget(target)) {
      window.scrollBy({ top, behavior: "smooth" });
      return;
    }
    target.scrollBy({ top, behavior: "smooth" });
  };

  const scrollByFootswitch = (direction) => {
    const target = currentScrollTarget();
    const { viewport, maxScroll } = scrollMetricsForTarget(target);
    if (maxScroll <= 0) {
      logEvent("footswitch_scroll_no_target", { direction, targetName: target?.tagName || "" });
      return;
    }

    logEvent("footswitch_scroll", { direction, targetName: target?.tagName || "", maxScroll });
    scrollTargetBy(target, direction * Math.max(180, viewport * 0.72));
  };

  const normaliseFootswitchEvent = (value) => {
    if (!value || typeof value !== "object") {
      return null;
    }
    const payload = value.params && typeof value.params === "object" ? value.params : value;
    const switchId = Number(payload.switchId ?? payload.switch);
    if (!Number.isInteger(switchId) || switchId < 1 || switchId > 5) {
      return null;
    }
    const action = String(payload.action || (payload.pressed ? "PRESS" : "RELEASE")).toUpperCase();
    return {
      switchId,
      pressed: typeof payload.pressed === "boolean" ? payload.pressed : action === "PRESS",
      action,
    };
  };

  const handleFootswitchMessage = (event) => {
    let parsed = null;
    if (typeof event?.data === "string") {
      try {
        parsed = JSON.parse(event.data);
      } catch (_error) {
        return;
      }
    } else {
      parsed = event;
    }

    const footswitchEvent = normaliseFootswitchEvent(parsed);
    if (!footswitchEvent) {
      return;
    }
    if (!footswitchEvent.pressed) {
      if (footswitchPressedSwitches.has(footswitchEvent.switchId)) {
        footswitchPressedSwitches.delete(footswitchEvent.switchId);
        return;
      }
    } else if (footswitchPressedSwitches.has(footswitchEvent.switchId)) {
      return;
    } else {
      footswitchPressedSwitches.add(footswitchEvent.switchId);
    }
    if (footswitchEvent.switchId === 1) {
      scrollByFootswitch(-1);
    } else if (footswitchEvent.switchId === 2) {
      scrollByFootswitch(1);
    }
  };

  const delay = (milliseconds) => new Promise((resolve) => {
    window.setTimeout(resolve, milliseconds);
  });

  const pollFootswitchEvents = async (generation) => {
    while (footswitchPolling && !dismissed && generation === footswitchPollGeneration) {
      const response = await sendMessage({
        type: MESSAGE_FOOTSWITCH_POLL,
        after: footswitchLastSequence,
        timeout: 25,
      });
      if (generation !== footswitchPollGeneration) return;

      if (Number.isFinite(Number(response?.nextSequence))) {
        footswitchLastSequence = Math.max(footswitchLastSequence, Number(response.nextSequence));
      }
      if (response?.event) {
        handleFootswitchMessage(response.event);
      }
      if (!response?.ok) {
        logEvent("footswitch_poll_error", { message: response?.message || "" });
        await delay(750);
      }
    }
  };

  const startFootswitchNavigation = () => {
    if (window.top !== window || footswitchPolling) {
      return;
    }

    footswitchPolling = true;
    logEvent("footswitch_poll_start");
    void pollFootswitchEvents(++footswitchPollGeneration);
  };

  window.addEventListener("pagehide", () => {
    footswitchPolling = false;
    footswitchPollGeneration += 1;
    window.clearInterval(runtimeHeartbeatTimer);
    window.clearInterval(controlsIntegrityTimer);
    runtimeHeartbeatTimer = 0;
    controlsIntegrityTimer = 0;
    downloadPolling = false;
    window.clearTimeout(downloadPollTimer);
  });

  const requestZoom = async (action, value) => {
    const response = await sendMessage({ type: MESSAGE_ZOOM, action, value });
    const zoomLabel = customSettingsQuery(".zoom-value");
    if (typeof response.zoom === "number" && response.zoom > 0) {
      currentZoom = response.zoom;
      const controlsHost = document.getElementById("launchpad-kiosk-controls");
      controlsHost?.style.setProperty("--kiosk-page-scale", String(1 / currentZoom));
      controlsHost?.style.setProperty("--kiosk-page-zoom", String(currentZoom));
      syncPageInset();
    }
    if (zoomLabel && typeof response.zoom === "number") {
      zoomLabel.textContent = `${Math.round(response.zoom * 100)}%`;
    }
    return response;
  };

  const speakerIcon = (muted) => muted
    ? `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9H4z" fill="currentColor"/><path d="M17 9l4 4m0-4l-4 4" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>`
    : `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9H4z" fill="currentColor"/><path d="M16 8c1.2 1 1.8 2.3 1.8 4s-.6 3-1.8 4M18.8 5.5c2.1 1.8 3.2 4 3.2 6.5s-1.1 4.7-3.2 6.5" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round"/></svg>`;

  const syncAudioControls = (payload = {}) => {
    const volumeValue = Number(payload.volume);
    if (Number.isFinite(volumeValue)) {
      audioVolume = Math.max(0, Math.min(100, Math.round(volumeValue)));
    }
    if (typeof payload.muted === "boolean") {
      audioMuted = payload.muted;
    }
    if (payload.mode === "mono" || payload.mode === "stereo") {
      audioMode = payload.mode;
    }

    const slider = customSettingsQuery(".audio-slider");
    const value = customSettingsQuery(".audio-value");
    const mute = customSettingsQuery(".mute");
    const audioButton = customSettingsQuery(".audio");
    const available = payload.ok !== false;
    if (slider) {
      slider.value = String(audioVolume);
      slider.setAttribute("aria-valuenow", String(audioVolume));
      slider.disabled = !available;
    }
    if (value) {
      value.textContent = available ? `${audioVolume}%` : "--";
    }
    if (mute) {
      mute.innerHTML = speakerIcon(audioMuted);
      mute.setAttribute("aria-pressed", String(audioMuted));
      mute.setAttribute("aria-label", audioMuted ? "Unmute audio" : "Mute audio");
      mute.disabled = !available;
    }
    if (audioButton) {
      audioButton.innerHTML = speakerIcon(audioMuted);
      audioButton.setAttribute("aria-label", audioMuted ? "Audio controls (muted)" : "Audio controls");
    }
    customSettingsQueryAll("[data-audio-mode]").forEach((button) => {
      const selected = button.dataset.audioMode === audioMode;
      button.setAttribute("aria-pressed", String(selected));
      button.disabled = !available;
    });
  };

  const requestAudioVolume = async (action, updates = {}) => {
    const response = await sendMessage({ type: MESSAGE_AUDIO_VOLUME, action, ...updates });
    syncAudioControls(response);
    return response;
  };

  const showDownloadChoice = (download) => new Promise((resolve) => {
    downloadChoiceHost?.remove();
    downloadChoiceHost = document.createElement("div");
    downloadChoiceHost.id = "launchpad-download-choice";
    const shadow = downloadChoiceHost.attachShadow({ mode: "open" });
    const filename = escapeHtml(download?.filename || "download.wav");
    logEvent("download_choice_shown", {
      downloadId: download?.downloadId,
      filename: download?.filename || "",
    });
    shadow.innerHTML = `
      <style>
        :host {
          position: fixed;
          inset: 0;
          z-index: 2147483647;
          display: grid;
          place-items: center;
          padding: 1rem;
          background: rgba(0, 0, 0, 0.62);
          color-scheme: dark;
          font-family: Inter, Arial, Helvetica, sans-serif;
          pointer-events: auto;
        }

        .dialog {
          display: grid;
          gap: 1rem;
          width: min(30rem, calc(100vw - 2rem));
          padding: 1.15rem;
          border: 1px solid rgba(255, 255, 255, 0.2);
          border-radius: 0.8rem;
          background: rgba(16, 16, 16, 0.98);
          box-shadow: 0 1.2rem 3rem rgba(0, 0, 0, 0.5);
          color: #ececec;
        }

        h2,
        p {
          margin: 0;
        }

        h2 {
          font-size: 1.25rem;
          line-height: 1.15;
        }

        p {
          color: rgba(236, 236, 236, 0.72);
          font-size: 0.98rem;
          font-weight: 700;
          line-height: 1.35;
          overflow-wrap: anywhere;
        }

        .actions {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 0.65rem;
        }

        button {
          min-height: 3.3rem;
          border: 1px solid rgba(255, 255, 255, 0.16);
          border-radius: 0.7rem;
          background: rgba(255, 255, 255, 0.08);
          color: #ececec;
          font-size: 0.98rem;
          font-weight: 850;
          touch-action: manipulation;
        }

        button[data-destination="ir"] {
          border-color: rgba(255, 149, 0, 0.72);
          background: #ff9500;
          color: #111111;
        }
      </style>
      <section class="dialog" role="dialog" aria-modal="true" aria-label="Choose WAV download location">
        <h2>Save WAV</h2>
        <p>${filename}</p>
        <div class="actions">
          <button type="button" data-destination="ir">IR Library</button>
          <button type="button" data-destination="recordings">Recordings</button>
        </div>
      </section>
    `;
    let finished = false;
    const finish = (destination, reason) => {
      if (finished) {
        return;
      }
      finished = true;
      downloadChoiceHost?.remove();
      downloadChoiceHost = null;
      logEvent("download_choice_resolved", {
        downloadId: download?.downloadId,
        filename: download?.filename || "",
        destination,
        reason,
      });
      resolve({ ok: true, destination });
    };
    const timeout = window.setTimeout(() => finish("ir", "timeout"), DOWNLOAD_CHOICE_TIMEOUT_MS);
    shadow.querySelectorAll("[data-destination]").forEach((button) => {
      button.addEventListener("click", () => {
        window.clearTimeout(timeout);
        finish(button.getAttribute("data-destination") || "ir", "button");
      });
    });
    document.documentElement.appendChild(downloadChoiceHost);
    shadow.querySelector("[data-destination='ir']")?.focus?.();
  });

  const customSettingsQuery = (selector) => {
    const host = document.getElementById("launchpad-kiosk-controls");
    return host?.shadowRoot?.querySelector(selector) || null;
  };

  const customSettingsQueryAll = (selector) => {
    const host = document.getElementById("launchpad-kiosk-controls");
    return host?.shadowRoot?.querySelectorAll(selector) || [];
  };

  const syncPageInset = () => {
    const root = document.documentElement;
    if (!root) return;
    const height = (controlsVisible ? TOOLBAR_HEIGHT : COLLAPSED_TOOLBAR_HEIGHT)
      + (downloadStatusVisible ? DOWNLOAD_STATUS_HEIGHT : 0);
    const inset = `${height / currentZoom}px`;
    if (root.style.getPropertyValue("--launchpad-toolbar-inset") === inset) return;
    // Resizing the reserved space can trigger scroll anchoring. Do not mistake
    // those layout-generated scroll events for a change in reading direction.
    layoutScrollPending = true;
    root.setAttribute("data-launchpad-resizing", "");
    root.style.setProperty("--launchpad-toolbar-inset", inset);
    window.cancelAnimationFrame(layoutScrollFrame);
    layoutScrollFrame = window.requestAnimationFrame(() => {
      layoutScrollFrame = window.requestAnimationFrame(() => {
        layoutScrollPending = false;
        scrollTravel = 0;
        root.removeAttribute("data-launchpad-resizing");
      });
    });
  };

  const offsetPinnedElement = (element) => {
    if (!(element instanceof HTMLElement) || element === document.documentElement
      || element.closest("#launchpad-kiosk-controls, #launchpad-kiosk-keyboard, #launchpad-download-choice")) return;
    // Temporarily remove our rule to measure the site's own positioning. This
    // also lets responsive/class changes replace a previously measured inset.
    element.removeAttribute("data-launchpad-pinned");
    const style = window.getComputedStyle(element);
    const position = style.position;
    const top = style.top;
    const maxHeight = style.maxHeight === "none" ? "100dvh" : style.maxHeight;
    let viewportPinned = position === "fixed" || (position === "sticky" && top !== "auto");
    for (let parent = element.parentElement; viewportPinned && parent && parent !== document.documentElement; parent = parent.parentElement) {
      const ancestor = window.getComputedStyle(parent);
      if (position === "sticky") {
        viewportPinned = ["visible", "clip"].includes(ancestor.overflowY);
      } else {
        viewportPinned = ancestor.transform === "none" && ancestor.perspective === "none"
          && ancestor.filter === "none" && !/(layout|paint|strict|content)/.test(ancestor.contain)
          && !/(transform|perspective|filter)/.test(ancestor.willChange);
      }
    }
    if (viewportPinned) {
      const value = top === "auto" ? "0px" : top;
      if (element.style.getPropertyValue("--launchpad-original-top") !== value) {
        element.style.setProperty("--launchpad-original-top", value);
      }
      if (position === "fixed" && element.style.getPropertyValue("--launchpad-original-max-height") !== maxHeight) {
        element.style.setProperty("--launchpad-original-max-height", maxHeight);
      }
      element.setAttribute("data-launchpad-pinned", top === "auto" ? "bottom" : position);
    }
    pinnedElements.set(element, element.getAttribute("style"));
  };

  const refreshPageLayout = (node = document.documentElement) => {
    if (!node) return;
    offsetPinnedElement(node);
    node.querySelectorAll?.("*").forEach(offsetPinnedElement);
  };

  const installPageLayout = () => {
    if (pageLayoutInstalled || !document.documentElement || window.top !== window) return;
    pageLayoutInstalled = true;
    const root = document.documentElement;
    const capturePageSpacing = () => {
      root.removeAttribute("data-launchpad-browser");
      const style = window.getComputedStyle(root);
      root.style.setProperty("--launchpad-original-padding-top", style.paddingTop);
      root.style.setProperty("--launchpad-original-scroll-padding-top", style.scrollPaddingTop === "auto" ? "0px" : style.scrollPaddingTop);
      root.setAttribute("data-launchpad-browser", "");
      syncPageInset();
      refreshPageLayout();
    };
    capturePageSpacing();
    const observer = new MutationObserver((mutations) => {
      for (const mutation of mutations) {
        if (mutation.type === "childList") {
          mutation.addedNodes.forEach((node) => {
            if (node instanceof HTMLElement) refreshPageLayout(node);
          });
        } else if (mutation.target !== root && (
          mutation.attributeName !== "style"
          || pinnedElements.get(mutation.target) !== mutation.target.getAttribute("style")
        )) {
          refreshPageLayout(mutation.target);
        }
      }
    });
    observer.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style"] });
    document.addEventListener("DOMContentLoaded", capturePageSpacing, { once: true });
    window.addEventListener("load", capturePageSpacing, { once: true });
    window.addEventListener("resize", capturePageSpacing);
  };

  const syncSettingsState = () => {
    const host = document.getElementById("launchpad-kiosk-controls");
    if (!host?.shadowRoot) {
      return;
    }
    host.setAttribute("data-controls-visible", String(controlsVisible));
    syncPageInset();
    host.setAttribute("data-panel", openPanel);
    const toggle = host.shadowRoot.querySelector(".controls-toggle");
    toggle?.setAttribute("aria-label", "Show browser controls");
    toggle?.setAttribute("aria-hidden", String(controlsVisible));
    if (toggle) toggle.tabIndex = controlsVisible ? -1 : 0;
    host.shadowRoot.querySelector(".toolbar")?.setAttribute("aria-hidden", String(!controlsVisible));
    host.shadowRoot.querySelectorAll(".toolbar button").forEach((button) => {
      button.setAttribute("aria-hidden", String(!controlsVisible));
      button.tabIndex = controlsVisible ? 0 : -1;
    });
    host.querySelector(".page-address")?.setAttribute("tabindex", controlsVisible ? "0" : "-1");
    const favorite = host.shadowRoot.querySelector(".favorite");
    favorite?.setAttribute("data-saved", String(favoriteSaved));
    favorite?.setAttribute("aria-pressed", String(favoriteSaved));
    favorite?.setAttribute("aria-label", favoriteSaved ? "Page is available in Websites" : "Add page to Websites");
    host.shadowRoot.querySelector(".settings")?.setAttribute("aria-expanded", String(openPanel === "settings"));
    host.shadowRoot.querySelector(".audio")?.setAttribute("aria-expanded", String(openPanel === "audio"));
    host.shadowRoot.querySelectorAll(".dialog").forEach((panel) => {
      panel.setAttribute("data-open", String(panel.getAttribute("data-panel") === openPanel));
    });
  };

  const setOpenPanel = (panel) => {
    openPanel = openPanel === panel ? "" : panel;
    controlsVisible = true;
    syncSettingsState();
    if (openPanel === "settings") {
      requestZoom("get");
    } else if (openPanel === "audio") {
      requestAudioVolume("get");
    }
  };

  const setControlsVisible = (visible) => {
    controlsVisible = Boolean(visible);
    if (!controlsVisible) {
      openPanel = "";
    }
    syncSettingsState();
  };

  // Capture scrolls from both the document and nested site panels. Accumulate
  // movement in one direction so tiny scroll/trackpad changes do not flicker.
  const handlePageScroll = (event) => {
    if (isKioskControlEvent(event)) return;
    const target = event.target === document ? rootScroller() : event.target;
    if (!(target instanceof Element)) return;
    const { scrollTop, maxScroll } = scrollMetricsForTarget(target);
    const position = Math.max(0, Math.min(scrollTop, maxScroll));
    const previous = scrollPositions.get(target) ?? 0;
    scrollPositions.set(target, position);
    if (layoutScrollPending || openPanel || addressEditing || maxScroll <= 0) return;
    const delta = (position - previous) * currentZoom;
    if (target !== lastScrollTarget || Math.sign(delta) !== Math.sign(scrollTravel)) {
      scrollTravel = 0;
    }
    lastScrollTarget = target;
    scrollTravel += delta;
    if (position <= 2 || scrollTravel <= -18) {
      if (!controlsVisible) setControlsVisible(true);
      scrollTravel = 0;
    } else if (scrollTravel >= 48) {
      const focused = customSettingsQuery(".toolbar")?.contains(
        document.getElementById("launchpad-kiosk-controls")?.shadowRoot?.activeElement,
      );
      if (controlsVisible && !focused) setControlsVisible(false);
      scrollTravel = 0;
    }
  };

  const installHomeGesture = (button) => {
    let gesture = null;
    let suppressClick = false;
    const reset = () => {
      gesture = null;
      button.style.removeProperty("--home-travel");
    };
    button.addEventListener("pointerdown", (event) => {
      if (!event.isPrimary || event.button !== 0) return;
      suppressClick = false;
      gesture = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
      button.setPointerCapture(event.pointerId);
      event.stopPropagation();
    });
    button.addEventListener("pointermove", (event) => {
      if (gesture?.id !== event.pointerId) return;
      const dx = (event.clientX - gesture.x) * currentZoom;
      const dy = (gesture.y - event.clientY) * currentZoom;
      gesture.moved ||= Math.hypot(dx, dy) > 10;
      button.style.setProperty("--home-travel", `${Math.min(36, Math.max(0, dy))}px`);
    });
    button.addEventListener("pointerup", (event) => {
      if (gesture?.id !== event.pointerId) return;
      const dx = (event.clientX - gesture.x) * currentZoom;
      const dy = (gesture.y - event.clientY) * currentZoom;
      suppressClick = gesture.moved || Math.hypot(dx, dy) > 10;
      const exit = dy >= 48 && dy > Math.abs(dx) * 1.25;
      reset();
      if (button.hasPointerCapture(event.pointerId)) button.releasePointerCapture(event.pointerId);
      if (exit) dismissKiosk();
    });
    for (const name of ["pointercancel", "lostpointercapture"]) {
      button.addEventListener(name, () => {
        if (gesture) suppressClick = true;
        reset();
      });
    }
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      // Enter/Space still work after a cancelled touch gesture.
      if (!suppressClick || event.detail === 0) dismissKiosk();
      suppressClick = false;
    });
  };

  const showControlNotice = (message, tone = "ok") => {
    const notice = customSettingsQuery(".notice");
    if (!notice) {
      return;
    }
    notice.textContent = message;
    notice.setAttribute("data-tone", tone);
    notice.setAttribute("data-visible", "true");
    window.clearTimeout(Number(notice.getAttribute("data-timeout") || 0));
    const timeout = window.setTimeout(() => notice.setAttribute("data-visible", "false"), 2400);
    notice.setAttribute("data-timeout", String(timeout));
  };

  const requestFavorite = async (action) => {
    const response = await sendMessage({
      type: MESSAGE_FAVORITE,
      action,
      url: window.location.href,
      title: document.title,
    });
    if (response?.ok) {
      favoriteSaved = Boolean(response.favorited);
      syncSettingsState();
      if (action !== "status") {
        showControlNotice(response.message || (favoriteSaved ? "Added to Websites." : "Removed from Websites."));
        logEvent("favorite_requested", {
          action,
          added: Boolean(response.added),
          removed: Boolean(response.removed),
        });
      }
    } else if (action !== "status") {
      showControlNotice(response?.message || "Unable to update Websites.", "error");
    }
    return response;
  };

  const installAddressInput = (host) => {
    // A slotted light-DOM field remains a real input to the shared OSK's
    // document-level focus/pointer listeners, rather than a retargeted shadow
    // host. Its real form also supports OSK Enter and physical keyboards.
    const form = document.createElement("form");
    form.slot = "address";
    form.className = "launchpad-address-form";
    form.noValidate = true;
    form.setAttribute("data-osk-persistent", "true");
    form.setAttribute("data-osk-keep-controls", "true");
    form.setAttribute("data-osk-layout", "overlay");
    form.innerHTML = `
      <input class="page-address" type="text" inputmode="url" enterkeyhint="go"
        aria-label="Website address or search" placeholder="Search or enter address"
        autocomplete="off" autocapitalize="off" spellcheck="false" />
      <button class="address-go" type="submit" aria-label="Go to address">Go</button>
      <button class="address-cancel" type="button" aria-label="Cancel address editing">Cancel</button>
    `;
    const address = form.querySelector("input");
    address.value = window.location.href;
    const finishEditing = () => {
      addressEditing = false;
      host.removeAttribute("data-address-editing");
      address.value = window.location.href;
      address.removeAttribute("aria-invalid");
      document.dispatchEvent(new Event("artemis-os:osk-dismiss"));
    };
    address.addEventListener("focus", () => {
      if (addressEditing) return;
      addressEditing = true;
      host.setAttribute("data-address-editing", "true");
      setOpenPanel("");
      window.requestAnimationFrame(() => address.select());
    });
    address.addEventListener("input", () => address.removeAttribute("aria-invalid"));
    address.addEventListener("keydown", (event) => {
      event.stopPropagation();
      if (event.key === "Escape") {
        event.preventDefault();
        finishEditing();
      }
    });
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      event.stopPropagation();
      try {
        const destination = addressUrl(address.value);
        finishEditing();
        window.location.assign(destination);
      } catch (error) {
        address.setAttribute("aria-invalid", "true");
        showControlNotice(error.message, "error");
        address.focus();
      }
    });
    form.querySelector(".address-cancel").addEventListener("click", finishEditing);
    // Tapping the website or hiding the OSK ends editing after the button's
    // click, so the form does not shrink out from under Go/Cancel mid-tap.
    form.addEventListener("focusout", () => window.setTimeout(() => {
      if (addressEditing && !form.contains(document.activeElement)) finishEditing();
    }, 0));
    host.appendChild(form);
  };

  const renderDownloadStatus = (downloads) => {
    downloadItems = downloads;
    const now = Date.now();
    for (const item of downloads) {
      const previous = downloadStates.get(item.id);
      const ended = Date.parse(item.endTime || "");
      if (["complete", "interrupted"].includes(item.state) && previous !== item.state
        && (previous === "in_progress" || ended > now - 10000)) {
        downloadNotice = { item, until: item.state === "interrupted" ? Infinity : previous === "in_progress" ? now + 10000 : ended + 10000 };
      }
    }
    downloadStates = new Map(downloads.map((item) => [item.id, item.state]));
    const progress = downloadProgress(downloads);
    const terminal = downloadNotice?.until > now ? downloadNotice.item : null;
    const visible = progress.active.length > 0 || Boolean(terminal);
    const host = document.getElementById("launchpad-kiosk-controls");
    const banner = host?.shadowRoot?.querySelector(".download-status");
    if (!banner) return;
    downloadStatusVisible = visible;
    host.setAttribute("data-download-visible", String(visible));
    syncPageInset();
    banner.hidden = !visible;
    if (!visible) return;
    const active = progress.active.length;
    const status = active ? (progress.paused ? "Download paused" : active === 1 ? "Downloading" : `Downloading ${active} files`)
      : terminal.state === "complete" ? "Download complete"
        : terminal.error === "USER_CANCELED" ? "Download cancelled" : "Download interrupted";
    banner.querySelector(".download-label").textContent = status;
    banner.querySelector(".download-detail").textContent = active
      ? terminal ? `${terminal.filename} · ${terminal.state === "complete" ? "Download complete" : terminal.error === "USER_CANCELED" ? "Download cancelled" : "Download interrupted"}`
        : `${active === 1 ? `${progress.active[0].filename} · ` : ""}${formatBytes(progress.received)}${progress.percent === null ? "" : ` / ${formatBytes(progress.total)}`}`
      : terminal.state === "interrupted" ? `${terminal.filename} · ${downloadFailureAdvice(terminal.error)}` : terminal.filename;
    banner.querySelector(".download-percent").textContent = active
      ? (progress.percent === null ? "…" : `${progress.percent}%`) : terminal.state === "complete" ? "✓" : "!";
    banner.setAttribute("data-state", active ? "active" : terminal.state);
    const meter = banner.querySelector("progress");
    meter.setAttribute("aria-label", status);
    if (active && progress.percent === null) meter.removeAttribute("value");
    else meter.value = active ? progress.percent : terminal.state === "complete" ? 100 : 0;
    banner.querySelector(".download-dismiss").hidden = active > 0;
    // Announce state changes, not each byte/percentage update.
    const announcement = banner.querySelector(".download-announcement");
    if (announcement.textContent !== status) announcement.textContent = status;
  };

  const pollDownloadStatus = async () => {
    if (!downloadPolling || downloadPollPending) return;
    window.clearTimeout(downloadPollTimer);
    downloadPollPending = true;
    try {
      const response = await sendMessage({ type: MESSAGE_DOWNLOAD_STATUS });
      if (downloadPolling && response?.ok && Array.isArray(response.downloads)) renderDownloadStatus(response.downloads);
    } finally {
      downloadPollPending = false;
      if (downloadPolling) downloadPollTimer = window.setTimeout(pollDownloadStatus, 1000);
    }
  };

  const startDownloadStatus = () => {
    downloadPolling = true;
    void pollDownloadStatus();
  };

  const installKioskControls = () => {
    if (
      window.top !== window
      || !document.documentElement
      || document.getElementById("launchpad-kiosk-controls")
    ) {
      return;
    }

    const host = document.createElement("div");
    host.id = "launchpad-kiosk-controls";
    host.setAttribute("data-controls-visible", String(controlsVisible));
    const shadow = host.attachShadow({ mode: "open" });
    shadow.innerHTML = `
      <style>
        :host {
          all: initial;
          position: fixed;
          inset: 0;
          z-index: 2147483647;
          zoom: var(--kiosk-page-scale, 1);
          color-scheme: dark;
          pointer-events: none;
          user-select: none;
          -webkit-user-select: none;
          font-family: Inter, Arial, Helvetica, sans-serif;
        }

        * {
          box-sizing: border-box;
        }

        button {
          font: inherit;
        }

        .toolbar {
          position: fixed;
          inset: 0 0 auto;
          display: flex;
          align-items: center;
          gap: 8px;
          height: ${TOOLBAR_HEIGHT}px;
          padding: 6px max(16px, env(safe-area-inset-right)) 6px max(16px, env(safe-area-inset-left));
          background: #16181c;
          backdrop-filter: blur(18px);
          border-bottom: 1px solid rgba(255, 255, 255, 0.12);
          box-shadow: 0 3px 16px rgba(0, 0, 0, 0.18);
          color: #f3f4f6;
          pointer-events: auto;
          transition: opacity 180ms ease, transform 180ms ease, visibility 180ms ease;
        }

        .toolbar button {
          display: grid;
          place-items: center;
          flex: 0 0 88px;
          width: 88px;
          height: 88px;
          padding: 20px;
          border: 0;
          border-radius: 10px;
          background: transparent;
          color: inherit;
          cursor: pointer;
          touch-action: manipulation;
        }

        .toolbar button:hover,
        .toolbar button:active {
          background: rgba(255, 255, 255, 0.1);
        }

        button:focus-visible {
          outline: 2px solid #ff9500;
          outline-offset: -3px;
        }

        .toolbar svg,
        .controls-toggle svg {
          width: 44px;
          height: 44px;
          stroke: currentColor;
          stroke-width: 2;
          fill: none;
          stroke-linecap: round;
          stroke-linejoin: round;
        }

        .address-slot {
          flex: 1 1 auto;
          min-width: 0;
          margin: 0 16px;
        }

        :host([data-address-editing="true"]) .toolbar > button {
          display: none;
        }

        .download-status {
          position: fixed;
          top: ${TOOLBAR_HEIGHT}px;
          left: 0;
          right: 0;
          height: ${DOWNLOAD_STATUS_HEIGHT}px;
          display: flex;
          align-items: center;
          gap: 12px;
          padding: 4px 16px 8px;
          background: #16181c;
          color: #f3f4f6;
          pointer-events: auto;
        }

        .download-status[hidden], .download-dismiss[hidden] { display: none; }
        :host([data-controls-visible="false"]) .download-status { top: ${COLLAPSED_TOOLBAR_HEIGHT}px; }
        .download-text { flex: 1; min-width: 0; }
        .download-label { font-size: 20px; line-height: 24px; }
        .download-detail { font-size: 16px; line-height: 20px; color: #c4c7cb; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .download-percent { font-size: 24px; font-variant-numeric: tabular-nums; }
        .download-status[data-state="complete"] .download-percent { color: #86efac; }
        .download-status[data-state="interrupted"] .download-percent { color: #fda4af; }
        .download-dismiss { width: 44px; height: 44px; border: 0; background: transparent; color: inherit; font-size: 32px; cursor: pointer; touch-action: manipulation; }
        .download-status progress { position: absolute; bottom: 0; left: 0; width: 100%; height: 4px; border: 0; accent-color: #ff9500; }
        .download-status progress::-webkit-progress-bar { background: #34373c; }
        .download-status progress::-webkit-progress-value { background: #ff9500; }
        .download-status[data-state="complete"] progress::-webkit-progress-value { background: #86efac; }
        .download-announcement { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }

        .favorite[data-saved="true"] {
          color: #fb7185;
        }

        .favorite[data-saved="true"] svg {
          fill: currentColor;
        }

        .settings[aria-expanded="true"],
        .audio[aria-expanded="true"] {
          background: rgba(249, 115, 22, 0.2);
          color: #ffb661;
        }

        :host([data-controls-visible="false"]) .toolbar {
          opacity: 0;
          visibility: hidden;
          pointer-events: none;
          transform: translateY(-100%);
        }

        :host::before {
          content: "";
          position: fixed;
          inset: 0 0 auto;
          height: ${COLLAPSED_TOOLBAR_HEIGHT}px;
          background: #16181c;
        }

        .controls-toggle {
          position: fixed;
          top: 0;
          left: 50%;
          display: grid;
          place-items: center;
          width: 128px;
          height: ${COLLAPSED_TOOLBAR_HEIGHT}px;
          padding: 0;
          border: 1px solid rgba(255, 255, 255, 0.18);
          border-top: 0;
          border-radius: 0 0 14px 14px;
          background: rgba(22, 24, 28, 0.9);
          color: #f3f4f6;
          pointer-events: auto;
          touch-action: manipulation;
          cursor: pointer;
          transform: translateX(-50%);
          transition: opacity 180ms ease, visibility 180ms ease;
        }

        :host([data-controls-visible="true"]) .controls-toggle {
          opacity: 0;
          visibility: hidden;
          pointer-events: none;
        }

        .home-indicator {
          position: fixed;
          z-index: 2;
          left: 50%;
          bottom: 0;
          display: grid;
          place-items: center;
          width: min(180px, calc(40vw * var(--kiosk-page-zoom, 1)));
          height: calc(28px + env(safe-area-inset-bottom));
          padding: 8px 20px calc(8px + env(safe-area-inset-bottom));
          border: 0;
          border-radius: 16px 16px 0 0;
          background: transparent;
          cursor: pointer;
          pointer-events: auto;
          touch-action: none;
          transform: translateX(-50%);
        }

        .home-line {
          width: 100%;
          height: 5px;
          border-radius: 999px;
          background: #fff;
          box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.5), 0 1px 6px rgba(0, 0, 0, 0.7);
          transform: translateY(calc(-1 * var(--home-travel, 0px)));
          pointer-events: none;
        }

        .home-indicator:active .home-line,
        .home-indicator:focus-visible .home-line {
          background: #ffb661;
        }

        @media (max-width: 560px) {
          .toolbar { gap: 0; padding-inline: 4px; }
          .address-slot { margin-inline: 2px; }
        }

        @media (prefers-reduced-motion: reduce) {
          *, *::before, *::after { transition: none !important; }
        }

        .scrim {
          position: fixed;
          inset: 0;
          background: rgba(0, 0, 0, 0.48);
          opacity: 0;
          visibility: hidden;
          pointer-events: none;
          transition: opacity 160ms ease, visibility 160ms ease;
        }

        :host([data-panel="settings"]) .scrim,
        :host([data-panel="audio"]) .scrim {
          opacity: 1;
          visibility: visible;
          pointer-events: auto;
        }

        .dialog {
          position: fixed;
          top: 50%;
          left: 50%;
          display: grid;
          gap: 16px;
          width: min(336px, calc(100vw * var(--kiosk-page-zoom, 1) - 32px));
          max-height: calc(100vh * var(--kiosk-page-zoom, 1) - 96px);
          overflow-y: auto;
          padding: 18px;
          border: 1px solid rgba(255, 255, 255, 0.18);
          border-radius: 16px;
          background: rgba(16, 16, 16, 0.96);
          box-shadow: 0 17.6px 40px rgba(0, 0, 0, 0.45);
          color: #ececec;
          pointer-events: auto;
          transform: translate(-50%, -46%) scale(0.96);
          opacity: 0;
          visibility: hidden;
          transition: opacity 160ms ease, transform 160ms ease, visibility 160ms ease;
        }

        .dialog[data-open="true"] {
          transform: translate(-50%, -50%) scale(1);
          opacity: 1;
          visibility: visible;
        }

        .dialog h2 {
          margin: 0;
          font-size: 18.4px;
        }

        .control-row {
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 7.2px;
        }

        .audio-row {
          display: grid;
          grid-template-columns: 48px minmax(0, 1fr) 64px;
          align-items: center;
          gap: 8.8px;
        }

        .audio-mode {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 7.2px;
        }

        .dialog button {
          min-height: 48px;
          border: 1px solid rgba(255, 255, 255, 0.16);
          border-radius: 12px;
          background: rgba(255, 255, 255, 0.08);
          color: #ececec;
          font-size: 15.2px;
          font-weight: 850;
        }

        .dialog button:active {
          transform: translateY(1px);
        }

        .dialog button[aria-pressed="true"] {
          border-color: rgba(255, 149, 0, 0.72);
          background: rgba(255, 149, 0, 0.22);
          color: #ffb661;
        }

        .mute {
          display: grid;
          place-items: center;
          padding: 0;
        }

        .mute svg {
          width: 23.2px;
          height: 23.2px;
        }

        .audio-slider {
          width: 100%;
          accent-color: #ff9500;
        }

        .zoom-value,
        .audio-value {
          display: grid;
          place-items: center;
          min-height: 48px;
          border: 1px solid rgba(255, 255, 255, 0.12);
          border-radius: 12px;
          background: rgba(0, 0, 0, 0.28);
          font-weight: 900;
        }

        .notice {
          position: fixed;
          left: 50%;
          top: ${TOOLBAR_HEIGHT + 10}px;
          max-width: calc(100vw * var(--kiosk-page-zoom, 1) - 32px);
          padding: 10.4px 14.4px;
          border: 1px solid rgba(134, 239, 172, 0.48);
          border-radius: 32px;
          background: rgba(20, 83, 45, 0.96);
          color: #dcfce7;
          font-size: 12.48px;
          font-weight: 800;
          pointer-events: none;
          opacity: 0;
          visibility: hidden;
          transform: translate(-50%, -8px);
          transition: opacity 160ms ease, transform 160ms ease, visibility 160ms ease;
        }

        .notice[data-visible="true"] {
          opacity: 1;
          visibility: visible;
          transform: translate(-50%, 0);
        }

        .notice[data-tone="error"] {
          border-color: rgba(253, 164, 175, 0.48);
          background: rgba(136, 19, 55, 0.96);
          color: #ffe4e6;
        }
      </style>
      <div class="scrim" aria-hidden="true"></div>
      <nav class="toolbar" aria-label="Browser controls">
        <button class="back" type="button" aria-label="Go back" title="Back">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 5-7 7 7 7"/></svg>
        </button>
        <button class="forward" type="button" aria-label="Go forward" title="Forward">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg>
        </button>
        <slot class="address-slot" name="address"></slot>
        <button class="reload" type="button" aria-label="Reload page" title="Reload">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 7v5h-5M20 12a8 8 0 1 0-2.3 5.7"/></svg>
        </button>
        <button class="favorite" type="button" aria-label="Add page to Websites" aria-pressed="false" title="Save Page">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8l1.1 1.1L12 21l7.8-7.5 1.1-1.1a5.5 5.5 0 0 0-.1-7.8Z"/></svg>
        </button>
        <button class="settings" type="button" aria-label="Zoom settings" aria-expanded="false" title="Zoom">
          <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m15 15 6 6M7 10h6M10 7v6"/></svg>
        </button>
        <button class="audio" type="button" aria-label="Audio controls" aria-expanded="false" title="Audio">${speakerIcon(false)}</button>
        <button class="hide-controls" type="button" aria-label="Hide browser controls" title="Hide Controls">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 14 6-6 6 6"/></svg>
        </button>
      </nav>
      <div class="download-status" hidden>
        <div class="download-text"><div class="download-label"></div><div class="download-detail"></div></div>
        <span class="download-percent"></span>
        <button class="download-dismiss" type="button" aria-label="Dismiss download status">×</button>
        <progress max="100" aria-label="Download progress"></progress>
        <span class="download-announcement" role="status" aria-live="polite"></span>
      </div>
      <button class="controls-toggle" type="button" aria-label="Show browser controls">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
      </button>
      <button class="home-indicator" type="button" aria-label="Return to Launchpad" title="Swipe up or tap to return to Launchpad">
        <span class="home-line" aria-hidden="true"></span>
      </button>
      <section class="dialog settings-dialog" data-panel="settings" data-open="false" aria-label="Zoom settings">
        <h2>Zoom</h2>
        <div class="control-row">
          <button type="button" data-zoom="out" aria-label="Zoom out">−</button>
          <div class="zoom-value">200%</div>
          <button type="button" data-zoom="in" aria-label="Zoom in">+</button>
        </div>
      </section>
      <section class="dialog audio-dialog" data-panel="audio" data-open="false" aria-label="Audio controls">
        <h2>Audio</h2>
        <div class="audio-mode" role="group" aria-label="Audio output mode">
          <button type="button" data-audio-mode="mono" aria-pressed="true">Mono</button>
          <button type="button" data-audio-mode="stereo" aria-pressed="false">Stereo</button>
        </div>
        <div class="audio-row">
          <button class="mute" type="button" aria-label="Mute audio" aria-pressed="false">${speakerIcon(false)}</button>
          <input class="audio-slider" type="range" min="0" max="100" value="88" aria-label="Audio volume" />
          <div class="audio-value">88%</div>
        </div>
      </section>
      <div class="notice" role="status" aria-live="polite" data-visible="false"></div>
    `;

    document.documentElement.appendChild(host);
    installPageLayout();

    host.style.setProperty("--kiosk-page-scale", String(1 / currentZoom));
    host.style.setProperty("--kiosk-page-zoom", String(currentZoom));
    installAddressInput(host);
    shadow.querySelector(".download-dismiss").addEventListener("click", () => {
      downloadNotice = null;
      renderDownloadStatus(downloadItems);
    });
    const homeButton = shadow.querySelector(".home-indicator");
    const settingsButton = shadow.querySelector(".settings");
    const audioButton = shadow.querySelector(".audio");
    const favoriteButton = shadow.querySelector(".favorite");
    const toggleButton = shadow.querySelector(".controls-toggle");

    if (!homeButton || !settingsButton || !audioButton || !favoriteButton || !toggleButton) {
      logEvent("controls_install_failed");
      host.remove();
      return;
    }

    installHomeGesture(homeButton);
    shadow.querySelector(".back").addEventListener("click", () => window.history.back());
    shadow.querySelector(".forward").addEventListener("click", () => window.history.forward());
    shadow.querySelector(".reload").addEventListener("click", () => window.location.reload());
    shadow.querySelector(".hide-controls").addEventListener("click", () => setControlsVisible(false));
    // Touch and mouse users can continue scrolling immediately after an action;
    // keep keyboard focus so tab navigation never hides a focused toolbar.
    shadow.querySelector(".toolbar").addEventListener("click", (event) => {
      if (event.detail > 0) shadow.activeElement?.blur();
    });
    settingsButton.addEventListener("click", () => setOpenPanel("settings"));
    audioButton.addEventListener("click", () => setOpenPanel("audio"));
    favoriteButton.addEventListener("click", () => requestFavorite(favoriteSaved ? "remove" : "add"));
    toggleButton.addEventListener("click", () => setControlsVisible(true));
    shadow.querySelector(".scrim")?.addEventListener("click", () => setOpenPanel(""));

    shadow.querySelector("[data-zoom='out']")?.addEventListener("click", () => requestZoom("step", -0.1));
    shadow.querySelector("[data-zoom='in']")?.addEventListener("click", () => requestZoom("step", 0.1));
    const audioSlider = shadow.querySelector(".audio-slider");
    audioSlider?.addEventListener("input", () => {
      const nextVolume = Number(audioSlider.value || audioVolume);
      if (Number.isFinite(nextVolume)) {
        syncAudioControls({ volume: nextVolume, muted: false });
      }
    });
    audioSlider?.addEventListener("change", () => {
      const nextVolume = Number(audioSlider.value || audioVolume);
      requestAudioVolume("set", { volume: Number.isFinite(nextVolume) ? nextVolume : audioVolume, muted: false });
    });
    shadow.querySelector(".mute")?.addEventListener("click", () => {
      requestAudioVolume("set", { muted: !audioMuted });
    });
    shadow.querySelectorAll("[data-audio-mode]").forEach((button) => {
      button.addEventListener("click", () => {
        const mode = button.dataset.audioMode;
        if (mode === "mono" || mode === "stereo") {
          requestAudioVolume("set", { mode });
        }
      });
    });

    syncSettingsState();
    requestFavorite("status");
    logEvent("controls_installed", { controlsVisible, readyState: document.readyState });
  };


  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message?.type === MESSAGE_DOWNLOAD_STATUS && window.top === window) {
      void pollDownloadStatus();
      sendResponse({ ok: true });
      return false;
    }
    if (!message || message.type !== MESSAGE_DOWNLOAD_CHOICE) {
      return false;
    }

    showDownloadChoice(message).then(sendResponse);
    return true;
  });

  const syncPageLocation = () => {
    const address = document.getElementById("launchpad-kiosk-controls")?.querySelector(".page-address");
    if (address && !addressEditing) address.value = window.location.href;
    if (pageUrl !== window.location.href) {
      pageUrl = window.location.href;
      setControlsVisible(true);
      requestFavorite("status");
    }
  };

  const startRuntimeMonitoring = () => {
    if (window.top !== window || runtimeHeartbeatTimer) return;
    const heartbeat = () => {
      // Keep Launchpad's existing browser supervision alive while browsing.
      logEvent("runtime_heartbeat", { source: "content-timer" });
      syncPageLocation();
    };
    heartbeat();
    startDownloadStatus();
    runtimeHeartbeatTimer = window.setInterval(heartbeat, 2000);
    controlsIntegrityTimer = window.setInterval(() => {
      if (!document.getElementById("launchpad-kiosk-controls")) installKioskControls();
    }, 1000);
  };

  if (window.top === window) {
    const blockNativePinch = (event) => {
      if ((event.touches?.length || 0) < 2) return;
      event.preventDefault();
      if (!multiTouchBlocked) {
        multiTouchBlocked = true;
        logEvent("native_pinch_blocked", { topFrame: true, url: window.location.href });
      }
    };
    // Keep all zoom in the extension's tab-zoom path. This is also a content
    // level guard for Chromium builds which ignore --disable-pinch on Wayland.
    document.addEventListener("touchstart", blockNativePinch, { capture: true, passive: false });
    document.addEventListener("touchmove", blockNativePinch, { capture: true, passive: false });
    for (const type of ["gesturestart", "gesturechange", "gestureend"]) {
      document.addEventListener(type, (event) => event.preventDefault(), { capture: true, passive: false });
    }
    document.addEventListener("scroll", handlePageScroll, { capture: true, passive: true });
    window.addEventListener("popstate", syncPageLocation);
    window.addEventListener("hashchange", syncPageLocation);
    window.addEventListener("pageshow", (event) => {
      if (!event.persisted) return;
      // Back/Forward can restore this exact document from Chromium's cache.
      // Its pagehide handler stopped supervision and footswitch polling.
      dismissed = false;
      scrollPositions = new WeakMap();
      lastScrollTarget = null;
      scrollTravel = 0;
      installKioskControls();
      setControlsVisible(true);
      startRuntimeMonitoring();
      startFootswitchNavigation();
      requestZoom("get");
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && openPanel) setOpenPanel("");
    });
  }

  const boot = async () => {
    logEvent("content_boot", { readyState: document.readyState });
    if (document.documentElement) {
      installKioskControls();
    } else {
      document.addEventListener("DOMContentLoaded", installKioskControls, { once: true });
    }
    syncSettingsState();
    if (window.top === window) {
      // Start supervision before zoom/audio setup. Those best-effort calls can
      // be delayed by browser policy and must never make a healthy page look
      // like it failed to render.
      startRuntimeMonitoring();
      await requestZoom("set", DEFAULT_ZOOM);
      startFootswitchNavigation();
      sendMessage({ type: MESSAGE_AUDIO_MONITOR });
    } else {
      await requestZoom("get");
    }
  };

  boot().catch((error) => {
    logEvent("content_boot_error", { message: String(error) });
  });
})();

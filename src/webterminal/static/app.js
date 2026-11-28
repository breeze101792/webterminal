/* Web terminal — login and console behaviour.
   Vanilla ES2020, one IIFE, no modules, no build step.
   Design sources: docs/ui/login.md, docs/ui/console.md, docs/ui/guidelines.md. */

(function () {
  "use strict";

  /* =========================================================================
     Shared declarations
     ========================================================================= */

  var PRODUCT = "Web terminal";
  var LOGIN_PATH = "/login";
  var CONSOLE_PATH = "/";
  var SETTINGS_PATH = "/settings";
  var CAPACITY_PATH = "/api/capacity";
  var REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";
  var FONT_FAMILY = "\"Cascadia Mono\", \"SFMono-Regular\", Menlo, Consolas, " +
                    "\"DejaVu Sans Mono\", \"Liberation Mono\", monospace";
  var FIRST_PANEL_DELAY_MS = 150;
  var RESIZE_DEBOUNCE_MS = 100;
  var TOAST_MS = 2500;
  var TOAST_FADE_MS = 150;
  var TOAST_GAP_PX = 16;
  var RATE_LIMIT_FALLBACK_S = 30;
  var RATE_LIMIT_TICK_MS = 1000;
  var FIT_RETRY_FRAMES = 3;
  var TAB_CLOSE_IDLE = 4000;
  var TAB_CLOSE_TARGET = 1000;
  var TAB_CLOSE_TARGET_ERROR = 4001;

  var SETTINGS_KEY = "webterminal.settings.v1";
  var SETTINGS_VERSION = 1;
  var TERMINAL_DEFAULTS = {
    fontSize: 14,
    lineHeight: 1.3,
    cursorStyle: "block",
    cursorBlink: true,
    scrollback: 5000
  };
  var SETTINGS_SAVED_COPY = "Settings saved.";
  var SETTINGS_UNSAVED_COPY = "Settings applied for this page only.";

  var STATES = {
    connecting: { text: "Connecting…", statusClass: "status--connecting", tabClass: "is-busy", word: "connecting" },
    connected: { text: "Connected", statusClass: "", tabClass: "", word: "" },
    reconnecting: { text: "Reconnecting…", statusClass: "status--reconnecting", tabClass: "is-busy", word: "reconnecting" },
    closed: { text: "Closed", statusClass: "status--closed", tabClass: "is-ended", word: "closed" },
    failed: { text: "Failed", statusClass: "status--failed", tabClass: "is-failed", word: "failed" }
  };

  var END_COPY = {
    lost: {
      title: "Connection lost.",
      detail: "Reconnect starts a new shell and clears this screen."
    },
    idle: {
      title: "Session closed after the idle timeout.",
      detail: "Reconnect starts a new shell and clears this screen."
    },
    target: {
      title: "Target exited.",
      detail: "The error above came from the target. Reconnect starts a new shell and clears this screen."
    }
  };

  var CONTROL_CHARS = /[\u0000-\u001F\u007F-\u009F\u200E\u200F\u202A-\u202E\u2066-\u2069]/g;

  /* =========================================================================
     Helpers
     ========================================================================= */

  function byId(id) {
    return document.getElementById(id);
  }

  function make(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function cleanTitle(value) {
    return String(value).replace(CONTROL_CHARS, "").trim();
  }

  /* The dialog's <option> elements are the single list of allowed values; a
     constant beside them is a second copy that drifts silently. */
  function optionValues(select, numeric) {
    var values = [];
    if (!select) return values;
    for (var i = 0; i < select.options.length; i += 1) {
      var raw = select.options[i].value;
      var value = numeric ? parseFloat(raw) : raw;
      if (numeric && !isFinite(value)) continue;
      values.push(value);
    }
    return values;
  }

  /* =========================================================================
     Login — login.md
     ========================================================================= */

  function initLogin() {
    var form = byId("wt-login-form");
    if (!form) return;

    var input = byId("password");
    var showBtn = byId("wt-show");
    var submitBtn = byId("wt-signin");
    var submitLabel = byId("wt-signin-label");
    var spinner = byId("wt-signin-spinner");
    var errorBox = byId("wt-login-error");
    var errorText = byId("wt-login-error-text");
    var statusRegion = byId("wt-login-status");
    var origin = byId("wt-origin");

    var EMPTY_COPY = "Enter the password.";
    var WRONG_COPY = "Wrong password. Try again.";
    var RATE_LIMIT_COPY = "Too many attempts. Try again later.";
    var NETWORK_COPY = "Cannot reach the server. Check the connection and try again.";
    var SERVER_COPY = "Something went wrong. Try again.";
    var BUSY_COPY = "Signing in…";
    var IDLE_COPY = "Sign in";

    var busy = false;
    var throttled = false;
    var countdownTimer = 0;
    var deadline = 0;
    var hasRetryAfter = false;
    var announced = false;

    if (origin) origin.textContent = window.location.origin;

    function setError(message) {
      errorText.textContent = message;
      errorBox.hidden = false;
      errorBox.setAttribute("role", "alert");
      errorBox.removeAttribute("aria-live");
    }

    function clearError() {
      errorBox.hidden = true;
      errorBox.removeAttribute("role");
      errorBox.removeAttribute("aria-live");
      errorText.textContent = "";
      input.removeAttribute("aria-invalid");
      announced = false;
    }

    function setBusy(on) {
      busy = on;
      form.setAttribute("aria-busy", on ? "true" : "false");
      if (on) {
        input.readOnly = true;
        showBtn.disabled = true;
        submitBtn.setAttribute("aria-disabled", "true");
        submitBtn.classList.add("is-busy");
        submitLabel.textContent = BUSY_COPY;
        spinner.hidden = false;
      } else {
        input.readOnly = false;
        showBtn.disabled = false;
        submitBtn.removeAttribute("aria-disabled");
        submitBtn.classList.remove("is-busy");
        submitLabel.textContent = IDLE_COPY;
        spinner.hidden = true;
      }
    }

    function showEmpty() {
      clearError();
      input.setAttribute("aria-invalid", "true");
      setError(EMPTY_COPY);
      input.focus();
    }

    function showInvalid(message) {
      setBusy(false);
      clearError();
      input.setAttribute("aria-invalid", "true");
      setError(message);
      input.focus();
      input.select();
    }

    function showRetryable(message) {
      setBusy(false);
      clearError();
      setError(message);
      input.focus();
      input.select();
    }

    function countdownCopy(seconds) {
      return "Too many attempts. Try again in " + seconds +
        (seconds === 1 ? " second." : " seconds.");
    }

    function retryAfterSeconds(value) {
      if (value === null || value === undefined) return null;
      if (!/^\d+$/.test(String(value).trim())) return null;
      var parsed = parseInt(value, 10);
      if (!isFinite(parsed) || parsed < 1) return null;
      return parsed;
    }

    function tickThrottle() {
      if (!throttled) return;
      var remaining = Math.ceil((deadline - Date.now()) / RATE_LIMIT_TICK_MS);
      if (remaining <= 0) {
        endThrottle();
        return;
      }
      if (hasRetryAfter) errorText.textContent = countdownCopy(remaining);
      if (announced) {
        errorBox.removeAttribute("role");
        errorBox.setAttribute("aria-live", "off");
      }
    }

    function endThrottle() {
      window.clearInterval(countdownTimer);
      countdownTimer = 0;
      throttled = false;
      input.disabled = false;
      showBtn.disabled = false;
      submitBtn.disabled = false;
      clearError();
      errorBox.removeAttribute("tabindex");
      if (statusRegion) statusRegion.textContent = "You can try again.";
      input.focus();
    }

    function startThrottle(header) {
      var seconds = retryAfterSeconds(header);
      hasRetryAfter = seconds !== null;
      var wait = hasRetryAfter ? seconds : RATE_LIMIT_FALLBACK_S;
      throttled = true;
      setBusy(false);
      if (statusRegion) statusRegion.textContent = "";
      input.disabled = true;
      showBtn.disabled = true;
      submitBtn.disabled = true;
      setError(hasRetryAfter ? countdownCopy(wait) : RATE_LIMIT_COPY);
      errorBox.tabIndex = -1;
      errorBox.focus();
      announced = true;
      deadline = Date.now() + wait * RATE_LIMIT_TICK_MS;
      countdownTimer = window.setInterval(tickThrottle, RATE_LIMIT_TICK_MS);
    }

    function onSuccess() {
      document.title = "Connecting — " + PRODUCT;
      window.location.assign(CONSOLE_PATH);
    }

    function send(password) {
      clearError();
      setBusy(true);
      var body = new URLSearchParams();
      body.set("password", password);
      fetch(LOGIN_PATH, {
        method: "POST",
        body: body,
        redirect: "manual",
        credentials: "same-origin",
        headers: { "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" }
      }).then(function (response) {
        if (response.type === "opaqueredirect" || response.status === 0 || response.ok) {
          onSuccess();
          return;
        }
        if (response.status === 401) {
          showInvalid(WRONG_COPY);
          return;
        }
        if (response.status === 429) {
          startThrottle(response.headers.get("Retry-After"));
          return;
        }
        showRetryable(SERVER_COPY);
      }).catch(function () {
        showRetryable(NETWORK_COPY);
      });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (busy || throttled) return;
      if (input.value === "") {
        showEmpty();
        return;
      }
      send(input.value);
    });

    input.addEventListener("invalid", function (event) {
      event.preventDefault();
      if (busy || throttled) return;
      showEmpty();
    });

    showBtn.addEventListener("click", function () {
      var revealed = input.type === "text";
      input.type = revealed ? "password" : "text";
      showBtn.textContent = revealed ? "Show" : "Hide";
      showBtn.setAttribute("aria-pressed", revealed ? "false" : "true");
      showBtn.setAttribute("aria-label", revealed ? "Show password" : "Hide password");
    });

    input.focus();
  }

  /* =========================================================================
     Console — console.md
     ========================================================================= */

  function initConsole() {
    var configNode = byId("wt-config");
    if (configNode === null) return;

    var config;
    try {
      config = JSON.parse(configNode.textContent);
    } catch (err) {
      return;
    }
    if (!config || typeof config !== "object") return;

    var targets = Array.isArray(config.targets) ? config.targets.filter(function (target) {
      return target && typeof target.id === "string" && typeof target.label === "string";
    }) : [];
    var maxSessions = (typeof config.max_sessions === "number" && isFinite(config.max_sessions))
      ? config.max_sessions : 0;

    var scrollerEl = byId("wt-scroller");
    var tabListEl = byId("wt-tablist");
    var newTabBtn = byId("wt-newtab");
    var statusbarEl = byId("wt-statusbar");
    var stateEl = byId("wt-state");
    var stateTextEl = byId("wt-state-text");
    var targetEl = byId("wt-target");
    var pasteBtn = byId("wt-paste");
    var copyBtn = byId("wt-copy");
    var termEl = byId("wt-term");
    var endBarEl = byId("wt-endbar");
    var endTitleEl = byId("wt-end-title");
    var endDetailEl = byId("wt-end-detail");
    var reconnectBtn = byId("wt-reconnect");
    var emptyEl = byId("wt-empty");
    var emptyNewBtn = byId("wt-empty-newtab");
    var scrimEl = byId("wt-scrim");
    var toastEl = byId("wt-toast");
    var capReason = byId("wt-cap-reason");
    var liveRegion = byId("wt-live");

    var newTabDialog = byId("wt-newtab-dialog");
    var targetSelect = byId("wt-target-select");
    var newTabCancel = byId("wt-newtab-cancel");
    var newTabOpen = byId("wt-newtab-open");
    var pasteDialog = byId("wt-paste-dialog");
    var pasteText = byId("wt-paste-text");
    var pasteHint = byId("wt-paste-hint");
    var pasteCancel = byId("wt-paste-cancel");
    var pasteSendBtn = byId("wt-paste-send");

    var appEl = byId("wt-app");
    var settingsBtn = byId("wt-settings");
    var settingsPage = byId("wt-settings-page");
    var settingsBack = byId("wt-settings-back");
    var settingsTitle = byId("wt-settings-title");
    var optFontSize = byId("wt-opt-fontsize");
    var optLineHeight = byId("wt-opt-lineheight");
    var optCursor = byId("wt-opt-cursor");
    var optBlink = byId("wt-opt-blink");
    var optScrollback = byId("wt-opt-scrollback");
    var blinkHint = byId("wt-blink-hint");
    var settingsReset = byId("wt-settings-reset");
    var settingsSave = byId("wt-settings-save");
    var initialView = config.initial_view === "settings" ? "settings" : "console";

    var FONT_SIZES = optionValues(optFontSize, true);
    var LINE_HEIGHTS = optionValues(optLineHeight, true);
    var CURSOR_STYLES = optionValues(optCursor, false);
    var SCROLLBACK_LINES = optionValues(optScrollback, true);

    var PASTE_HINT = "The terminal receives this text as if you typed it.";
    var PASTE_HINT_CLOSED = "The session is closed. Paste is unavailable.";
    var CAPACITY_FULL_COPY = "Tab limit reached. Close a tab to open another.";
    var CAPACITY_EXPIRED_COPY = "Your sign-in expired. Reload the page to sign in.";

    var tabs = [];
    var active = null;
    var uidCounter = 0;
    var lastOpenedTarget = null;
    var capacity = { known: false, full: false, max: null, used: -1 };
    var capacitySeq = 0;
    var signInExpired = false;
    var toastTimer = 0;
    var toastHideTimer = 0;
    var fitFrame = 0;
    var fitTimer = 0;
    var pasteTab = null;
    var view = initialView;
    var leavingSettings = false;
    var pendingSettingsToast = null;
    var needConsoleStart = initialView === "settings";
    var terminalReady = Boolean(window.Terminal && window.FitAddon && window.FitAddon.FitAddon);
    var motionQuery = window.matchMedia(REDUCED_MOTION_QUERY);
    var encoder = new TextEncoder();
    var theme = readTheme();
    var settings = loadSettings();

    /* ---- small helpers ---- */

    function activeTab() {
      return active;
    }

    /* The bar is always on screen. With no tab open only Settings stays in it,
       so the settings entry point never disappears with the last tab. */
    function setBarEmpty(empty) {
      if (statusbarEl) statusbarEl.classList.toggle("is-empty", empty);
    }

    function findTarget(id) {
      for (var i = 0; i < targets.length; i += 1) {
        if (targets[i].id === id) return targets[i];
      }
      return null;
    }

    function labelOf(id) {
      var target = findTarget(id);
      return target ? target.label : (targets.length ? targets[0].label : "");
    }

    function readTheme() {
      var computed = window.getComputedStyle(document.documentElement);
      function value(name) {
        return computed.getPropertyValue(name).trim();
      }
      return {
        background: value("--term-bg"),
        foreground: value("--term-fg"),
        cursor: value("--term-cursor"),
        cursorAccent: value("--term-bg"),
        selectionBackground: value("--term-selection"),
        selectionForeground: value("--term-selection-fg"),
        selectionInactiveBackground: value("--term-selection-inactive"),
        black: value("--ansi-black"),
        red: value("--ansi-red"),
        green: value("--ansi-green"),
        yellow: value("--ansi-yellow"),
        blue: value("--ansi-blue"),
        magenta: value("--ansi-magenta"),
        cyan: value("--ansi-cyan"),
        white: value("--ansi-white"),
        brightBlack: value("--ansi-bright-black"),
        brightRed: value("--ansi-bright-red"),
        brightGreen: value("--ansi-bright-green"),
        brightYellow: value("--ansi-bright-yellow"),
        brightBlue: value("--ansi-bright-blue"),
        brightMagenta: value("--ansi-bright-magenta"),
        brightCyan: value("--ansi-bright-cyan"),
        brightWhite: value("--ansi-bright-white")
      };
    }

    /* ---- settings ---- */

    function defaultSettings() {
      return {
        fontSize: TERMINAL_DEFAULTS.fontSize,
        lineHeight: TERMINAL_DEFAULTS.lineHeight,
        cursorStyle: TERMINAL_DEFAULTS.cursorStyle,
        cursorBlink: TERMINAL_DEFAULTS.cursorBlink,
        scrollback: TERMINAL_DEFAULTS.scrollback
      };
    }

    function numberInList(value, list, fallback) {
      var number = typeof value === "number" ? value : parseFloat(value);
      if (!isFinite(number)) return fallback;
      for (var i = 0; i < list.length; i += 1) {
        if (list[i] === number) return number;
      }
      return fallback;
    }

    function sanitizeSettings(raw) {
      var clean = defaultSettings();
      if (!raw || typeof raw !== "object" || raw.v !== SETTINGS_VERSION) return clean;
      clean.fontSize = numberInList(raw.fontSize, FONT_SIZES, clean.fontSize);
      clean.lineHeight = numberInList(raw.lineHeight, LINE_HEIGHTS, clean.lineHeight);
      clean.cursorStyle = CURSOR_STYLES.indexOf(raw.cursorStyle) >= 0
        ? raw.cursorStyle : clean.cursorStyle;
      clean.cursorBlink = typeof raw.cursorBlink === "boolean"
        ? raw.cursorBlink : clean.cursorBlink;
      clean.scrollback = numberInList(raw.scrollback, SCROLLBACK_LINES, clean.scrollback);
      return clean;
    }

    /* Accessing window.localStorage throws when storage is blocked or partitioned,
       so the property itself is read inside the guard, not just the parse. */
    function storage() {
      try {
        return window.localStorage;
      } catch (err) {
        return null;
      }
    }

    function loadSettings() {
      var store = storage();
      if (!store) return defaultSettings();
      var text = null;
      try {
        text = store.getItem(SETTINGS_KEY);
      } catch (err) {
        return defaultSettings();
      }
      if (!text) return defaultSettings();
      var raw = null;
      try {
        raw = JSON.parse(text);
      } catch (err) {
        return defaultSettings();
      }
      return sanitizeSettings(raw);
    }

    function persistSettings(values) {
      var store = storage();
      if (!store) return false;
      var payload = {
        v: SETTINGS_VERSION,
        fontSize: values.fontSize,
        lineHeight: values.lineHeight,
        cursorStyle: values.cursorStyle,
        cursorBlink: values.cursorBlink,
        scrollback: values.scrollback
      };
      try {
        store.setItem(SETTINGS_KEY, JSON.stringify(payload));
        return true;
      } catch (err) {
        return false;
      }
    }

    /* The stored choice stays put; the motion preference overrides it. Every
       place that writes cursorBlink goes through this one rule. */
    function blinkOption() {
      return settings.cursorBlink && !motionQuery.matches;
    }

    function terminalOptions() {
      return {
        fontSize: settings.fontSize,
        lineHeight: settings.lineHeight,
        cursorStyle: settings.cursorStyle,
        cursorBlink: blinkOption(),
        scrollback: settings.scrollback
      };
    }

    /* Font, line height, cursor and blink reach every open tab. Scrollback does
       not: xterm trims the buffer when it shrinks, and that buffer is the tab's
       only record of output. */
    function applyOpenTabs() {
      tabs.forEach(function (tab) {
        tab.term.options.fontSize = settings.fontSize;
        tab.term.options.lineHeight = settings.lineHeight;
        tab.term.options.cursorStyle = settings.cursorStyle;
        tab.term.options.cursorBlink = blinkOption();
      });
    }

    function syncBlinkControl() {
      var reduce = motionQuery.matches;
      if (optBlink) optBlink.disabled = reduce;
      if (blinkHint) blinkHint.hidden = !reduce;
    }

    function fillSettingsForm() {
      optFontSize.value = String(settings.fontSize);
      optLineHeight.value = String(settings.lineHeight);
      optCursor.value = settings.cursorStyle;
      optBlink.value = settings.cursorBlink ? "on" : "off";
      optScrollback.value = String(settings.scrollback);
      syncBlinkControl();
    }

    function resetSettingsForm() {
      optFontSize.value = String(TERMINAL_DEFAULTS.fontSize);
      optLineHeight.value = String(TERMINAL_DEFAULTS.lineHeight);
      optCursor.value = TERMINAL_DEFAULTS.cursorStyle;
      optBlink.value = TERMINAL_DEFAULTS.cursorBlink ? "on" : "off";
      optScrollback.value = String(TERMINAL_DEFAULTS.scrollback);
    }

    function readSettingsForm() {
      var next = defaultSettings();
      next.fontSize = numberInList(parseFloat(optFontSize.value), FONT_SIZES, next.fontSize);
      next.lineHeight = numberInList(parseFloat(optLineHeight.value), LINE_HEIGHTS, next.lineHeight);
      next.cursorStyle = CURSOR_STYLES.indexOf(optCursor.value) >= 0
        ? optCursor.value : next.cursorStyle;
      next.cursorBlink = optBlink.value !== "off";
      next.scrollback = numberInList(parseFloat(optScrollback.value), SCROLLBACK_LINES, next.scrollback);
      return next;
    }

    function settingsOpen() {
      return view === "settings";
    }

    function openSettingsPage(push) {
      fillSettingsForm();
      leavingSettings = false;
      view = "settings";
      if (settingsPage) settingsPage.hidden = false;
      if (appEl) appEl.inert = true;
      if (push) {
        try {
          window.history.pushState({ view: "settings", from: "console" }, "", SETTINGS_PATH);
        } catch (err) {
          /* The URL is a convenience; the page still opens. */
        }
      }
      updateDocumentTitle();
      if (settingsTitle) settingsTitle.focus();
    }

    function closeSettingsPage() {
      if (!settingsOpen()) return;
      leavingSettings = false;
      view = "console";
      if (settingsPage) settingsPage.hidden = true;
      if (appEl) appEl.inert = false;
      if (settingsBtn) settingsBtn.focus();
      updateDocumentTitle();

      var message = pendingSettingsToast;
      pendingSettingsToast = null;
      if (message) {
        showToast(message);
        scheduleFit();
      }
      if (needConsoleStart) {
        needConsoleStart = false;
        startConsole();
      }
    }

    /* One rule for Save, Back and Escape: leave a pushed entry with history,
       and a directly loaded page without touching the browser's stack. */
    function exitSettings() {
      if (!settingsOpen() || leavingSettings) return;
      var state = null;
      try {
        state = window.history.state;
      } catch (err) {
        state = null;
      }
      if (state && state.view === "settings" && state.from === "console") {
        leavingSettings = true;
        window.history.back();
        return;
      }
      try {
        window.history.replaceState({ view: "console" }, "", CONSOLE_PATH);
      } catch (err) {
        /* The page still closes. */
      }
      closeSettingsPage();
    }

    function saveSettings() {
      settings = readSettingsForm();
      applyOpenTabs();
      pendingSettingsToast = persistSettings(settings)
        ? SETTINGS_SAVED_COPY : SETTINGS_UNSAVED_COPY;
      exitSettings();
    }

    /* ---- capacity ---- */

    function liveTabCount() {
      var count = 0;
      tabs.forEach(function (tab) {
        if (tab.state !== "closed" && tab.state !== "failed") count += 1;
      });
      return count;
    }

    function isAtCap() {
      var max = capacity.max !== null ? capacity.max : maxSessions;
      if (typeof max === "number" && max > 0 && liveTabCount() >= max) return true;
      return capacity.known && capacity.full === true;
    }

    function updateNewTabState() {
      var blocked = signInExpired || isAtCap();
      var reason = signInExpired ? CAPACITY_EXPIRED_COPY : CAPACITY_FULL_COPY;
      [newTabBtn, emptyNewBtn].forEach(function (button) {
        if (!button) return;
        if (blocked) {
          button.setAttribute("aria-disabled", "true");
          button.setAttribute("aria-describedby", "wt-cap-reason");
          button.title = reason;
        } else {
          button.removeAttribute("aria-disabled");
          button.removeAttribute("aria-describedby");
          button.removeAttribute("title");
        }
        button.classList.toggle("is-disabled", blocked);
      });
      if (capReason) capReason.textContent = blocked ? reason : "";
    }

    function markSignInExpired() {
      if (signInExpired) return;
      signInExpired = true;
      updateNewTabState();
    }

    function clearSignInExpired() {
      if (!signInExpired) return;
      signInExpired = false;
      updateNewTabState();
    }

    function isCapacityBody(data) {
      if (!data || typeof data !== "object" || Array.isArray(data)) return false;
      if (typeof data.full !== "boolean") return false;
      if (typeof data.max !== "number" || !isFinite(data.max)) return false;
      if (typeof data.used !== "number" || !isFinite(data.used)) return false;
      return true;
    }

    function onProbeExpired(seq) {
      if (seq === capacitySeq) markSignInExpired();
      return "expired";
    }

    function onProbeUnknown(seq) {
      if (seq === capacitySeq) {
        capacity.known = false;
        capacity.full = false;
        clearSignInExpired();
        updateNewTabState();
      }
      return "unknown";
    }

    function probeCapacity() {
      var seq = capacitySeq + 1;
      capacitySeq = seq;
      return fetch(CAPACITY_PATH, {
        method: "GET",
        redirect: "manual",
        credentials: "same-origin",
        headers: { "Accept": "application/json" }
      }).then(function (response) {
        if (response.type === "opaqueredirect") return onProbeExpired(seq);
        if (response.status !== 200) return onProbeUnknown(seq);
        return response.text().then(function (body) {
          var data;
          try {
            data = JSON.parse(body);
          } catch (err) {
            return onProbeExpired(seq);
          }
          if (!isCapacityBody(data)) return onProbeUnknown(seq);
          if (seq === capacitySeq) {
            capacity.known = true;
            capacity.full = data.full;
            capacity.max = Math.floor(data.max);
            capacity.used = Math.floor(data.used);
            clearSignInExpired();
            updateNewTabState();
          }
          return "ok";
        });
      }).catch(function () {
        return onProbeUnknown(seq);
      });
    }

    /* ---- tabs: DOM ---- */

    function buildTargetOptions() {
      targets.forEach(function (target) {
        var option = document.createElement("option");
        option.value = target.id;
        option.textContent = target.label;
        targetSelect.appendChild(option);
      });
    }

    function buildTabDom(tab) {
      var tabEl = document.createElement("div");
      tabEl.className = "tab";
      tabEl.id = "wt-tab-" + tab.uid;
      tabEl.setAttribute("role", "tab");
      tabEl.setAttribute("aria-selected", "false");
      tabEl.setAttribute("aria-controls", "wt-term");
      tabEl.setAttribute("aria-label", tab.targetLabel);
      tabEl.tabIndex = -1;

      var mark = make("i", "tab__mark");
      mark.setAttribute("aria-hidden", "true");

      var label = make("span", "tab__label");
      label.textContent = tab.targetLabel;
      label.title = tab.targetLabel;

      var close = document.createElement("button");
      close.type = "button";
      close.className = "tab__x";
      close.tabIndex = -1;
      close.setAttribute("aria-label", "Close " + tab.targetLabel);
      var icon = byId("wt-icon-close");
      if (icon) close.appendChild(icon.content.cloneNode(true));

      tabEl.appendChild(mark);
      tabEl.appendChild(label);
      tabEl.appendChild(close);
      tabListEl.appendChild(tabEl);

      tab.tabEl = tabEl;
      tab.labelEl = label;
      tab.closeBtn = close;

      tabEl.addEventListener("click", function (event) {
        if (event.target && event.target.closest && event.target.closest(".tab__x")) return;
        activateTab(tab, { focus: "tab" });
      });

      close.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        closeTab(tab);
      });
    }

    function buildHost(tab) {
      var host = document.createElement("div");
      host.className = "pane";
      host.id = "wt-host-" + tab.uid;
      host.hidden = true;
      termEl.appendChild(host);
      tab.host = host;
    }

    function createTerminal() {
      var TerminalCtor = window.Terminal;
      var FitCtor = window.FitAddon.FitAddon;
      var term = new TerminalCtor(Object.assign({
        fontFamily: FONT_FAMILY,
        fontWeight: "400",
        fontWeightBold: "700",
        letterSpacing: 0,
        cursorInactiveStyle: "outline",
        allowProposedApi: false,
        convertEol: false,
        macOptionIsMeta: true,
        drawBoldTextInBrightColors: true,
        screenReaderMode: false,
        theme: theme
      }, terminalOptions()));
      var fit = new FitCtor();
      term.loadAddon(fit);
      return { term: term, fit: fit };
    }

    /* ---- tabs: state and chrome ---- */

    function updateTabLabel(tab) {
      var label = tab.title || tab.targetLabel;
      tab.labelEl.textContent = label;
      tab.labelEl.title = label;
      var spec = STATES[tab.state];
      var name = spec.word ? label + ", " + spec.word : label;
      tab.tabEl.setAttribute("aria-label", name);
      tab.closeBtn.setAttribute("aria-label", "Close " + label);
      if (tab === activeTab()) {
        tab.tabEl.scrollIntoView({ inline: "nearest", block: "nearest" });
        updateScrollFade();
      }
    }

    function updateTabChrome(tab) {
      if (!tab) return;
      var spec = STATES[tab.state];
      ["is-busy", "is-failed", "is-ended"].forEach(function (className) {
        tab.tabEl.classList.toggle(className, spec.tabClass === className);
      });
      updateTabLabel(tab);
    }

    function announceBackground(tab) {
      if (!liveRegion || !tab) return;
      if (tab === activeTab() && !settingsOpen()) return;
      var label = tab.title || tab.targetLabel;
      var word = STATES[tab.state].word;
      liveRegion.textContent = word ? label + ", " + word : label;
    }

    function updateDocumentTitle() {
      if (settingsOpen()) {
        document.title = "Settings — " + PRODUCT;
        return;
      }
      var tab = activeTab();
      if (!tab) {
        document.title = PRODUCT;
        return;
      }
      if (!tab.title && (tab.state === "connecting" || tab.state === "reconnecting")) {
        document.title = "Connecting — " + PRODUCT;
        return;
      }
      document.title = (tab.title || tab.targetLabel) + " — " + PRODUCT;
    }

    function updateActions(tab) {
      var connected = Boolean(tab) && tab.state === "connected";
      pasteBtn.disabled = !connected;
      var hasSelection = connected && tab.term.hasSelection();
      copyBtn.disabled = !hasSelection;
      copyBtn.title = hasSelection
        ? "Copy the terminal selection"
        : "Select text in the terminal to copy.";
    }

    function renderEndBar(tab) {
      var show = Boolean(tab) && tab.state === "closed" && Boolean(tab.endReason);
      if (show) {
        var copy = END_COPY[tab.endReason] || END_COPY.lost;
        endTitleEl.textContent = copy.title;
        endDetailEl.textContent = copy.detail;
      }
      endBarEl.hidden = !show;
      positionToast();
    }

    function renderActive(focusPanel) {
      var tab = activeTab();
      if (!tab) {
        setBarEmpty(true);
        termEl.hidden = true;
        endBarEl.hidden = true;
        hidePanel();
        updateDocumentTitle();
        return;
      }
      setBarEmpty(false);
      termEl.hidden = false;
      var spec = STATES[tab.state];
      stateEl.className = "status" + (spec.statusClass ? " " + spec.statusClass : "");
      stateTextEl.textContent = spec.text;
      targetEl.textContent = tab.targetLabel;
      updateActions(tab);
      renderEndBar(tab);
      syncPanel(tab, Boolean(focusPanel));
      updateDocumentTitle();
    }

    /* ---- panels ---- */

    function clearPanelTimer(tab) {
      if (tab.panelTimer) {
        window.clearTimeout(tab.panelTimer);
        tab.panelTimer = 0;
      }
    }

    function hidePanel() {
      scrimEl.hidden = true;
      if (scrimEl.firstElementChild) scrimEl.replaceChildren();
    }

    function presentPanel(tab, focus) {
      if (!tab || !tab.panel) return;
      if (scrimEl.firstElementChild !== tab.panel.el) {
        scrimEl.replaceChildren(tab.panel.el);
      }
      scrimEl.hidden = false;
      if (focus && tab.panel.focusTarget) tab.panel.focusTarget.focus();
    }

    function syncPanel(tab, focus) {
      if (!tab || tab !== activeTab() || !tab.panel ||
          tab.state === "closed" || tab.state === "connected") {
        hidePanel();
        return;
      }
      var wait = tab.panelRevealAt - performance.now();
      if (wait > 0) {
        hidePanel();
        if (!tab.panelTimer) {
          tab.panelTimer = window.setTimeout(function () {
            tab.panelTimer = 0;
            if (tab === activeTab() && tab.state === "connecting" && tab.panel) {
              presentPanel(tab, true);
            }
          }, wait);
        }
        return;
      }
      presentPanel(tab, focus);
    }

    function buildConnectingPanel(tab) {
      var panel = make("div", "panel");
      panel.setAttribute("role", "status");
      var row = make("div", "panel__row");
      var spinner = make("span", "spinner");
      spinner.setAttribute("aria-hidden", "true");
      var text = make("span", "", "Connecting to " + tab.targetLabel + "…");
      text.tabIndex = -1;
      row.appendChild(spinner);
      row.appendChild(text);
      panel.appendChild(row);
      var actions = make("div", "panel__actions");
      var cancel = make("button", "btn btn--secondary", "Cancel");
      cancel.type = "button";
      cancel.addEventListener("click", function () {
        closeTab(tab);
      });
      actions.appendChild(cancel);
      panel.appendChild(actions);
      return { el: panel, focusTarget: text };
    }

    function buildReconnectPanel(tab) {
      var panel = make("div", "panel");
      panel.setAttribute("role", "status");
      var title = make("h2", "panel__title", "Starting a new shell…");
      title.tabIndex = -1;
      var body = make("p", "panel__body", "The previous session is not restored.");
      var actions = make("div", "panel__actions");
      var cancel = make("button", "btn btn--secondary", "Cancel");
      cancel.type = "button";
      cancel.addEventListener("click", function () {
        closeTab(tab);
      });
      actions.appendChild(cancel);
      panel.appendChild(title);
      panel.appendChild(body);
      panel.appendChild(actions);
      return { el: panel, focusTarget: title };
    }

    function buildFailedPanel(tab, kind) {
      var limit = kind === "limit";
      var idBase = "wt-failed-" + tab.uid;
      var panel = make("div", "panel");
      panel.setAttribute("role", "alert");
      var title = make("h2", "panel__title", limit ? "Session limit reached" : "Cannot connect");
      title.id = idBase + "-title";
      title.tabIndex = -1;
      var body = make("p", "panel__body", limit
        ? "The server is already running the maximum number of shells. Close a tab, then try again."
        : "The server did not answer. Check that it is running and reachable, then try again.");
      body.id = idBase + "-body";
      panel.setAttribute("aria-labelledby", title.id);
      panel.setAttribute("aria-describedby", body.id);
      var actions = make("div", "panel__actions");
      var again = make("button", "btn btn--primary", "Try again");
      again.type = "button";
      again.addEventListener("click", function () {
        retryFailed(tab);
      });
      actions.appendChild(again);
      panel.appendChild(title);
      panel.appendChild(body);
      panel.appendChild(actions);
      return { el: panel, focusTarget: title };
    }

    /* ---- tabs: lifecycle ---- */

    function openTab(target) {
      var pair = createTerminal();
      var tab = {
        uid: ++uidCounter,
        targetId: target.id,
        targetLabel: target.label,
        term: pair.term,
        fit: pair.fit,
        host: null,
        tabEl: null,
        labelEl: null,
        closeBtn: null,
        state: "connecting",
        title: null,
        endReason: null,
        socket: null,
        everOpened: false,
        userClosed: false,
        lastCols: null,
        lastRows: null,
        panel: null,
        panelRevealAt: 0,
        panelTimer: 0,
        focusOnOpen: true
      };

      pair.term.onData(function (data) {
        if (tab.socket && tab.socket.readyState === WebSocket.OPEN) {
          tab.socket.send(encoder.encode(data));
        }
      });

      pair.term.onTitleChange(function (value) {
        var cleaned = cleanTitle(value);
        if (!cleaned) return;
        tab.title = cleaned;
        updateTabLabel(tab);
        if (tab === activeTab()) updateDocumentTitle();
      });

      pair.term.onSelectionChange(function () {
        if (tab === activeTab()) updateActions(tab);
      });

      buildTabDom(tab);
      buildHost(tab);
      tabs.push(tab);
      lastOpenedTarget = target.id;

      activateTab(tab, { focus: "none", focusPanel: true, skipFit: true });
      updateNewTabState();

      window.requestAnimationFrame(function () {
        if (tabs.indexOf(tab) < 0) return;
        try {
          tab.term.open(tab.host);
        } catch (err) {
          return;
        }
        fitWhenReady(tab, function () {
          if (tabs.indexOf(tab) < 0) return;
          beginConnection(tab, false, tabs.length === 1 ? FIRST_PANEL_DELAY_MS : 0);
        });
      });

      return tab;
    }

    function activateTab(tab, options) {
      options = options || {};
      if (!tab || tabs.indexOf(tab) < 0) return;

      active = tab;
      tabs.forEach(function (other) {
        var on = other === tab;
        other.host.hidden = !on;
        other.tabEl.classList.toggle("is-active", on);
        other.tabEl.setAttribute("aria-selected", on ? "true" : "false");
        other.tabEl.tabIndex = on ? 0 : -1;
      });

      termEl.hidden = false;
      termEl.setAttribute("aria-labelledby", tab.tabEl.id);
      emptyEl.hidden = true;
      renderActive(Boolean(options.focusPanel));
      updateScrollFade();

      if (options.focus === "tab") tab.tabEl.focus();

      window.requestAnimationFrame(function () {
        if (tab !== activeTab() || tab.host.hidden) return;
        tab.tabEl.scrollIntoView({ inline: "nearest", block: "nearest" });
        updateScrollFade();
        if (options.skipFit) return;
        if (tab.host.clientWidth === 0 || tab.host.clientHeight === 0) return;
        try {
          tab.fit.fit();
        } catch (err) {
          return;
        }
        maybeSendResize(tab);
        if (options.focus === "term") {
          if (!endBarEl.hidden) {
            reconnectBtn.focus();
          } else if (tab.panel && scrimEl.firstElementChild === tab.panel.el) {
            tab.panel.focusTarget.focus();
          } else {
            tab.term.focus();
          }
        }
      });
    }

    function beginConnection(tab, isReconnect, panelDelay) {
      if (!tab || tabs.indexOf(tab) < 0) return;

      if (tab.socket) {
        tab.userClosed = true;
        try {
          tab.socket.close();
        } catch (err) {
          /* already gone */
        }
        tab.socket = null;
      }

      tab.userClosed = false;
      tab.everOpened = false;
      tab.lastCols = null;
      tab.lastRows = null;
      tab.focusOnOpen = true;
      clearPanelTimer(tab);

      var nextState = isReconnect ? "reconnecting" : "connecting";
      if (!(isReconnect && tab.state === "reconnecting" && tab.panel)) {
        tab.panel = isReconnect ? buildReconnectPanel(tab) : buildConnectingPanel(tab);
      }
      tab.state = nextState;
      tab.endReason = null;
      tab.panelRevealAt = performance.now() + panelDelay;

      if (isReconnect) {
        try {
          tab.term.reset();
        } catch (err) {
          /* nothing to clear */
        }
      }

      updateTabChrome(tab);
      if (tab === activeTab()) renderActive(panelDelay <= 0);
      openSocket(tab);
    }

    function openSocket(tab) {
      var scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
      var url = scheme + "//" + window.location.host + "/ws/" + encodeURIComponent(tab.targetId);
      var socket;
      try {
        socket = new WebSocket(url);
      } catch (err) {
        enterFailed(tab, "unreachable");
        return;
      }

      tab.socket = socket;
      socket.binaryType = "arraybuffer";

      socket.addEventListener("open", function () {
        if (tab.socket !== socket) return;
        tab.everOpened = true;
        tab.lastCols = null;
        tab.lastRows = null;
        maybeSendResize(tab);
        enterConnected(tab);
      });

      socket.addEventListener("message", function (event) {
        if (tab.socket !== socket) return;
        /* Refusals arrive as close codes; text frames carry nothing the page acts on. */
        if (typeof event.data === "string") return;
        tab.term.write(new Uint8Array(event.data));
      });

      socket.addEventListener("close", function (event) {
        if (tab.socket !== socket) return;
        tab.socket = null;
        if (tab.userClosed) return;
        onSocketClosed(tab, event);
      });
    }

    function reasonForCode(code) {
      if (code === TAB_CLOSE_IDLE) return "idle";
      if (code === TAB_CLOSE_TARGET || code === TAB_CLOSE_TARGET_ERROR) return "target";
      return "lost";
    }

    function onSocketClosed(tab, event) {
      if (!tab.everOpened) {
        classifyRefusal(tab);
        return;
      }
      enterClosed(tab, reasonForCode(event.code));
    }

    function classifyRefusal(tab) {
      probeCapacity().then(function (result) {
        if (tabs.indexOf(tab) < 0) return;
        if (tab.state !== "connecting" && tab.state !== "reconnecting") return;
        var full = result === "ok" && capacity.known && capacity.full;
        enterFailed(tab, full ? "limit" : "unreachable");
      });
    }

    function enterConnected(tab) {
      if (tabs.indexOf(tab) < 0) return;
      var focusInPanel = Boolean(tab.panel && tab.panel.el.contains(document.activeElement));
      clearPanelTimer(tab);
      tab.panel = null;
      tab.state = "connected";
      updateTabChrome(tab);

      if (tab === activeTab()) {
        renderActive(false);
        if (tab.focusOnOpen && (focusInPanel || document.activeElement === document.body)) {
          tab.term.focus();
        }
      }
      tab.focusOnOpen = false;
      updateNewTabState();
      syncPasteDialog();
    }

    function enterClosed(tab, reason) {
      if (tabs.indexOf(tab) < 0) return;
      clearPanelTimer(tab);
      tab.panel = null;
      tab.state = "closed";
      tab.endReason = reason;
      updateTabChrome(tab);

      if (tab === activeTab()) {
        renderActive(false);
        window.requestAnimationFrame(function () {
          if (tab !== activeTab()) return;
          if (tab.host.clientWidth > 0) {
            try {
              tab.fit.fit();
            } catch (err) {
              /* the socket is closed; a failed fit changes nothing */
            }
          }
          if (!document.querySelector("dialog[open]")) reconnectBtn.focus();
        });
        if (settingsOpen()) announceBackground(tab);
      } else {
        announceBackground(tab);
      }

      updateNewTabState();
      syncPasteDialog();
      probeCapacity();
    }

    function enterFailed(tab, kind) {
      if (tabs.indexOf(tab) < 0) return;
      clearPanelTimer(tab);
      tab.state = "failed";
      tab.endReason = null;
      tab.panel = buildFailedPanel(tab, kind);
      tab.panelRevealAt = 0;
      updateTabChrome(tab);

      if (tab === activeTab()) {
        renderActive(true);
        if (settingsOpen()) announceBackground(tab);
      } else {
        announceBackground(tab);
      }
      updateNewTabState();
      syncPasteDialog();
    }

    function reconnectTab(tab) {
      if (!tab || tab !== activeTab() || tab.state !== "closed") return;
      probeCapacity();
      clearPanelTimer(tab);
      tab.panel = buildReconnectPanel(tab);
      tab.state = "reconnecting";
      tab.endReason = null;
      tab.panelRevealAt = 0;
      try {
        tab.term.reset();
      } catch (err) {
        /* nothing to clear */
      }
      updateTabChrome(tab);
      renderActive(true);

      window.requestAnimationFrame(function () {
        if (tab !== activeTab()) return;
        fitWhenReady(tab, function () {
          if (tab !== activeTab()) return;
          beginConnection(tab, true, 0);
        });
      });
    }

    function retryFailed(tab) {
      if (!tab || tab.state !== "failed") return;
      probeCapacity().then(function (result) {
        if (tabs.indexOf(tab) < 0 || tab.state !== "failed") return;
        if (result === "ok" && capacity.known && capacity.full) {
          enterFailed(tab, "limit");
          return;
        }
        window.requestAnimationFrame(function () {
          if (tab.state !== "failed") return;
          fitWhenReady(tab, function () {
            if (tab.state !== "failed") return;
            beginConnection(tab, false, 0);
          });
        });
      });
    }

    function closeTab(tab) {
      var index = tabs.indexOf(tab);
      if (index < 0) return;
      var wasActive = tab === activeTab();

      tab.userClosed = true;
      clearPanelTimer(tab);
      if (tab.socket) {
        try {
          tab.socket.close();
        } catch (err) {
          /* already gone */
        }
        tab.socket = null;
      }
      try {
        tab.term.dispose();
      } catch (err) {
        /* nothing to release */
      }
      if (tab.host.parentNode) tab.host.parentNode.removeChild(tab.host);
      if (tab.tabEl.parentNode) tab.tabEl.parentNode.removeChild(tab.tabEl);
      tabs.splice(index, 1);
      probeCapacity();

      if (tabs.length === 0) {
        active = null;
        setBarEmpty(true);
        termEl.hidden = true;
        termEl.removeAttribute("aria-labelledby");
        endBarEl.hidden = true;
        hidePanel();
        emptyEl.hidden = false;
        updateDocumentTitle();
        updateNewTabState();
        updateScrollFade();
        emptyNewBtn.focus();
        return;
      }

      if (wasActive) {
        var next = tabs[index] || tabs[index - 1];
        activateTab(next, { focus: "tab" });
        next.tabEl.focus();
      } else {
        if (!document.activeElement || document.activeElement === document.body) {
          activeTab().tabEl.focus();
        }
        renderActive(false);
      }

      updateNewTabState();
      updateScrollFade();
    }

    /* ---- fitting and resize ---- */

    function fitTab(tab) {
      if (!tab || tab.host.hidden) return false;
      if (tab.host.clientWidth === 0 || tab.host.clientHeight === 0) return false;
      try {
        tab.fit.fit();
      } catch (err) {
        return false;
      }
      return true;
    }

    function fitWhenReady(tab, done) {
      var attempts = 0;
      function step() {
        if (tabs.indexOf(tab) < 0) return;
        var fitted = false;
        if (tab.host.clientWidth > 0 && tab.host.clientHeight > 0) {
          var dims = null;
          try {
            dims = tab.fit.proposeDimensions();
          } catch (err) {
            dims = null;
          }
          if (dims && dims.cols > 0 && dims.rows > 0) {
            try {
              tab.fit.fit();
              fitted = true;
            } catch (err2) {
              fitted = false;
            }
          }
        }
        if (fitted || attempts >= FIT_RETRY_FRAMES) {
          done();
          return;
        }
        attempts += 1;
        window.requestAnimationFrame(step);
      }
      step();
    }

    function maybeSendResize(tab) {
      if (!tab || !tab.socket || tab.socket.readyState !== WebSocket.OPEN) return;
      var cols = tab.term.cols;
      var rows = tab.term.rows;
      if (cols === tab.lastCols && rows === tab.lastRows) return;
      tab.socket.send(JSON.stringify({ type: "resize", cols: cols, rows: rows }));
      tab.lastCols = cols;
      tab.lastRows = rows;
    }

    function fitActive() {
      updateScrollFade();
      var tab = activeTab();
      if (!tab) return;
      if (fitTab(tab)) maybeSendResize(tab);
    }

    function scheduleFit() {
      if (!fitFrame) {
        fitFrame = window.requestAnimationFrame(function () {
          fitFrame = 0;
          fitActive();
        });
      }
      window.clearTimeout(fitTimer);
      fitTimer = window.setTimeout(fitActive, RESIZE_DEBOUNCE_MS);
    }

    function updateScrollFade() {
      var overflowing = tabListEl.scrollWidth > tabListEl.clientWidth + 1;
      scrollerEl.classList.toggle("has-overflow", overflowing);
    }

    /* ---- toast, clipboard, paste ---- */

    function toastOffset() {
      /* The end bar grows when its detail wraps, so its height is measured, not
         assumed from --endbar-min-h. */
      var offset = TOAST_GAP_PX + (statusbarEl ? statusbarEl.offsetHeight : 0);
      if (endBarEl && !endBarEl.hidden) offset += endBarEl.offsetHeight;
      return offset;
    }

    function positionToast() {
      if (!toastEl || toastEl.hidden) return;
      toastEl.style.bottom = toastOffset() + "px";
    }

    function showToast(message) {
      toastEl.textContent = message;
      toastEl.hidden = false;
      positionToast();
      window.clearTimeout(toastTimer);
      window.clearTimeout(toastHideTimer);
      window.requestAnimationFrame(function () {
        toastEl.classList.add("is-visible");
      });
      toastTimer = window.setTimeout(function () {
        toastEl.classList.remove("is-visible");
        toastHideTimer = window.setTimeout(function () {
          toastEl.hidden = true;
          toastEl.textContent = "";
        }, TOAST_FADE_MS);
      }, TOAST_MS);
    }

    function copyFailed() {
      showToast("Copy failed. Select the text and copy it manually.");
    }

    function legacyCopy(text) {
      var area = document.createElement("textarea");
      var previous = document.activeElement;
      area.value = text;
      area.setAttribute("readonly", "readonly");
      area.style.position = "fixed";
      area.style.top = "0";
      area.style.left = "0";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (err) {
        ok = false;
      }
      document.body.removeChild(area);
      if (previous && typeof previous.focus === "function") previous.focus();
      return ok;
    }

    function copySelection() {
      var tab = activeTab();
      if (!tab || tab.state !== "connected") return;
      var text = tab.term.getSelection();
      if (!text) return;
      if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () {
          showToast("Copied.");
        }, copyFailed);
        return;
      }
      if (legacyCopy(text)) showToast("Copied.");
      else copyFailed();
    }

    function syncPasteDialog() {
      if (!pasteDialog.open || !pasteTab) return;
      var connected = pasteTab.state === "connected";
      pasteSendBtn.disabled = !connected;
      pasteHint.textContent = connected ? PASTE_HINT : PASTE_HINT_CLOSED;
    }

    function openPasteDialog() {
      var tab = activeTab();
      if (!tab || tab.state !== "connected") return;
      pasteTab = tab;
      pasteText.value = "";
      pasteSendBtn.disabled = false;
      pasteHint.textContent = PASTE_HINT;
      pasteDialog.showModal();
      pasteText.focus();
    }

    function sendPaste() {
      var tab = pasteTab;
      if (!tab || !pasteDialog.open || pasteSendBtn.disabled) return;
      if (tab.state !== "connected") return;
      var text = pasteText.value;
      if (!text) return;
      tab.term.paste(text);
      pasteDialog.close();
      tab.term.focus();
    }

    /* ---- new tab dialog ---- */

    function requestNewTab() {
      if (signInExpired) return;
      probeCapacity().then(function () {
        if (signInExpired) return;
        if (isAtCap()) {
          updateNewTabState();
          showToast(CAPACITY_FULL_COPY);
          return;
        }
        openNewTabDialog();
      });
    }

    function openNewTabDialog() {
      if (!targets.length || newTabDialog.open) return;
      var preferred = (lastOpenedTarget && findTarget(lastOpenedTarget))
        ? lastOpenedTarget : targets[0].id;
      targetSelect.value = preferred;
      targetSelect.title = labelOf(preferred);
      newTabDialog.showModal();
      newTabCancel.focus();
    }

    function confirmNewTab() {
      var target = findTarget(targetSelect.value);
      if (!target) return;
      newTabDialog.close();
      openTab(target);
    }

    /* ---- keyboard ---- */

    function onGlobalKey(event) {
      if (event.defaultPrevented) return;
      if (settingsOpen()) return;
      if (document.querySelector("dialog[open]")) return;
      if (!event.ctrlKey || !event.shiftKey || event.altKey || event.metaKey) return;
      if (event.code !== "Space") return;
      var tab = activeTab();
      if (!tab) return;
      event.preventDefault();
      event.stopPropagation();
      if (termEl.contains(document.activeElement)) tab.tabEl.focus();
      else tab.term.focus();
    }

    function onTablistKeyDown(event) {
      if (!tabs.length) return;
      var focused = null;
      for (var i = 0; i < tabs.length; i += 1) {
        if (tabs[i].tabEl === document.activeElement) {
          focused = tabs[i];
          break;
        }
      }
      if (!focused) return;
      var index = tabs.indexOf(focused);
      var handled = true;

      if (event.key === "ArrowLeft") {
        index = (index - 1 + tabs.length) % tabs.length;
      } else if (event.key === "ArrowRight") {
        index = (index + 1) % tabs.length;
      } else if (event.key === "Home") {
        index = 0;
      } else if (event.key === "End") {
        index = tabs.length - 1;
      } else if (event.key === "Delete") {
        event.preventDefault();
        closeTab(focused);
        return;
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        activateTab(focused, { focus: "tab" });
        return;
      } else {
        handled = false;
      }
      if (!handled) return;

      event.preventDefault();
      var next = tabs[index];
      activateTab(next, { focus: "tab" });
      next.tabEl.focus();
    }

    /* ---- motion ---- */

    function applyMotionPreference() {
      var blink = blinkOption();
      tabs.forEach(function (tab) {
        tab.term.options.cursorBlink = blink;
      });
      syncBlinkControl();
    }

    /* ---- device pixel ratio ---- */

    var dprQuery = null;

    function onDprChange() {
      watchDpr();
      scheduleFit();
    }

    function watchDpr() {
      if (dprQuery && dprQuery.removeEventListener) {
        dprQuery.removeEventListener("change", onDprChange);
      }
      var dpr = window.devicePixelRatio || 1;
      dprQuery = window.matchMedia("(resolution: " + dpr + "dppx)");
      dprQuery.addEventListener("change", onDprChange);
    }

    /* ---- settings page: view and history ---- */

    function onSettingsLink(event) {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
        return;
      }
      event.preventDefault();
      openSettingsPage(true);
    }

    function onSettingsBack(event) {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
        return;
      }
      event.preventDefault();
      exitSettings();
    }

    function onSettingsKeydown(event) {
      if (!settingsOpen() || event.defaultPrevented) return;
      if (event.key !== "Escape") return;
      event.preventDefault();
      exitSettings();
    }

    function onPopState() {
      var onSettings = window.location.pathname === SETTINGS_PATH;
      if (onSettings && !settingsOpen()) openSettingsPage(false);
      else if (!onSettings && settingsOpen()) closeSettingsPage();
    }

    /* The server already reveals the page and inerts the console on a direct
       /settings load. This normalises the history entry and fills the form. */
    function initSettingsPage() {
      var prior = null;
      try {
        prior = window.history.state;
      } catch (err) {
        prior = null;
      }
      try {
        if (initialView === "settings") {
          var state = prior && prior.from === "console" ? prior : { view: "settings" };
          window.history.replaceState(state, "", SETTINGS_PATH);
        } else {
          window.history.replaceState({ view: "console" }, "", CONSOLE_PATH);
        }
      } catch (err) {
        /* History is a convenience; the view still opens. */
      }
      if (initialView === "settings") openSettingsPage(false);
      if (settingsBtn) settingsBtn.addEventListener("click", onSettingsLink);
      if (settingsBack) settingsBack.addEventListener("click", onSettingsBack);
      if (settingsReset) settingsReset.addEventListener("click", resetSettingsForm);
      if (settingsSave) settingsSave.addEventListener("click", saveSettings);
      document.addEventListener("keydown", onSettingsKeydown);
      window.addEventListener("popstate", onPopState);
    }

    function startConsole() {
      if (!terminalReady) return;
      probeCapacity();
      if (targets.length) {
        openTab(findTarget(lastOpenedTarget) || targets[0]);
        return;
      }
      active = null;
      setBarEmpty(true);
      termEl.hidden = true;
      endBarEl.hidden = true;
      emptyEl.hidden = false;
      updateDocumentTitle();
      updateNewTabState();
      emptyNewBtn.focus();
    }

    /* ---- wiring ---- */

    buildTargetOptions();
    targetSelect.addEventListener("change", function () {
      targetSelect.title = labelOf(targetSelect.value);
    });
    newTabCancel.addEventListener("click", function () {
      newTabDialog.close();
    });
    newTabOpen.addEventListener("click", confirmNewTab);
    pasteCancel.addEventListener("click", function () {
      pasteDialog.close();
    });
    pasteSendBtn.addEventListener("click", sendPaste);
    pasteText.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && event.ctrlKey && !event.altKey && !event.metaKey && !event.shiftKey) {
        event.preventDefault();
        sendPaste();
      }
    });
    pasteDialog.addEventListener("close", function () {
      var tab = pasteTab;
      pasteTab = null;
      if (!tab || tab.state === "connected" || tab !== activeTab()) return;
      if (!endBarEl.hidden) reconnectBtn.focus();
      else if (tab.panel && tab.panel.el.parentNode === scrimEl) tab.panel.focusTarget.focus();
    });

    newTabBtn.addEventListener("click", requestNewTab);
    emptyNewBtn.addEventListener("click", requestNewTab);
    pasteBtn.addEventListener("click", openPasteDialog);
    copyBtn.addEventListener("click", copySelection);
    reconnectBtn.addEventListener("click", function () {
      reconnectTab(activeTab());
    });
    tabListEl.addEventListener("keydown", onTablistKeyDown);
    document.addEventListener("keydown", onGlobalKey, true);
    window.addEventListener("resize", scheduleFit);
    window.addEventListener("resize", updateScrollFade);
    window.addEventListener("resize", positionToast);

    if (window.ResizeObserver) {
      var termObserver = new ResizeObserver(function () {
        scheduleFit();
      });
      termObserver.observe(termEl);
    }

    if (motionQuery.addEventListener) {
      motionQuery.addEventListener("change", applyMotionPreference);
    }

    /* ---- start ---- */

    lastOpenedTarget = findTarget(config.default_target)
      ? config.default_target
      : (targets.length ? targets[0].id : null);
    updateNewTabState();
    updateScrollFade();
    initSettingsPage();

    if (!terminalReady) {
      if (window.console && window.console.error) {
        window.console.error("xterm.js or the fit addon did not load; the console cannot start.");
      }
      /* Settings needs no terminal, so keep its link reachable and hide only
         the session fields rather than the bar. */
      setBarEmpty(true);
      return;
    }

    if (!settingsOpen()) startConsole();
    watchDpr();
  }

  /* =========================================================================
     Boot
     ========================================================================= */

  function boot() {
    if (byId("wt-login-form")) initLogin();
    else if (byId("wt-app")) initConsole();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();

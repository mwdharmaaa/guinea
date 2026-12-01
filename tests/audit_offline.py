#!/usr/bin/env python3
"""Offline and no-network security audit for the single-file product shell.

The reskinned shell must look like a real product while remaining a sealed
offline exhibit. This audit enforces two independent layers:

1. Static inspection of index.html (no browser required):
   every reference-bearing attribute, CSS @import and url(), form action,
   meta refresh, base element, network capable JavaScript API, sensitive
   input field, embedded credential pattern, and persistence call site.

2. Runtime inspection in headless Chrome over a raw DevTools Protocol
   WebSocket session:
   real page network activity captured through the Network domain, API
   probes installed before any application script executes, post-interaction
   storage forensics (localStorage, sessionStorage, cookies, IndexedDB,
   Cache API, window.name), rendered DOM validation, and file:// routing
   safety including pushState target discipline.

Exit code is zero only when both layers report zero violations. Warnings are
printed for behavior that is legal but suspicious (for example a non-sensitive
theme preference write) so reviewers can see it without blocking the gate.
"""

import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_PATH = os.path.join(PROJECT_ROOT, "index.html")

W3C_NAMESPACE_PREFIXES = ("http://www.w3.org/", "https://www.w3.org/")

REMOTE_SCHEMES = ("http", "https", "ws", "wss", "ftp", "ftps", "sftp")

RUNTIME_ALLOWED_SCHEMES = {"file", "data", "blob", "about"}

SENSITIVE_AUTOCOMPLETE = {
    "current-password",
    "new-password",
    "one-time-code",
    "cc-name",
    "cc-given-name",
    "cc-additional-name",
    "cc-family-name",
    "cc-number",
    "cc-exp",
    "cc-exp-month",
    "cc-exp-year",
    "cc-csc",
    "cc-type",
}

CARD_FIELD_RE = re.compile(
    r"(?:^|[^a-z0-9])(card[-_]?number|cardnum|ccnum|cc[-_]?number|creditcard|cvv|cvc|card[-_]?security|iban|pan)(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)

SENSITIVE_KEY_RE = re.compile(
    r"(pass(word|wd)?|secret|token|auth|session|credential|api[_-]?key|access[_-]?key|"
    r"private[_-]?key|card|cc[-_]?num|cvv|cvc|ssn|username|email|profile|trust)",
    re.IGNORECASE,
)

TOKEN_PATTERNS = (
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("bearer", re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]{16,}=*")),
)

NETWORK_API_PATTERNS = (
    ("fetch", re.compile(r"\bfetch\s*\(")),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")),
    ("WebSocket", re.compile(r"\bWebSocket\b")),
    ("EventSource", re.compile(r"\bEventSource\b")),
    ("sendBeacon", re.compile(r"\bsendBeacon\s*\(")),
    ("serviceWorker.register", re.compile(r"serviceWorker\s*\.\s*register\s*\(")),
    ("importScripts", re.compile(r"\bimportScripts\s*\(")),
    ("new Worker", re.compile(r"\bnew\s+(?:Shared)?Worker\s*\(")),
    ("dynamic import", re.compile(r"\bimport\s*\(")),
    ("module import", re.compile(r"(?m)^\s*import\s+[\w{*]")),
)

MARKERS = (
    "AuditProbeNameMarker",
    "audit.probe.marker@example.test",
    "AuditProbeSecretMarker9f2c",
)

PROBE_JS = r"""
(() => {
  if (window.__AUDIT_PROBE__) { return; }
  const probe = {
    network: [],
    navigation: [],
    windowOpen: [],
    storage: [],
    cookie: [],
    serviceWorker: [],
    indexedDB: [],
    cache: [],
    history: [],
    markers: __AUDIT_MARKERS__
  };
  try {
    Object.defineProperty(window, "__AUDIT_PROBE__", {
      value: probe,
      enumerable: false,
      configurable: false,
      writable: false
    });
  } catch (error) {
    return;
  }
  const markers = probe.markers || [];
  const sensitivePattern = /(password|passwd|secret|token|auth|session|credential|api[_-]?key|access[_-]?key|private[_-]?key|card|cvv|cvc|ssn|username|email|profile|trust)/i;
  const tokenPattern = /(gh[pousr]_|sk-|AKIA|xox[baprs]-|eyJ[A-Za-z0-9_-]{8,}\.)/;
  const clip = (value, limit) => {
    try { return String(value).slice(0, limit || 200); } catch (error) { return "[unreadable]"; }
  };
  const record = (bucket, entry) => {
    try { probe[bucket].push(entry); } catch (error) { /* probe must never break the page */ }
  };
  const looksSensitive = (key, value) => {
    let text = "";
    try { text = String(value === undefined || value === null ? "" : value); } catch (error) { text = ""; }
    const keyText = String(key === undefined || key === null ? "" : key);
    for (let index = 0; index < markers.length; index += 1) {
      if (text.indexOf(markers[index]) !== -1 || keyText.indexOf(markers[index]) !== -1) { return true; }
    }
    if (sensitivePattern.test(keyText)) { return true; }
    if (text.length > 40 && tokenPattern.test(text)) { return true; }
    return false;
  };
  const describe = (value) => {
    try {
      const parsed = new URL(String(value), document.baseURI);
      return {
        scheme: parsed.protocol.replace(":", ""),
        host: parsed.host,
        href: clip(parsed.href, 300)
      };
    } catch (error) {
      return { scheme: "unparseable", host: "", href: clip(value, 200) };
    }
  };
  const patch = (target, method, wrapper) => {
    try {
      if (!target || typeof target[method] !== "function") { return; }
      const native = target[method];
      target[method] = wrapper(native);
    } catch (error) { /* read-only host object, static audit still covers it */ }
  };

  patch(window, "fetch", (native) => function () {
    const input = arguments[0];
    const target = (input && typeof input === "object" && input.url) ? input.url : input;
    record("network", Object.assign({ api: "fetch" }, describe(target)));
    return native.apply(this, arguments);
  });

  patch(window.navigator, "sendBeacon", (native) => function () {
    record("network", Object.assign({ api: "sendBeacon" }, describe(arguments[0])));
    return native.apply(this, arguments);
  });

  patch(window.XMLHttpRequest && window.XMLHttpRequest.prototype, "open", (native) => function () {
    record("network", Object.assign({ api: "xhr" }, describe(arguments[1])));
    return native.apply(this, arguments);
  });

  try {
    if (typeof window.WebSocket === "function") {
      const NativeWebSocket = window.WebSocket;
      window.WebSocket = new Proxy(NativeWebSocket, {
        construct(target, args) {
          record("network", Object.assign({ api: "websocket" }, describe(args[0])));
          return Reflect.construct(target, args);
        }
      });
    }
  } catch (error) { /* static audit covers constructor usage */ }

  try {
    if (typeof window.EventSource === "function") {
      const NativeEventSource = window.EventSource;
      window.EventSource = new Proxy(NativeEventSource, {
        construct(target, args) {
          record("network", Object.assign({ api: "eventsource" }, describe(args[0])));
          return Reflect.construct(target, args);
        }
      });
    }
  } catch (error) { /* static audit covers constructor usage */ }

  patch(navigator.serviceWorker, "register", (native) => function () {
    record("serviceWorker", { url: clip(arguments[0]) });
    return native.apply(this, arguments);
  });

  patch(Storage.prototype, "setItem", (native) => function (key, value) {
    let area = "storage";
    try {
      if (this === window.localStorage) { area = "localStorage"; }
      else if (this === window.sessionStorage) { area = "sessionStorage"; }
    } catch (error) { /* opaque origin */ }
    let length = 0;
    try { length = String(value === undefined || value === null ? "" : value).length; } catch (error) { length = 0; }
    record("storage", { area: area, key: clip(key, 120), valueLength: length, sensitive: looksSensitive(key, value) });
    return native.apply(this, arguments);
  });

  try {
    const cookieDescriptor = Object.getOwnPropertyDescriptor(Document.prototype, "cookie");
    if (cookieDescriptor && typeof cookieDescriptor.set === "function" && cookieDescriptor.configurable) {
      Object.defineProperty(Document.prototype, "cookie", {
        configurable: true,
        enumerable: cookieDescriptor.enumerable,
        get() { return cookieDescriptor.get.call(this); },
        set(value) {
          const raw = clip(value, 300);
          const name = clip(String(value).split("=")[0], 80);
          record("cookie", { name: name, valueLength: String(value).length, sensitive: looksSensitive(name, raw) });
          return cookieDescriptor.set.call(this, value);
        }
      });
    }
  } catch (error) { /* cookie setter trap unavailable */ }

  try {
    if (window.indexedDB && typeof window.indexedDB.open === "function") {
      const nativeOpen = window.indexedDB.open.bind(window.indexedDB);
      window.indexedDB.open = function (name) {
        record("indexedDB", { name: clip(name) });
        return nativeOpen.apply(null, arguments);
      };
    }
  } catch (error) { /* static audit covers IndexedDB usage */ }

  try {
    if (window.caches && typeof window.caches.open === "function") {
      const nativeCacheOpen = window.caches.open.bind(window.caches);
      window.caches.open = function (name) {
        record("cache", { name: clip(name) });
        return nativeCacheOpen.apply(null, arguments);
      };
    }
  } catch (error) { /* static audit covers Cache API usage */ }

  try {
    const nativeWindowOpen = window.open;
    window.open = function () {
      record("windowOpen", { url: clip(arguments[0]), target: clip(arguments[1], 80) });
      return nativeWindowOpen.apply(window, arguments);
    };
  } catch (error) { /* window.open not writable */ }

  try {
    const locationPrototype = Location.prototype;
    if (typeof locationPrototype.assign === "function") {
      const nativeAssign = locationPrototype.assign;
      locationPrototype.assign = function (url) {
        record("navigation", { api: "assign", url: clip(url) });
        return nativeAssign.call(this, url);
      };
    }
    if (typeof locationPrototype.replace === "function") {
      const nativeReplace = locationPrototype.replace;
      locationPrototype.replace = function (url) {
        record("navigation", { api: "replace", url: clip(url) });
        return nativeReplace.call(this, url);
      };
    }
    const hrefDescriptor = Object.getOwnPropertyDescriptor(Location.prototype, "href");
    if (hrefDescriptor && hrefDescriptor.set && hrefDescriptor.configurable) {
      Object.defineProperty(Location.prototype, "href", {
        configurable: true,
        enumerable: hrefDescriptor.enumerable,
        get() { return hrefDescriptor.get.call(this); },
        set(value) {
          record("navigation", { api: "href", url: clip(value) });
          return hrefDescriptor.set.call(this, value);
        }
      });
    }
  } catch (error) { /* navigation traps unavailable */ }

  try {
    if (window.history && typeof window.history.pushState === "function") {
      const nativePushState = window.history.pushState;
      window.history.pushState = function () {
        record("history", { api: "pushState", url: clip(arguments[2]) });
        return nativePushState.apply(this, arguments);
      };
      const nativeReplaceState = window.history.replaceState;
      if (typeof nativeReplaceState === "function") {
        window.history.replaceState = function () {
          record("history", { api: "replaceState", url: clip(arguments[2]) });
          return nativeReplaceState.apply(this, arguments);
        };
      }
    }
  } catch (error) { /* history traps unavailable */ }
})();
"""

INITIAL_STATE_JS = r"""
(() => {
  const chaos = window.chaos || null;
  return {
    readyState: document.readyState,
    href: location.href,
    protocol: location.protocol,
    baseURI: document.baseURI,
    qaOverlay: document.documentElement.dataset ? (document.documentElement.dataset.qaOverlay || null) : null,
    chaosType: typeof window.chaos,
    chaosEnabled: chaos ? chaos.enabled : null,
    routeState: window.__QA_ROUTE_STATE ? { route: window.__QA_ROUTE_STATE.route || null } : null,
    scriptSrcCount: document.querySelectorAll("script[src]").length,
    linkHrefCount: document.querySelectorAll("link[href]").length,
    iframeSrcCount: document.querySelectorAll("iframe[src]").length
  };
})()
"""

INTERACTION_JS = r"""
(async () => {
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const steps = [];
  const note = (step, outcome) => { steps.push({ step: step, outcome: String(outcome).slice(0, 160) }); };
  const run = (step, action) => {
    try {
      const result = action();
      if (result && typeof result.then === "function") {
        return result.then(() => note(step, "ok")).catch((error) => note(step, "async error: " + (error && error.message ? error.message : error)));
      }
      note(step, "ok");
    } catch (error) {
      note(step, "error: " + (error && error.message ? error.message : error));
    }
    return null;
  };
  const setValue = (element, value) => {
    const descriptor = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), "value");
    if (descriptor && descriptor.set) { descriptor.set.call(element, value); }
    else { element.value = value; }
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  };

  const routes = ["#/analytics", "#/settings", "#/audit-unknown-route", "#/dashboard"];
  for (const route of routes) {
    run("route:" + route, () => { window.location.hash = route; });
    await wait(140);
  }

  run("qa-shortcut-open", () => {
    const target = (document.activeElement && typeof document.activeElement.dispatchEvent === "function")
      ? document.activeElement
      : document.body;
    target.dispatchEvent(new KeyboardEvent("keydown", {
      key: "Q",
      code: "KeyQ",
      altKey: true,
      shiftKey: true,
      ctrlKey: false,
      metaKey: false,
      repeat: false,
      bubbles: true,
      cancelable: true,
      composed: true
    }));
  });
  await wait(140);
  note("qaOverlay-after-shortcut", document.documentElement.dataset ? (document.documentElement.dataset.qaOverlay || "undefined") : "no-dataset");

  if (window.chaos && window.chaos.actions) {
    run("chaos:popup", () => window.chaos.actions.popup());
    await wait(220);
    run("modal-escape", () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true, cancelable: true })));
    run("chaos:mutate", () => window.chaos.actions.mutate());
    await wait(140);
  }

  const form = document.querySelector('[data-qa="profile-form"]');
  if (form) {
    const nameField = form.querySelector('[data-qa="profile-name"]');
    const emailField = form.querySelector('[data-qa="profile-email"]');
    run("profile-fill", () => {
      if (nameField) { setValue(nameField, "__NAME_MARKER__"); }
      if (emailField) { setValue(emailField, "__EMAIL_MARKER__"); }
    });
    run("profile-submit", () => {
      const button = form.querySelector('[data-qa="profile-submit"]');
      if (button) { button.click(); }
      else { form.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); }
    });
    await wait(520);
  }

  const trustInput = document.querySelector('[data-qa="dynamic-target-input"]');
  if (trustInput) {
    run("trust-input", () => setValue(trustInput, "__SECRET_MARKER__"));
  }

  const dynamicButton = document.querySelector('[data-qa="dynamic-target-btn"]');
  if (dynamicButton) {
    run("dynamic-target-click", () => dynamicButton.click());
  }

  const search = document.querySelector("#event-log-search");
  if (search) {
    run("event-log-search", () => setValue(search, "probe"));
  }
  const copyButton = document.querySelector("#event-log-copy");
  if (copyButton) {
    run("event-log-copy", () => copyButton.click());
  }
  await wait(160);

  if (window.chaos && window.chaos.actions) {
    run("chaos:shield", () => window.chaos.actions.shield());
  }
  await wait(140);
  return steps;
})()
"""

SNAPSHOT_JS = r"""
(async () => {
  const probe = window.__AUDIT_PROBE__ || null;
  const markers = probe && Array.isArray(probe.markers) ? probe.markers : [];
  const sensitivePattern = /(password|passwd|secret|token|auth|session|credential|api[_-]?key|access[_-]?key|private[_-]?key|card|cvv|cvc|ssn|username|email|profile|trust)/i;
  const tokenPattern = /(gh[pousr]_|sk-|AKIA|xox[baprs]-|eyJ[A-Za-z0-9_-]{8,}\.)/;
  const looksSensitive = (key, value) => {
    let text = "";
    try { text = String(value === undefined || value === null ? "" : value); } catch (error) { text = ""; }
    const keyText = String(key === undefined || key === null ? "" : key);
    for (let index = 0; index < markers.length; index += 1) {
      if (text.indexOf(markers[index]) !== -1 || keyText.indexOf(markers[index]) !== -1) { return true; }
    }
    if (sensitivePattern.test(keyText)) { return true; }
    if (text.length > 40 && tokenPattern.test(text)) { return true; }
    return false;
  };
  const clip = (value, limit) => { try { return String(value).slice(0, limit || 200); } catch (error) { return "[unreadable]"; } };
  const readArea = (getArea) => {
    try {
      const area = getArea();
      const entries = [];
      for (let index = 0; index < area.length; index += 1) {
        const key = area.key(index);
        let value = "";
        try { value = area.getItem(key); } catch (error) { value = ""; }
        entries.push({
          key: clip(key, 120),
          valueLength: String(value === undefined || value === null ? "" : value).length,
          sensitive: looksSensitive(key, value)
        });
      }
      return { ok: true, entries: entries };
    } catch (error) {
      return { ok: false, error: clip(error && error.name ? error.name : error, 80) };
    }
  };

  const cookies = (() => {
    try {
      const raw = document.cookie || "";
      return {
        ok: true,
        names: raw.split(";").map((part) => part.split("=")[0].trim()).filter(Boolean).map((name) => ({
          name: clip(name, 80),
          sensitive: sensitivePattern.test(name)
        }))
      };
    } catch (error) {
      return { ok: false, error: clip(error && error.name ? error.name : error, 80) };
    }
  })();

  let databases = [];
  try {
    databases = (window.indexedDB && typeof window.indexedDB.databases === "function")
      ? (await window.indexedDB.databases()).map((database) => clip(database && database.name ? database.name : "", 80))
      : [];
  } catch (error) {
    databases = { error: clip(error && error.name ? error.name : error, 80) };
  }

  let cacheKeys = [];
  try {
    cacheKeys = (typeof window.caches !== "undefined" && window.caches && typeof window.caches.keys === "function")
      ? (await window.caches.keys()).map((key) => clip(key, 80))
      : [];
  } catch (error) {
    cacheKeys = { error: clip(error && error.name ? error.name : error, 80) };
  }

  let windowName = { length: 0, sensitive: false };
  try {
    const value = String(window.name === undefined || window.name === null ? "" : window.name);
    windowName = { length: value.length, sensitive: looksSensitive("window.name", value) };
  } catch (error) {
    windowName = { length: 0, sensitive: false, error: clip(error && error.name ? error.name : error, 80) };
  }

  const inputs = Array.from(document.querySelectorAll("input, textarea, select")).map((element) => ({
    tag: element.tagName.toLowerCase(),
    type: String(element.getAttribute("type") || "").toLowerCase(),
    name: clip(element.getAttribute("name") || "", 80),
    id: clip(element.getAttribute("id") || "", 80),
    autocomplete: String(element.getAttribute("autocomplete") || "").toLowerCase(),
    valueLength: String(element.value === undefined || element.value === null ? "" : element.value).length
  }));

  const forms = Array.from(document.querySelectorAll("form")).map((form) => ({
    id: clip(form.getAttribute("id") || "", 80),
    action: form.getAttribute("action"),
    method: String(form.getAttribute("method") || "").toLowerCase()
  }));

  const remoteAttributes = [];
  const attributeNames = ["src", "srcset", "href", "poster", "data", "xlink:href"];
  document.querySelectorAll("*").forEach((element) => {
    for (const name of attributeNames) {
      let value = null;
      try { value = element.getAttribute(name); } catch (error) { value = null; }
      if (!value) { continue; }
      let candidate = String(value).trim();
      if (name === "srcset") { candidate = candidate.split(",")[0].trim().split(/\s+/)[0]; }
      const lowered = candidate.toLowerCase();
      const remote = lowered.indexOf("http://") === 0 || lowered.indexOf("https://") === 0 ||
        lowered.indexOf("ws://") === 0 || lowered.indexOf("wss://") === 0 || lowered.indexOf("//") === 0;
      if (!remote) { continue; }
      if (lowered.indexOf("http://www.w3.org/") === 0 || lowered.indexOf("https://www.w3.org/") === 0) { continue; }
      remoteAttributes.push({ tag: element.tagName.toLowerCase(), attribute: name, value: clip(candidate, 160) });
    }
  });

  const html = document.documentElement.outerHTML;
  const tokenChecks = [
    ["github_pat", /github_pat_[A-Za-z0-9_]{20,}/],
    ["github_token", /gh[pousr]_[A-Za-z0-9]{20,}/],
    ["openai_key", /sk-[A-Za-z0-9_-]{20,}/],
    ["aws_access_key", /AKIA[0-9A-Z]{16}/],
    ["slack_token", /xox[baprs]-[A-Za-z0-9-]{10,}/],
    ["private_key", /-----BEGIN [A-Z ]*PRIVATE KEY-----/],
    ["jwt", /eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/]
  ];
  const tokens = tokenChecks.filter((entry) => entry[1].test(html)).map((entry) => entry[0]);

  return {
    href: location.href,
    protocol: location.protocol,
    baseURI: document.baseURI,
    local: readArea(() => window.localStorage),
    session: readArea(() => window.sessionStorage),
    cookies: cookies,
    databases: databases,
    cacheKeys: cacheKeys,
    windowName: windowName,
    inputs: inputs,
    forms: forms,
    baseElement: document.querySelector("base") ? { href: document.querySelector("base").getAttribute("href") } : null,
    remoteAttributes: remoteAttributes,
    tokens: tokens,
    scriptSrcCount: document.querySelectorAll("script[src]").length,
    probe: probe ? {
      network: probe.network,
      navigation: probe.navigation,
      windowOpen: probe.windowOpen,
      storage: probe.storage,
      cookie: probe.cookie,
      serviceWorker: probe.serviceWorker,
      indexedDB: probe.indexedDB,
      cache: probe.cache,
      history: probe.history
    } : null
  };
})()
"""

FINAL_STATE_JS = r"""
(() => ({
  href: location.href,
  protocol: location.protocol,
  qaOverlay: document.documentElement.dataset ? (document.documentElement.dataset.qaOverlay || null) : null,
  chaosEnabled: window.chaos ? window.chaos.enabled : null,
  routeState: window.__QA_ROUTE_STATE ? { route: window.__QA_ROUTE_STATE.route || null } : null,
  scriptSrcCount: document.querySelectorAll("script[src]").length
}))()
"""


class AuditError(RuntimeError):
    """Raised when the runtime audit cannot complete for infrastructure reasons."""


class Report:
    def __init__(self):
        self.passes = 0
        self.failures = []
        self.warnings = []
        self.section_name = None

    def section(self, name):
        self.section_name = name
        print("")
        print(f"[{name}]")

    def check(self, ok, label, detail=""):
        if ok:
            self.passes += 1
            print(f"  PASS  {label}")
            return True
        self.failures.append((label, detail))
        print(f"  FAIL  {label}")
        if detail:
            print(f"        {detail}")
        return False

    def warn(self, label, detail=""):
        self.warnings.append((label, detail))
        print(f"  WARN  {label}")
        if detail:
            print(f"        {detail}")

    def note(self, label, detail=""):
        print(f"  NOTE  {label}")
        if detail:
            print(f"        {detail}")

    def finish(self):
        print("")
        print("=" * 57)
        print("  OFFLINE AUDIT SUMMARY")
        print("=" * 57)
        print(f"  Checks passed : {self.passes}")
        print(f"  Warnings      : {len(self.warnings)}")
        print(f"  Failures      : {len(self.failures)}")
        if self.warnings:
            print("  Warning detail:")
            for label, detail in self.warnings:
                print(f"    - {label}{(': ' + detail) if detail else ''}")
        if self.failures:
            print("  Failure detail:")
            for label, detail in self.failures:
                print(f"    - {label}{(': ' + detail) if detail else ''}")
            print("")
            print("OFFLINE AUDIT FAILED")
            return 1
        print("")
        print("OFFLINE AUDIT PASSED: sealed local exhibit, no sensitive persistence")
        return 0


class ShellParser(HTMLParser):
    """Collects start tags plus raw script and style bodies for static audit."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.scripts = []
        self.styles = []
        self._active = None

    def handle_starttag(self, tag, attrs):
        lowered = tag.lower()
        collected = {}
        for name, value in attrs:
            collected[name.lower()] = "" if value is None else value
        self.tags.append({"tag": lowered, "attrs": collected, "line": self.getpos()[0]})
        if lowered == "script":
            self._active = {"kind": "script", "attrs": collected, "chunks": [], "line": self.getpos()[0]}
        elif lowered == "style":
            self._active = {"kind": "style", "attrs": collected, "chunks": [], "line": self.getpos()[0]}

    def handle_data(self, data):
        if self._active is not None:
            self._active["chunks"].append(data)

    def handle_endtag(self, tag):
        if self._active is not None and tag.lower() == self._active["kind"]:
            text = "".join(self._active["chunks"])
            record = (self._active["attrs"], text, self._active["line"])
            if self._active["kind"] == "script":
                self.scripts.append(record)
            else:
                self.styles.append(record)
            self._active = None


def summarize(items, limit=3):
    cleaned = [str(item) for item in items]
    if not cleaned:
        return ""
    head = "; ".join(cleaned[:limit])
    if len(cleaned) > limit:
        head += f" (+{len(cleaned) - limit} more)"
    return head


def is_namespace_reference(value):
    lowered = (value or "").strip().lower()
    return any(lowered.startswith(prefix) for prefix in W3C_NAMESPACE_PREFIXES)


def classify_reference(value):
    """Return a violation category for a reference value, or None when local."""
    if value is None:
        return None
    raw = str(value).strip()
    if raw == "":
        return None
    lowered = raw.lower()
    if lowered.startswith("#") or lowered.startswith("data:") or lowered.startswith("about:") or lowered.startswith("blob:"):
        return None
    if lowered.startswith("javascript:"):
        return "inline_javascript"
    if lowered.startswith("//"):
        return "protocol_relative"
    if lowered.startswith("/"):
        return "root_relative"
    if is_namespace_reference(raw):
        return None
    scheme_match = re.match(r"^([a-z][a-z0-9+.-]*):", lowered)
    if scheme_match:
        scheme = scheme_match.group(1)
        if scheme in REMOTE_SCHEMES:
            return "external"
        if scheme == "file":
            return None
        if scheme in ("mailto", "tel"):
            return "external_app"
        return f"unknown_scheme:{scheme}"
    return None


def collect_attribute_references(tags):
    findings = []
    monitored = (
        ("script", "src"),
        ("link", "href"),
        ("img", "src"),
        ("img", "srcset"),
        ("source", "src"),
        ("source", "srcset"),
        ("iframe", "src"),
        ("object", "data"),
        ("embed", "src"),
        ("video", "src"),
        ("video", "poster"),
        ("audio", "src"),
        ("track", "src"),
        ("input", "src"),
        ("use", "href"),
        ("use", "xlink:href"),
        ("image", "href"),
        ("image", "xlink:href"),
        ("a", "href"),
        ("area", "href"),
        ("form", "action"),
        ("base", "href"),
        ("html", "manifest"),
        ("blockquote", "cite"),
        ("q", "cite"),
        ("body", "background"),
        ("table", "background"),
    )
    for entry in tags:
        for tag_name, attribute in monitored:
            if entry["tag"] != tag_name:
                continue
            if attribute not in entry["attrs"]:
                continue
            value = entry["attrs"][attribute]
            if attribute in ("srcset",):
                value = value.split(",")[0].strip().split(" ")[0]
            category = classify_reference(value)
            if category is not None:
                findings.append({
                    "category": category,
                    "tag": tag_name,
                    "attribute": attribute,
                    "value": str(entry["attrs"][attribute])[:160],
                    "line": entry["line"],
                })
    return findings


def collect_css_references(styles, tags):
    findings = []
    sources = [(text, f"style block line {line}") for _attrs, text, line in styles]
    sources.extend(
        (entry["attrs"]["style"], f"inline style line {entry['line']}")
        for entry in tags
        if "style" in entry["attrs"]
    )
    for css, origin in sources:
        for match in re.finditer(r"@import\s+(?:url\(\s*)?['\"]?([^'\")\s;]+)", css, re.IGNORECASE):
            value = match.group(1)
            category = classify_reference(value)
            if category is not None:
                findings.append({"category": category, "origin": origin, "value": value[:160]})
        for match in re.finditer(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", css, re.IGNORECASE):
            value = match.group(2).strip()
            if value.startswith("#") or value.startswith("data:"):
                continue
            category = classify_reference(value)
            if category is not None:
                findings.append({"category": category, "origin": origin, "value": value[:160]})
    return findings


def static_audit(html_path, report):
    with open(html_path, "r", encoding="utf-8") as handle:
        html = handle.read()

    parser = ShellParser()
    parser.feed(html)
    parser.close()
    tags, scripts, styles = parser.tags, parser.scripts, parser.styles

    script_text = "\n".join(text for _attrs, text, _line in scripts)
    handler_text = "\n".join(
        value for entry in tags for name, value in entry["attrs"].items() if name.startswith("on")
    )
    js_text = script_text + "\n" + handler_text

    report.check(len(html) > 0, "index.html is readable", f"{len(html)} characters")

    external_urls = []
    for match in re.finditer(r"(?i)\b(?:https?|wss?|ftps?|sftp)://[^\s\"'<>`\\]+", html):
        url = match.group(0)
        if is_namespace_reference(url):
            continue
        line = html.count("\n", 0, match.start()) + 1
        external_urls.append(f"line {line}: {url[:140]}")
    escaped_urls = []
    for match in re.finditer(r"(?i)\b(?:https?|wss?):(?:\\?/){2}[a-z0-9.-]+", html):
        scheme_probe = match.group(0).replace("\\/", "/")
        if is_namespace_reference(scheme_probe):
            continue
        escaped_urls.append(match.group(0)[:140])
    report.check(
        not external_urls,
        "no absolute external URL literal in index.html",
        summarize(external_urls),
    )
    report.check(
        not escaped_urls,
        "no escaped or protocol-relative external URL literal",
        summarize(escaped_urls),
    )

    attribute_findings = collect_attribute_references(tags)
    external_attributes = [f"{item['tag']}[{item['attribute']}]={item['value']}" for item in attribute_findings]
    report.check(
        not attribute_findings,
        "no remote, protocol-relative, root-relative, or inline javascript reference attribute",
        summarize(external_attributes),
    )

    css_findings = collect_css_references(styles, tags)
    report.check(
        not css_findings,
        "no remote CSS @import or url() reference",
        summarize([f"{item['origin']}: {item['value']}" for item in css_findings]),
    )

    script_sources = [entry for entry in tags if entry["tag"] == "script" and entry["attrs"].get("src")]
    report.check(
        not script_sources,
        "no external script src attribute",
        summarize([f"line {entry['line']}: {entry['attrs'].get('src')}" for entry in script_sources]),
    )

    module_sources = [
        entry for entry in tags
        if entry["tag"] == "script" and "module" in entry["attrs"].get("type", "").lower()
    ]
    report.check(
        not module_sources,
        "no module script tags (file:// CORS restriction)",
        summarize([f"line {entry['line']}" for entry in module_sources]),
    )

    network_apis = []
    for name, pattern in NETWORK_API_PATTERNS:
        if name == "module import" and "type=\"module\"" not in html and "type='module'" not in html:
            continue
        matches = pattern.findall(js_text)
        if matches:
            network_apis.append(name)
    report.check(
        not network_apis,
        "no network capable JavaScript API in app code",
        summarize(network_apis),
    )

    remote_navigation = []
    for match in re.finditer(r"location\s*\.\s*(?:href\s*=\s*|assign\s*\(\s*|replace\s*\(\s*)(['\"])(.*?)\1", js_text):
        value = match.group(2)
        if value.startswith("#") or value.startswith("?"):
            continue
        category = classify_reference(value)
        if category is not None or value.lower().startswith("http"):
            remote_navigation.append(value[:140])
    report.check(
        not remote_navigation,
        "no literal non-hash location navigation target",
        summarize(remote_navigation),
    )

    window_open_calls = re.findall(r"window\s*\.\s*open\s*\(\s*(['\"])(.*?)\1", js_text)
    if window_open_calls:
        external_opens = [value for _quote, value in window_open_calls if classify_reference(value) is not None]
        report.check(
            not external_opens,
            "no window.open with a literal remote target",
            summarize(external_opens),
        )
    else:
        report.check(True, "no window.open with a literal remote target")

    report.check(
        "serviceWorker" not in js_text,
        "no service worker registration code",
    )

    form_actions = []
    base_elements = []
    meta_refresh = []
    for entry in tags:
        if entry["tag"] == "form":
            action = entry["attrs"].get("action")
            if action is not None and str(action).strip() not in ("", "#"):
                form_actions.append(f"line {entry['line']}: {action}")
        if entry["tag"] == "base":
            base_elements.append(f"line {entry['line']}: href={entry['attrs'].get('href')}")
        if entry["tag"] == "meta":
            if str(entry["attrs"].get("http-equiv", "")).strip().lower() == "refresh":
                meta_refresh.append(f"line {entry['line']}")
    report.check(not form_actions, "no form action target", summarize(form_actions))
    report.check(not base_elements, "no base element (file:// path safety)", summarize(base_elements))
    report.check(not meta_refresh, "no meta refresh navigation", summarize(meta_refresh))

    password_fields = []
    for entry in tags:
        if entry["tag"] != "input":
            continue
        if str(entry["attrs"].get("type", "")).strip().lower() == "password":
            password_fields.append(f"line {entry['line']}: name={entry['attrs'].get('name')}")
    report.check(not password_fields, "no password input field", summarize(password_fields))

    card_fields = []
    for entry in tags:
        if entry["tag"] not in ("input", "textarea", "select", "form"):
            continue
        haystack = " ".join(
            str(entry["attrs"].get(name, ""))
            for name in ("name", "id", "autocomplete", "placeholder", "aria-label")
        )
        if CARD_FIELD_RE.search(haystack):
            card_fields.append(f"line {entry['line']}: {entry['tag']} {haystack[:120]}")
    report.check(not card_fields, "no card, CVV, or bank field", summarize(card_fields))

    sensitive_autocomplete = []
    for entry in tags:
        if entry["tag"] not in ("input", "form", "select", "textarea"):
            continue
        autocomplete = str(entry["attrs"].get("autocomplete", "")).strip().lower()
        if autocomplete in SENSITIVE_AUTOCOMPLETE:
            sensitive_autocomplete.append(f"line {entry['line']}: {autocomplete}")
    report.check(
        not sensitive_autocomplete,
        "no sensitive autocomplete token",
        summarize(sensitive_autocomplete),
    )

    embedded_tokens = []
    for name, pattern in TOKEN_PATTERNS:
        if pattern.search(html):
            embedded_tokens.append(name)
    report.check(not embedded_tokens, "no embedded credential or token pattern", summarize(embedded_tokens))

    sensitive_persistence = []
    benign_persistence = []
    persistence_patterns = (
        ("localStorage.setItem", re.compile(r"localStorage\s*\.\s*setItem\s*\(\s*(['\"])(.*?)\1\s*,\s*(['\"])(.*?)\3", re.DOTALL)),
        ("sessionStorage.setItem", re.compile(r"sessionStorage\s*\.\s*setItem\s*\(\s*(['\"])(.*?)\1\s*,\s*(['\"])(.*?)\3", re.DOTALL)),
    )
    for label, pattern in persistence_patterns:
        for match in pattern.finditer(js_text):
            key, value = match.group(2), match.group(4)
            entry = f"{label}({key[:60]})"
            if SENSITIVE_KEY_RE.search(key) or SENSITIVE_KEY_RE.search(value):
                sensitive_persistence.append(entry)
            else:
                benign_persistence.append(entry)
    if re.search(r"document\s*\.\s*cookie\s*=", js_text):
        sensitive_persistence.append("document.cookie assignment")
    if re.search(r"\bindexedDB\s*\.\s*open\s*\(", js_text):
        sensitive_persistence.append("indexedDB.open")
    if re.search(r"\bcaches\s*\.\s*open\s*\(", js_text):
        sensitive_persistence.append("caches.open")
    if re.search(r"window\s*\.\s*name\s*=", js_text):
        sensitive_persistence.append("window.name assignment")
    report.check(
        not sensitive_persistence,
        "no sensitive persistence call site in app code",
        summarize(sensitive_persistence),
    )
    if benign_persistence:
        report.warn(
            "non-sensitive persistence call site present",
            summarize(benign_persistence),
        )

    inline_remote_styles = re.findall(r"@font-face[^}]*?src\s*:[^;]*?url\(\s*['\"]?(https?:|//)", js_text, re.IGNORECASE)
    report.check(not inline_remote_styles, "no remote font face declared in script strings")

    report.note(
        "static surface scanned",
        f"tags={len(tags)} scripts={len(scripts)} styles={len(styles)} bytes={len(html)}",
    )


class CDPSession:
    """Minimal DevTools Protocol client over a raw WebSocket connection."""

    def __init__(self, host, port, ws_path, timeout=20.0):
        self.host = host
        self.port = port
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(0.25)
        self._buffer = b""
        self._fragment = b""
        self._next_id = 0
        self.responses = {}
        self.events = []
        self.closed = False
        self._handshake(ws_path)

    def _handshake(self, ws_path):
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {ws_path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(request.encode("ascii"))
        deadline = time.time() + 15.0
        header = b""
        while b"\r\n\r\n" not in header:
            if time.time() > deadline:
                raise AuditError("WebSocket handshake timed out")
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                raise AuditError("WebSocket handshake connection closed")
            header += chunk
        header, remainder = header.split(b"\r\n\r\n", 1)
        self._buffer = remainder
        if b" 101 " not in header.split(b"\r\n")[0] + b" ":
            raise AuditError(f"WebSocket handshake rejected: {header[:160]!r}")

    def _send_frame(self, opcode, payload):
        mask = os.urandom(4)
        length = len(payload)
        if length < 126:
            frame_header = struct.pack("!BB", 0x80 | opcode, 0x80 | length)
        elif length <= 0xFFFF:
            frame_header = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, length)
        else:
            frame_header = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, length)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(frame_header + mask + masked)

    def send(self, method, params=None):
        self._next_id += 1
        message_id = self._next_id
        body = {"id": message_id, "method": method, "params": params or {}}
        self._send_frame(0x1, json.dumps(body).encode("utf-8"))
        return message_id

    def _fill_buffer(self, count, deadline):
        """Ensure the buffer holds at least count bytes without consuming any."""
        while len(self._buffer) < count:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError("websocket read deadline reached")
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError as error:
                raise AuditError(f"websocket read failed: {error}") from error
            if not chunk:
                raise AuditError("DevTools websocket closed unexpectedly")
            self._buffer += chunk

    def _read_frame(self, deadline):
        """Parse one complete frame atomically so timeouts never desync the stream."""
        self._fill_buffer(2, deadline)
        buffer = self._buffer
        first, second = buffer[0], buffer[1]
        final = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        offset = 2
        if length == 126:
            self._fill_buffer(offset + 2, deadline)
            buffer = self._buffer
            length = struct.unpack("!H", buffer[offset:offset + 2])[0]
            offset += 2
        elif length == 127:
            self._fill_buffer(offset + 8, deadline)
            buffer = self._buffer
            length = struct.unpack("!Q", buffer[offset:offset + 8])[0]
            offset += 8
        mask = b""
        if masked:
            self._fill_buffer(offset + 4, deadline)
            buffer = self._buffer
            mask = buffer[offset:offset + 4]
            offset += 4
        self._fill_buffer(offset + length, deadline)
        buffer = self._buffer
        payload = buffer[offset:offset + length]
        self._buffer = buffer[offset + length:]
        if masked and payload:
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        return final, opcode, payload

    def pump(self, deadline):
        final, opcode, payload = self._read_frame(deadline)
        if opcode == 0x9:
            self._send_frame(0xA, payload)
            return
        if opcode == 0x8:
            self.closed = True
            raise AuditError("DevTools websocket closed by peer")
        if opcode in (0x0, 0x1, 0x2):
            if opcode in (0x1, 0x2):
                self._fragment = payload
            else:
                self._fragment += payload
            if not final:
                return
            raw = self._fragment
            self._fragment = b""
            try:
                message = json.loads(raw.decode("utf-8", "replace"))
            except json.JSONDecodeError:
                return
            if "id" in message:
                self.responses[message["id"]] = message
            elif "method" in message:
                self.events.append((message["method"], message.get("params", {})))

    def wait_response(self, message_id, timeout=20.0):
        deadline = time.time() + timeout
        while message_id not in self.responses:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError(f"no CDP response for id {message_id}")
            try:
                self.pump(time.time() + min(remaining, 1.0))
            except TimeoutError:
                continue
        return self.responses[message_id]

    def call(self, method, params=None, timeout=20.0):
        return self.wait_response(self.send(method, params), timeout=timeout)

    def drain(self, seconds):
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                self.pump(deadline)
            except TimeoutError:
                break

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def find_chrome():
    candidates = [
        os.environ.get("CHROME_BIN"),
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "chrome",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    for path in (
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/opt/google/chrome/chrome",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if os.path.exists(path):
            return path
    return None


def wait_for_debugger(port, process, timeout=20.0):
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        if process.poll() is not None:
            raise AuditError(f"headless Chrome exited early with code {process.returncode}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1.0) as response:
                targets = json.loads(response.read().decode("utf-8"))
            pages = [target for target in targets if target.get("type") == "page" and target.get("webSocketDebuggerUrl")]
            if pages:
                return urlsplit(pages[0]["webSocketDebuggerUrl"]).path
        except Exception as error:  # noqa: BLE001 - discovery retries on any transport error
            last_error = str(error)
        time.sleep(0.15)
    raise AuditError(f"DevTools endpoint did not become ready: {last_error}")


def evaluate(session, expression, await_promise=False, timeout=25.0):
    response = session.call(
        "Runtime.evaluate",
        {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": await_promise,
            "userGesture": True,
        },
        timeout=timeout,
    )
    result = response.get("result", {})
    if "exceptionDetails" in result:
        details = result["exceptionDetails"]
        description = details.get("exception", {}).get("description") or details.get("text", "unknown exception")
        raise AuditError(f"page evaluation raised: {str(description)[:240]}")
    return result.get("result", {}).get("value")


def wait_for_ready(session, timeout=25.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            state = evaluate(session, "document.readyState", timeout=5.0)
            if state == "complete":
                return
        except AuditError:
            pass
        time.sleep(0.15)
    raise AuditError("document never reached readyState complete")


def is_allowed_runtime_url(url):
    if not url:
        return True
    lowered = str(url).strip().lower()
    if lowered.startswith(("data:", "blob:", "about:")):
        return True
    if lowered.startswith("file:"):
        return True
    if is_namespace_reference(lowered):
        return True
    scheme = urlsplit(lowered).scheme
    return scheme in RUNTIME_ALLOWED_SCHEMES


def history_url_is_hash_only(url):
    if url is None:
        return True
    value = str(url).strip()
    if value == "":
        return True
    return value.startswith("#")


def navigation_url_is_hash_only(url):
    if url is None:
        return True
    value = str(url).strip()
    if value == "" or value.startswith("#") or value.startswith("?"):
        return True
    return False


def runtime_network_evidence(session):
    requests = []
    websockets = []
    for method, params in session.events:
        if method == "Network.requestWillBeSent":
            request = params.get("request", {})
            requests.append({
                "url": request.get("url", ""),
                "type": params.get("type", ""),
            })
        elif method == "Network.webSocketCreated":
            websockets.append(params.get("url", ""))
    return requests, websockets


def collect_probe_sensitive(probe):
    sensitive = []
    benign = []

    for entry in probe.get("storage", []) or []:
        label = f"{entry.get('area')}:{entry.get('key')} ({entry.get('valueLength')} chars)"
        (sensitive if entry.get("sensitive") else benign).append(label)
    for entry in probe.get("cookie", []) or []:
        label = f"cookie:{entry.get('name')} ({entry.get('valueLength')} chars)"
        (sensitive if entry.get("sensitive") else benign).append(label)
    return sensitive, benign


def collect_state_sensitive(snapshot):
    sensitive = []
    benign = []

    for area_name in ("local", "session"):
        area = snapshot.get(area_name) or {}
        entries = area.get("entries") if isinstance(area, dict) else None
        if not isinstance(entries, list):
            continue
        for entry in entries:
            label = f"{area_name}:{entry.get('key')} ({entry.get('valueLength')} chars)"
            (sensitive if entry.get("sensitive") else benign).append(label)

    cookies = snapshot.get("cookies") or {}
    if isinstance(cookies, dict) and isinstance(cookies.get("names"), list):
        for cookie in cookies["names"]:
            label = f"cookie:{cookie.get('name')}"
            (sensitive if cookie.get("sensitive") else benign).append(label)
    return sensitive, benign


def assert_probe_clean(probe, report):
    if not isinstance(probe, dict):
        report.check(False, "runtime API probe captured", "probe object missing from page")
        return

    network_calls = probe.get("network", []) or []
    report.check(
        not network_calls,
        "no fetch, XHR, WebSocket, EventSource, or sendBeacon invocation at runtime",
        summarize([f"{entry.get('api')}:{entry.get('scheme')}://{entry.get('host')}" for entry in network_calls]),
    )

    window_opens = probe.get("windowOpen", []) or []
    report.check(
        not window_opens,
        "no window.open invocation at runtime",
        summarize([str(entry.get("url"))[:120] for entry in window_opens]),
    )

    navigation_calls = probe.get("navigation", []) or []
    disallowed_navigation = [
        f"{entry.get('api')}:{str(entry.get('url'))[:120]}"
        for entry in navigation_calls
        if not navigation_url_is_hash_only(entry.get("url"))
    ]
    report.check(
        not disallowed_navigation,
        "no non-hash location navigation at runtime",
        summarize(disallowed_navigation),
    )

    for bucket, label in (
        ("serviceWorker", "no service worker registration at runtime"),
        ("indexedDB", "no IndexedDB open at runtime"),
        ("cache", "no Cache API open at runtime"),
    ):
        entries = probe.get(bucket, []) or []
        report.check(
            not entries,
            label,
            summarize([str(entry) for entry in entries]),
        )

    history_records = probe.get("history", []) or []
    non_hash_history = [
        f"{entry.get('api')}:{str(entry.get('url'))[:120]}"
        for entry in history_records
        if not history_url_is_hash_only(entry.get("url"))
    ]
    report.check(
        not non_hash_history,
        "every history entry uses a hash-only URL (file:// safety)",
        summarize(non_hash_history),
    )

    sensitive, benign = collect_probe_sensitive(probe)
    report.check(
        not sensitive,
        "no sensitive value written through app storage or cookie APIs",
        summarize(sensitive),
    )
    if benign:
        report.warn("non-sensitive storage or cookie write observed", summarize(benign))


def assert_persisted_state_clean(snapshot, report):
    sensitive, benign = collect_state_sensitive(snapshot)
    report.check(
        not sensitive,
        "no sensitive persisted localStorage, sessionStorage, or cookie value after interactions",
        summarize(sensitive),
    )
    if benign:
        report.warn("non-sensitive persisted value present", summarize(benign))

    databases = snapshot.get("databases")
    if isinstance(databases, dict) and databases.get("error"):
        report.warn("IndexedDB enumeration unavailable", str(databases.get("error")))
    else:
        report.check(
            not databases,
            "no IndexedDB database created",
            summarize(databases),
        )

    cache_keys = snapshot.get("cacheKeys")
    if isinstance(cache_keys, dict) and cache_keys.get("error"):
        report.warn("Cache API enumeration unavailable", str(cache_keys.get("error")))
    else:
        report.check(
            not cache_keys,
            "no Cache API storage created",
            summarize(cache_keys),
        )

    window_name = snapshot.get("windowName") or {}
    report.check(
        not window_name.get("sensitive"),
        "window.name holds no sensitive value",
        f"length={window_name.get('length')}",
    )
    if window_name.get("length") and not window_name.get("sensitive"):
        report.warn("window.name is non-empty", f"length={window_name.get('length')}")


def assert_dom_clean(snapshot, report):
    sensitive_inputs = []
    for field in snapshot.get("inputs", []) or []:
        if field.get("type") == "password":
            sensitive_inputs.append(f"password:{field.get('name') or field.get('id')}")
        haystack = f"{field.get('name')} {field.get('id')}"
        if CARD_FIELD_RE.search(haystack):
            sensitive_inputs.append(f"card:{field.get('name') or field.get('id')}")
        if field.get("autocomplete") in SENSITIVE_AUTOCOMPLETE:
            sensitive_inputs.append(f"autocomplete:{field.get('autocomplete')}")
    report.check(
        not sensitive_inputs,
        "no password, card, or sensitive autocomplete field in rendered DOM",
        summarize(sensitive_inputs),
    )

    form_actions = [
        f"{form.get('id')}:{form.get('action')}"
        for form in snapshot.get("forms", []) or []
        if form.get("action") is not None and str(form.get("action")).strip() not in ("", "#")
    ]
    report.check(not form_actions, "no rendered form action target", summarize(form_actions))

    report.check(
        snapshot.get("baseElement") is None,
        "no rendered base element",
        str(snapshot.get("baseElement")),
    )

    report.check(
        not snapshot.get("remoteAttributes"),
        "no remote resource attribute in rendered DOM",
        summarize([
            f"{entry.get('tag')}[{entry.get('attribute')}]={entry.get('value')}"
            for entry in snapshot.get("remoteAttributes", []) or []
        ]),
    )

    report.check(
        not snapshot.get("tokens"),
        "no credential token pattern in rendered DOM",
        summarize(snapshot.get("tokens", [])),
    )

    report.check(
        snapshot.get("scriptSrcCount", 0) == 0,
        "rendered document loads zero external scripts",
        f"script[src]={snapshot.get('scriptSrcCount')}",
    )


def assert_runtime_network(session, report):
    requests, websockets = runtime_network_evidence(session)
    forbidden = [
        f"{entry.get('type')}:{entry.get('url')[:160]}"
        for entry in requests
        if not is_allowed_runtime_url(entry.get("url"))
    ]
    report.check(
        not forbidden,
        "zero external HTTP, HTTPS, or WebSocket request at runtime",
        summarize(forbidden),
    )
    report.check(
        not websockets,
        "zero WebSocket channel created at runtime",
        summarize(websockets),
    )
    file_documents = [entry for entry in requests if str(entry.get("url", "")).lower().startswith("file:")]
    report.check(
        bool(file_documents),
        "main document served from file://",
        f"file requests={len(file_documents)} total requests={len(requests)}",
    )
    report.note(
        "runtime request inventory",
        f"total={len(requests)} allowed schemes={sorted({urlsplit(entry.get('url', '')).scheme or 'none' for entry in requests})}",
    )


def runtime_audit(html_path, report):
    chrome = find_chrome()
    if chrome is None:
        report.check(
            False,
            "headless Chrome available for runtime monitoring",
            "no Chrome binary found; runtime monitoring is mandatory, not optional",
        )
        return
    report.check(True, "headless Chrome available", chrome)

    file_url = "file://" + urllib.request.pathname2url(os.path.abspath(html_path))
    port = free_port()
    profile_dir = tempfile.mkdtemp(prefix="offline_audit_profile_")
    log_path = os.path.join(profile_dir, "chrome.log")
    process = None
    session = None

    try:
        command = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-extensions",
            "--disable-default-apps",
            "--disable-client-side-phishing-detection",
            "--disable-domain-reliability",
            "--disable-features=Translate,OptimizationHints,MediaRouter",
            "--metrics-recording-only",
            "--mute-audio",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={port}",
            "about:blank",
        ]
        with open(log_path, "wb") as log_handle:
            process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=log_handle)

        ws_path = wait_for_debugger(port, process)
        report.check(True, "DevTools endpoint reachable", f"127.0.0.1:{port}")

        session = CDPSession("127.0.0.1", port, ws_path)
        session.call("Page.enable", timeout=15)
        session.call("Runtime.enable", timeout=15)
        session.call(
            "Network.enable",
            {"maxTotalBufferSize": 20_000_000, "maxResourceBufferSize": 10_000_000},
            timeout=15,
        )
        session.call(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": PROBE_JS.replace("__AUDIT_MARKERS__", json.dumps(list(MARKERS)))},
            timeout=15,
        )
        report.check(True, "API probe installed before application scripts")

        session.call("Page.navigate", {"url": file_url}, timeout=20)
        nav_started = time.time()
        wait_for_ready(session, timeout=25)
        session.drain(0.6)

        initial = evaluate(session, INITIAL_STATE_JS) or {}
        report.check(
            initial.get("protocol") == "file:",
            "page executes from file://",
            str(initial.get("protocol")),
        )
        report.check(
            initial.get("scriptSrcCount", 1) == 0,
            "initial document loads zero external scripts",
            f"script[src]={initial.get('scriptSrcCount')}",
        )
        report.check(
            initial.get("linkHrefCount", 0) == 0,
            "initial document loads zero link targets",
            f"link[href]={initial.get('linkHrefCount')}",
        )
        report.check(
            initial.get("iframeSrcCount", 0) == 0,
            "initial document loads zero iframe src targets",
            f"iframe[src]={initial.get('iframeSrcCount')}",
        )
        report.note(
            "initial QA state",
            f"qaOverlay={initial.get('qaOverlay')} chaosType={initial.get('chaosType')} chaosEnabled={initial.get('chaosEnabled')}",
        )

        steps = evaluate(session, INTERACTION_JS, await_promise=True, timeout=30) or []
        report.note("interaction harness steps", f"{len(steps)} steps executed")

        remaining = 3.4 - (time.time() - nav_started)
        if remaining > 0:
            session.drain(remaining)
        else:
            session.drain(0.3)

        snapshot = evaluate(session, SNAPSHOT_JS, await_promise=True, timeout=30)
        if not isinstance(snapshot, dict):
            raise AuditError("runtime snapshot evaluation returned no object")

        second_url = file_url + "?qa=1"
        session.call("Page.navigate", {"url": second_url}, timeout=20)
        wait_for_ready(session, timeout=25)
        session.drain(0.8)
        final_state = evaluate(session, FINAL_STATE_JS) or {}

        report.check(
            final_state.get("protocol") == "file:",
            "QA reveal load still executes from file://",
            str(final_state.get("protocol")),
        )
        report.note(
            "QA reveal state",
            f"qaOverlay={final_state.get('qaOverlay')} chaosEnabled={final_state.get('chaosEnabled')} route={(final_state.get('routeState') or {}).get('route')}",
        )

        expected_path = unquote(urlsplit(file_url).path)
        final_path = unquote(urlsplit(str(final_state.get("href", ""))).path)
        report.check(
            os.path.abspath(final_path) == os.path.abspath(expected_path),
            "runtime never navigated away from the audited document",
            f"final={final_state.get('href')}",
        )

        assert_runtime_network(session, report)
        assert_probe_clean(snapshot.get("probe"), report)
        assert_persisted_state_clean(snapshot, report)
        assert_dom_clean(snapshot, report)

        report.check(True, "headless Chrome runtime audit completed")
    except (AuditError, TimeoutError, OSError, subprocess.SubprocessError) as error:
        log_tail = ""
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                log_tail = "".join(handle.readlines()[-12:]).strip()
        except OSError:
            log_tail = ""
        report.check(
            False,
            "headless Chrome runtime audit completed",
            f"{error}{(' | chrome log: ' + log_tail[:600]) if log_tail else ''}",
        )
    finally:
        if session is not None:
            session.close()
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        shutil.rmtree(profile_dir, ignore_errors=True)


def main(argv):
    print("=" * 57)
    print("  OFFLINE AND NO-NETWORK SECURITY AUDIT")
    print("=" * 57)
    print(f"Project root: {PROJECT_ROOT}")
    print(f"Target file : {INDEX_PATH}")

    report = Report()
    if not os.path.exists(INDEX_PATH):
        print("")
        print(f"FAIL: target index.html not found at {INDEX_PATH}")
        return 1

    report.section("Static inspection")
    static_audit(INDEX_PATH, report)

    if "--static-only" in argv:
        report.section("Runtime monitoring")
        report.check(
            False,
            "runtime monitoring executed",
            "--static-only skips the required headless Chrome runtime audit",
        )
        return report.finish()

    report.section("Runtime monitoring")
    runtime_audit(INDEX_PATH, report)
    return report.finish()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

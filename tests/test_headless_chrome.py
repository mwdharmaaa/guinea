#!/usr/bin/env python3
"""
Runtime contract suite for the product shell, driven by headless Chrome over the
DevTools Protocol (no third-party driver, no mocks). It proves the frozen
automation contract still behaves identically after the reskin: secret button
timing, shadow event, iframe telemetry, route transitions, combobox keyboard
path, trust-input defenses, profile form states, chaos actions and the event log
ring buffer with redaction.

ChromeSession is also imported by the visual authenticity and hook preservation
suites in this directory.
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

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import test_sandbox as contract  # noqa: E402  (path bootstrap above)

require = contract.require
FROZEN = contract.FROZEN


class ChromeUnavailable(RuntimeError):
    pass


CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")

PRELOAD_JS = r"""
(() => {
  window.__CLS = { value: 0, entries: [] };
  try {
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (entry.hadRecentInput) continue;
        window.__CLS.value += entry.value;
        window.__CLS.entries.push({
          value: entry.value,
          startTime: entry.startTime,
          sources: (entry.sources || []).map((source) => {
            const node = source.node;
            if (!node || !node.getAttribute) return 'detached';
            return node.getAttribute('data-qa') || node.id || node.nodeName;
          }),
        });
      }
    }).observe({ type: 'layout-shift', buffered: true });
  } catch (error) { window.__CLS.error = String(error); }
  window.__TEST = { errors: [], messages: [], composed: [], clipboard: null };
  window.addEventListener('error', (event) => window.__TEST.errors.push(String(event.message)));
  window.addEventListener('unhandledrejection', (event) => window.__TEST.errors.push('rejection:' + String(event.reason)));
  window.addEventListener('message', (event) => {
    const frame = document.getElementById('sandbox-iframe');
    try {
      window.__TEST.messages.push({
        data: event.data,
        sameSource: !!(frame && event.source === frame.contentWindow),
        origin: event.origin,
      });
    } catch (error) { window.__TEST.errors.push('message-listener:' + String(error)); }
  });
})();
"""


def chrome_binary():
    override = os.environ.get("CHROME_BIN")
    if override:
        require(os.path.exists(override), "CHROME_BIN does not exist: %s" % override)
        return override
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    raise ChromeUnavailable(
        "headless Chrome is required (google-chrome, chromium or CHROME_BIN). "
        "Missing browser capability is a contract failure, not a skip."
    )


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class _WebSocket:
    """Minimal RFC 6455 client, just enough for the CDP control channel."""

    def __init__(self, host, port, path, timeout=30.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            "GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key)
        )
        self.sock.sendall(handshake.encode())
        self.buffer = b""
        while b"\r\n\r\n" not in self.buffer:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP handshake connection closed")
            self.buffer += chunk
        head, _, rest = self.buffer.partition(b"\r\n\r\n")
        if b" 101 " not in head:
            raise RuntimeError("CDP handshake rejected: %r" % head[:160])
        self.buffer = rest
        self.fragments = b""

    def _read(self, count):
        while len(self.buffer) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("CDP socket closed")
            self.buffer += chunk
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        return data

    def _frame(self):
        lead, second = self._read(2)
        opcode = lead & 0x0F
        fin = bool(lead & 0x80)
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read(8))[0]
        mask = self._read(4) if masked else b""
        payload = self._read(length)
        if mask:
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        return opcode, fin, payload

    def read_text(self):
        while True:
            opcode, fin, payload = self._frame()
            if opcode == 0x8:
                raise RuntimeError("CDP socket closed by browser")
            if opcode == 0x9:
                self.send(payload, opcode=0xA)
                continue
            if opcode in (0x1, 0x2):
                self.fragments = payload
                if fin:
                    return self.fragments
                continue
            if opcode == 0x0:
                self.fragments += payload
                if fin:
                    return self.fragments

    def send(self, payload, opcode=0x1):
        header = bytes([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header += bytes([0x80 | length])
        elif length <= 0xFFFF:
            header += bytes([0x80 | 126]) + struct.pack("!H", length)
        else:
            header += bytes([0x80 | 127]) + struct.pack("!Q", length)
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def close(self):
        try:
            self.send(b"", opcode=0x8)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


KEY_CODES = {
    "ArrowDown": (40, "ArrowDown"),
    "ArrowUp": (38, "ArrowUp"),
    "Enter": (13, "Enter"),
    "Escape": (27, "Escape"),
    "Tab": (9, "Tab"),
    "Backspace": (8, "Backspace"),
    "Delete": (46, "Delete"),
}


class ChromeSession:
    def __init__(self, url, preload_js=PRELOAD_JS, width=1440, height=900,
                 ready_expr=None, capture_network=False):
        self.binary = chrome_binary()
        self.profile = tempfile.mkdtemp(prefix="qa-shell-chrome-")
        self.port = free_port()
        self._id = 0
        self.console_errors = []
        self.exceptions = []
        self.requests = []
        self._stderr = open(os.path.join(self.profile, "chrome-stderr.log"), "wb")
        args = [
            self.binary,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--hide-scrollbars",
            "--mute-audio",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-features=Translate,MediaRouter,OptimizationHints",
            "--window-size=%d,%d" % (width, height),
            "--user-data-dir=" + self.profile,
            "--remote-debugging-port=%d" % self.port,
            "about:blank",
        ]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=self._stderr)
        try:
            target = self._await_target()
            self.ws = _WebSocket("127.0.0.1", self.port, target, timeout=30.0)
            self.call("Page.enable")
            self.call("Runtime.enable")
            self.call("Log.enable")
            self.call("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height, "deviceScaleFactor": 1, "mobile": False,
            })
            if capture_network:
                self.call("Network.enable")
            if preload_js:
                self.call("Page.addScriptToEvaluateOnNewDocument", {"source": preload_js})
            self.navigate(url, ready_expr)
        except Exception:
            self.close()
            raise

    # -- lifecycle ---------------------------------------------------------
    def _await_target(self):
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise ChromeUnavailable("headless Chrome exited during startup: %s" % self._stderr_tail())
            try:
                with urllib.request.urlopen(
                    "http://127.0.0.1:%d/json/list" % self.port, timeout=1
                ) as response:
                    targets = json.loads(response.read().decode("utf-8"))
                pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                if pages:
                    return pages[0]["webSocketDebuggerUrl"].split(str(self.port), 1)[1]
            except (OSError, ValueError):
                pass
            time.sleep(0.15)
        raise ChromeUnavailable("timed out connecting to the DevTools endpoint: %s" % self._stderr_tail())

    def _stderr_tail(self):
        try:
            self._stderr.flush()
            with open(self._stderr.name, "r", encoding="utf-8", errors="replace") as handle:
                return handle.read()[-800:]
        except OSError:
            return "<stderr unavailable>"

    def close(self):
        try:
            self.call("Browser.close", timeout=3)
        except Exception:  # noqa: BLE001 - best effort teardown
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._stderr.close()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    # -- protocol ----------------------------------------------------------
    def _on_event(self, method, params):
        if method == "Runtime.consoleAPICalled":
            if params.get("type") in ("error", "assert"):
                parts = [str(arg.get("value", arg.get("description", ""))) for arg in params.get("args", [])]
                self.console_errors.append("console.%s: %s" % (params.get("type"), " ".join(parts)[:400]))
        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails", {})
            description = (details.get("exception") or {}).get("description") or details.get("text") or "exception"
            self.exceptions.append(str(description).splitlines()[0][:400])
        elif method == "Log.entryAdded":
            entry = params.get("entry", {})
            if entry.get("level") == "error" and entry.get("source") == "javascript":
                self.console_errors.append(str(entry.get("text", ""))[:400])
        elif method == "Network.requestWillBeSent":
            self.requests.append(params.get("request", {}).get("url", ""))

    def _next_message(self, deadline):
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError("CDP response timed out")
            try:
                self.ws.sock.settimeout(remaining)
                payload = self.ws.read_text()
            except socket.timeout as exc:
                raise TimeoutError("CDP response timed out") from exc
            message = json.loads(payload.decode("utf-8"))
            if "id" not in message and "method" in message:
                self._on_event(message["method"], message.get("params", {}))
                continue
            return message

    def call(self, method, params=None, timeout=30.0):
        self._id += 1
        message_id = self._id
        frame = json.dumps({"id": message_id, "method": method, "params": params or {}})
        self.ws.send(frame.encode("utf-8"))
        deadline = time.time() + timeout
        while True:
            message = self._next_message(deadline)
            if message.get("id") != message_id:
                continue
            if "error" in message:
                raise RuntimeError("CDP %s failed: %s" % (method, message["error"]))
            return message.get("result", {})

    def call_batch(self, calls, timeout=30.0):
        pending = []
        for method, params in calls:
            self._id += 1
            pending.append(self._id)
            frame = json.dumps({"id": self._id, "method": method, "params": params or {}})
            self.ws.send(frame.encode("utf-8"))
        results = {}
        deadline = time.time() + timeout
        while len(results) < len(pending):
            message = self._next_message(deadline)
            if message.get("id") in pending:
                if "error" in message:
                    raise RuntimeError("CDP batch call failed: %s" % message["error"])
                results[message["id"]] = message.get("result", {})
        return [results[message_id] for message_id in pending]

    # -- evaluation --------------------------------------------------------
    def js(self, expression, await_promise=False, timeout=30.0):
        result = self.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": await_promise,
            "userGesture": True,
        }, timeout=timeout)
        if result.get("exceptionDetails"):
            details = result["exceptionDetails"]
            description = (details.get("exception") or {}).get("description") or details.get("text") or "error"
            raise AssertionError("in-page evaluation failed: %s" % str(description).splitlines()[0])
        remote = result.get("result", {})
        if "value" in remote:
            return remote["value"]
        if remote.get("type") == "undefined":
            return None
        return remote.get("unserializableValue")

    def json_eval(self, expression):
        raw = self.js("JSON.stringify(%s)" % expression)
        return json.loads(raw) if raw else None

    def wait_for(self, expression, timeout=10.0, interval=0.08, description=None):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = self.js(expression)
            if last:
                return last
            time.sleep(interval)
        raise AssertionError("timed out after %.1fs waiting for %s (last=%r)"
                             % (timeout, description or expression, last))

    def navigate(self, url, ready_expr=None):
        self.call("Page.navigate", {"url": url})
        self.wait_for('document.readyState === "complete"', timeout=25, description="document ready")
        if ready_expr:
            self.wait_for(ready_expr, timeout=20, description="app boot")

    def reload(self, ready_expr=None):
        self.call("Page.reload", {"ignoreCache": False})
        time.sleep(0.15)
        self.wait_for('document.readyState === "complete"', timeout=25, description="document ready")
        if ready_expr:
            self.wait_for(ready_expr, timeout=20, description="app boot")

    # -- input -------------------------------------------------------------
    def focus(self, selector):
        require(self.js(
            "(() => { const el = document.querySelector(%s); if (!el) return false;"
            " el.focus(); return document.activeElement === el; })()" % json.dumps(selector)
        ), "could not focus %s" % selector)

    def insert_text(self, text):
        self.call("Input.insertText", {"text": text})

    def press(self, char, delay=0.0):
        upper = char.upper()
        code = "Key" + upper if upper.isalpha() else ("Digit" + char if char.isdigit() else "")
        virtual = ord(upper) if upper.isalpha() or char.isdigit() else 0
        base = {"key": char, "code": code, "windowsVirtualKeyCode": virtual,
                "nativeVirtualKeyCode": virtual}
        self.call("Input.dispatchKeyEvent", dict(base, type="keyDown", text=char, unmodifiedText=char))
        self.call("Input.dispatchKeyEvent", dict(base, type="keyUp"))
        if delay:
            time.sleep(delay)

    def type_text(self, text, delay=0.09):
        for char in text:
            self.press(char, delay=delay)

    def press_key(self, name, modifiers=0):
        virtual, code = KEY_CODES[name]
        base = {"key": name if name != "Escape" else "Escape", "code": code,
                "windowsVirtualKeyCode": virtual, "nativeVirtualKeyCode": virtual,
                "modifiers": modifiers}
        self.call("Input.dispatchKeyEvent", dict(base, type="rawKeyDown"))
        self.call("Input.dispatchKeyEvent", dict(base, type="keyUp"))

    def press_shortcut(self, char, modifiers):
        upper = char.upper()
        base = {"key": upper, "code": "Key" + upper, "windowsVirtualKeyCode": ord(upper),
                "nativeVirtualKeyCode": ord(upper), "modifiers": modifiers}
        self.call("Input.dispatchKeyEvent", dict(base, type="rawKeyDown"))
        self.call("Input.dispatchKeyEvent", dict(base, type="keyUp"))

    def press_rapid(self, chars):
        calls = []
        for char in chars:
            upper = char.upper()
            base = {"key": char, "code": "Key" + upper, "windowsVirtualKeyCode": ord(upper),
                    "nativeVirtualKeyCode": ord(upper)}
            calls.append(("Input.dispatchKeyEvent", dict(base, type="keyDown", text=char, unmodifiedText=char)))
            calls.append(("Input.dispatchKeyEvent", dict(base, type="keyUp")))
        self.call_batch(calls)

    def click_at(self, x, y):
        self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none"})
        self.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y,
                                              "button": "left", "clickCount": 1})
        self.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y,
                                              "button": "left", "clickCount": 1})

    def box(self, selector, root="document"):
        return self.js(
            "(() => { const el = %s.querySelector(%s); if (!el) return null;"
            " el.scrollIntoView({block: 'center', inline: 'center'});"
            " const rect = el.getBoundingClientRect();"
            " return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2,"
            " w: rect.width, h: rect.height}; })()" % (root, json.dumps(selector))
        )

    def click(self, selector):
        geometry = self.box(selector)
        require(geometry and geometry["w"] > 0 and geometry["h"] > 0,
                "element is not clickable: %s" % selector)
        self.click_at(geometry["x"], geometry["y"])

    def click_in_frame(self, frame_selector, inner_selector):
        geometry = self.js(
            "(() => { const frame = document.querySelector(%s); if (!frame) return null;"
            " frame.scrollIntoView({block: 'center', inline: 'center'});"
            " const doc = frame.contentDocument; if (!doc) return null;"
            " const el = doc.querySelector(%s); if (!el) return null;"
            " el.scrollIntoView({block: 'center'});"
            " const outer = frame.getBoundingClientRect();"
            " const inner = el.getBoundingClientRect();"
            " return {x: outer.left + frame.clientLeft + inner.left + inner.width / 2,"
            " y: outer.top + frame.clientTop + inner.top + inner.height / 2,"
            " w: inner.width, h: inner.height}; })()"
            % (json.dumps(frame_selector), json.dumps(inner_selector)))
        require(geometry and geometry["w"] > 0, "iframe control is not clickable: %s" % inner_selector)
        self.click_at(geometry["x"], geometry["y"])

    def is_visible(self, selector):
        return bool(self.js(
            "(() => { const el = document.querySelector(%s); if (!el) return false;"
            " if (el.hidden) return false;"
            " const style = getComputedStyle(el);"
            " if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;"
            " const rect = el.getBoundingClientRect();"
            " if (rect.width === 0 && rect.height === 0) return false;"
            " return el.checkVisibility ? el.checkVisibility() : true; })()" % json.dumps(selector)
        ))

    def logs(self):
        return self.json_eval("window.__QA_LOG.logs()") or []

    def log_entry(self, channel=None, pattern=None):
        entries = self.logs()
        for entry in entries:
            if channel and entry.get("channel") != channel:
                continue
            if pattern and pattern.lower() not in json.dumps(entry).lower():
                continue
            return entry
        return None

    def external_requests(self):
        return [url for url in self.requests
                if url.split(":", 1)[0] not in ("file", "data", "blob", "about")]

    def page_errors(self):
        errors = list(self.console_errors) + list(self.exceptions)
        errors += self.json_eval("window.__TEST && window.__TEST.errors") or []
        return errors


# ---------------------------------------------------------------------------
# Shared runtime probes
# ---------------------------------------------------------------------------
BOOT_EXPR = "!!(window.__QA_LOG && window.chaos && document.getElementById('event-log'))"
QA_SHORTCUT_MODIFIERS = 1 | 8  # Alt | Shift

MARK_DRAWER_JS = r"""
(() => {
  const log = document.getElementById('event-log');
  if (!log) return null;
  let host = log;
  while (host && host !== document.body && !host.hasAttribute('hidden')) host = host.parentElement;
  if (!host || host === document.body) host = log.closest('aside, [role="region"], [role="dialog"]') || log;
  host.setAttribute('data-qa-probe', 'qa-drawer');
  window.__TEST.drawer = host;
  return {tag: host.tagName, hiddenAttr: host.hasAttribute('hidden'),
          visible: host.getClientRects().length > 0};
})()
"""

FOCUS_IN_DRAWER_JS = "!!(window.__TEST.drawer && window.__TEST.drawer.contains(document.activeElement))"

MODAL_STATE_JS = r"""
(() => {
  const modal = document.getElementById('demo-modal');
  if (!modal) return null;
  const style = getComputedStyle(modal);
  const visible = !modal.hidden && modal.getClientRects().length > 0
    && style.display !== 'none' && style.visibility !== 'hidden';
  const active = document.activeElement;
  const labelledBy = modal.getAttribute('aria-labelledby');
  const label = labelledBy ? document.getElementById(labelledBy) : null;
  return {
    visible: visible,
    inModal: modal.contains(active),
    focusId: (active && (active.id || active.tagName)) || null,
    role: modal.getAttribute('role'),
    ariaModal: modal.getAttribute('aria-modal'),
    labelledBy: labelledBy,
    labelText: label ? label.textContent.trim() : null
  };
})()
"""

FORM_STATE_JS = r"""
(() => {
  const status = document.querySelector('[data-qa="form-status"]');
  const form = document.querySelector('[data-qa="profile-form"]');
  const parts = [];
  for (const node of [status, form]) {
    if (!node) continue;
    if (node.dataset) parts.push(Object.keys(node.dataset).map((k) => k + '=' + node.dataset[k]).join(' '));
    parts.push(node.className || '');
    if (node.getAttribute) parts.push(node.getAttribute('data-state') || node.getAttribute('data-status') || '');
  }
  parts.push(status ? status.textContent : '');
  const haystack = parts.join(' ').toLowerCase().replace(/[\s-]+/g, '_');
  for (const state of ['validation_error', 'loading', 'success', 'idle']) {
    if (haystack.indexOf(state) !== -1 || haystack.indexOf(state.replace('_', '')) !== -1) return state;
  }
  return 'unknown:' + haystack.slice(0, 140);
})()
"""

VERDICT_JS = r"""
window.__TEST.verdict = (code) => {
  try {
    const logs = JSON.stringify((window.__QA_LOG && window.__QA_LOG.logs()) || []);
    if (logs.indexOf(code) !== -1) return 'log';
    const body = document.body.innerText || '';
    if (body.indexOf(code) !== -1) return 'text';
    const nodes = document.querySelectorAll('[data-state],[data-status],[data-code],output,form,section');
    for (const node of nodes) {
      for (const attr of node.attributes) {
        if (String(attr.value).indexOf(code) !== -1) return 'attr:' + attr.name;
      }
      if ((node.textContent || '').indexOf(code) !== -1) return 'text-node';
    }
  } catch (error) { return 'error:' + String(error); }
  return null;
};
true;
"""


def seq_ceiling(entries):
    return max([entry.get("seq") or 0 for entry in entries], default=0)


def new_entries(session, ceiling):
    return [entry for entry in session.logs() if (entry.get("seq") or 0) > ceiling]


def route_snapshot(session):
    return session.json_eval(r"""({
      hash: location.hash,
      state: history.state,
      mirror: window.__QA_ROUTE_STATE,
      title: document.title,
      heading: ((document.getElementById('route-heading') || {}).textContent || '').trim(),
      headingFocused: document.activeElement === document.getElementById('route-heading'),
      announcer: ((document.getElementById('route-announcer') || {}).textContent || '').trim(),
      activeNav: [...document.querySelectorAll('[data-route], nav a, nav button')]
        .filter((el) => /active|current/i.test((el.className || '') + ' ' + [...el.attributes].map((a) => a.name + '=' + a.value).join(' ')))
        .map((el) => el.getAttribute('data-route') || el.getAttribute('href') || (el.textContent || '').trim())
    })""")


def nav_selector(session, route):
    return session.js(
        r"""((route) => {
          const candidates = ['[data-route="' + route + '"]', '[data-qa="spa-nav-' + route + '"]',
            'a[href="#/' + route + '"]', '[href="#/' + route + '"]'];
          for (const selector of candidates) if (document.querySelector(selector)) return selector;
          return null;
        })(%s)""" % json.dumps(route)
    )


def require_route(session, route, titles, message):
    expected = contract.get_key(titles, route)
    snapshot = route_snapshot(session)
    require(snapshot["mirror"] and snapshot["mirror"].get("route") == route,
            "%s: __QA_ROUTE_STATE.route=%r" % (message, (snapshot["mirror"] or {}).get("route")))
    require(snapshot["state"] and snapshot["state"].get("route") == route,
            "%s: history.state.route=%r" % (message, (snapshot["state"] or {}).get("route")))
    require(snapshot["hash"] == "#/" + route, "%s: hash=%r" % (message, snapshot["hash"]))
    require(snapshot["title"] == expected, "%s: title=%r expected %r" % (message, snapshot["title"], expected))
    require(snapshot["heading"], "%s: #route-heading is empty" % message)
    require(snapshot["announcer"], "%s: #route-announcer is empty" % message)
    return snapshot


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
def check_boot(session, timing):
    require(session.js("location.protocol") == "file:", "page must load from file://")
    info = session.json_eval(r"""({
      qaOverlay: document.documentElement.dataset.qaOverlay,
      chaosType: typeof window.chaos,
      chaosEnabled: window.chaos ? window.chaos.enabled : null,
      actions: window.chaos && window.chaos.actions ? Object.keys(window.chaos.actions).sort() : [],
      actionTypes: window.chaos && window.chaos.actions
        ? Object.values(window.chaos.actions).map((fn) => typeof fn) : [],
      logApi: window.__QA_LOG
        ? ['push', 'subscribe', 'flush', 'logs'].filter((k) => typeof window.__QA_LOG[k] === 'function') : [],
      routeState: window.__QA_ROUTE_STATE,
      trustCodes: window.__QA_TRUST_ERROR_CODES,
      trustFrozen: !!(window.__QA_TRUST_ERROR_CODES && Object.isFrozen(window.__QA_TRUST_ERROR_CODES))
    })""")
    require(info["qaOverlay"] == "closed", "dataset.qaOverlay must default to closed, got %r" % info["qaOverlay"])
    require(info["chaosType"] == "object", "window.chaos must be an object")
    require(info["chaosEnabled"] is False, "window.chaos.enabled must default to false")
    require(info["actions"] == ["mutate", "popup", "shield"], "chaos actions drift: %s" % info["actions"])
    require(all(kind == "function" for kind in info["actionTypes"]), "chaos actions must all be callable")
    require(sorted(info["logApi"]) == ["flush", "logs", "push", "subscribe"], "log bus API drift: %s" % info["logApi"])
    require(info["trustFrozen"], "window.__QA_TRUST_ERROR_CODES must be frozen")
    require(info["trustCodes"] == contract.TRUST_CODES, "trust enum drift: %s" % info["trustCodes"])
    state = info["routeState"] or {}
    require(set(state) >= {"route", "params", "enteredAt"}, "__QA_ROUTE_STATE shape drift: %s" % state)
    require(state.get("route") == "dashboard", "default route must be dashboard, got %r" % state.get("route"))
    require(session.js("location.hash") in ("", "#/dashboard"), "default hash must be canonical or empty")
    require(not session.external_requests(), "boot issued external requests: %s" % session.external_requests()[:3])
    errors = session.page_errors()
    require(not errors, "boot raised page errors: %s" % errors[:3])


def check_qa_reveal(session):
    drawer = session.js(MARK_DRAWER_JS)
    require(drawer is not None, "could not locate the QA drawer around #event-log")
    require(drawer["visible"] is False, "QA drawer must be hidden on first paint")
    require(session.is_visible("#event-log") is False, "event log must be hidden on first paint")

    session.focus(FROZEN["dynamic_target_btn"])
    session.press_shortcut("q", QA_SHORTCUT_MODIFIERS)
    session.wait_for("document.documentElement.dataset.qaOverlay === 'open'", timeout=3,
                     description="Alt+Shift+Q opens the QA drawer")
    require(session.js("window.chaos.enabled") is True, "opening QA must set window.chaos.enabled=true")
    require(session.wait_for(FOCUS_IN_DRAWER_JS, timeout=3, interval=0.05,
                             description="focus moves into the QA drawer"), "shortcut must move focus into the drawer")

    session.press_key("Escape")
    session.wait_for("document.documentElement.dataset.qaOverlay === 'closed'", timeout=3,
                     description="Escape closes the QA drawer")
    require(session.js("window.chaos.enabled") is False, "closing QA must set window.chaos.enabled=false")
    restored = session.js(
        "document.activeElement === document.querySelector('[data-qa=\"dynamic-target-btn\"]')")
    require(restored, "Escape must restore focus to the invoking control")

    session.js(r"""(() => {
      const frame = document.getElementById('sandbox-iframe');
      if (frame && frame.contentDocument) frame.contentDocument.body.focus();
      return true;
    })()""")
    session.press_shortcut("q", QA_SHORTCUT_MODIFIERS)
    time.sleep(0.3)
    require(session.js("document.documentElement.dataset.qaOverlay") == "closed",
            "the QA shortcut must not fire from inside the iframe document")


def check_qa_query_param(session):
    require(session.js("document.documentElement.dataset.qaOverlay") == "open",
            "?qa=1 must open the QA overlay on load")
    require(session.is_visible("#event-log"), "?qa=1 must reveal the diagnostics surface")
    session.js(MARK_DRAWER_JS)
    require(session.js("!!(window.__TEST.drawer && window.__TEST.drawer.getClientRects().length)"),
            "revealed QA drawer must be visible")
    require(session.js(FOCUS_IN_DRAWER_JS) is False, "?qa=1 must not transfer initial focus")
    require(session.js("window.chaos.enabled") is True, "revealed QA overlay must enable chaos controls")
    text = session.js("document.body.innerText") or ""
    for term in ("sandbox", "challenge", "QA playground", "punching bag", "chaos panel", "debug console"):
        require(term.lower() not in text.lower(), "forbidden tester vocabulary %r visible in QA view" % term)


def check_secret_injection(session, timing):
    injection_ms = timing["secretInjectionMs"]
    tolerance = timing["timingToleranceMs"]
    session.wait_for("performance.now() > 500", timeout=3)
    require(not session.js("!!document.querySelector('#secret-target-btn')"),
            "secret button must be absent before %dms" % injection_ms)
    slot = session.box(FROZEN["secret_slot"])
    require(slot and slot["w"] > 0 and slot["h"] > 0,
            "secret slot must reserve layout before injection")

    session.wait_for("performance.now() >= %d" % (injection_ms - tolerance), timeout=5)
    require(not session.js("!!document.querySelector('#secret-target-btn')"),
            "secret button appeared earlier than %dms" % (injection_ms - tolerance))

    cls_before = session.json_eval("window.__CLS") or {}
    baseline_shift = cls_before.get("value") or 0
    session.wait_for("!!document.querySelector('#secret-target-btn')",
                     timeout=(injection_ms + tolerance) / 1000.0 + 2,
                     description="secret button injection")
    appeared_at = session.js("performance.now()")
    require(appeared_at >= injection_ms - tolerance,
            "secret button injected too early (%.0fms)" % appeared_at)
    require(session.js("document.querySelectorAll('#secret-target-btn').length") == 1,
            "#secret-target-btn must resolve to exactly one element")
    require(session.js(
        "!!document.querySelector('#secret-target-btn').closest('[data-qa=\"secret-target-slot\"]')"),
        "#secret-target-btn must live inside data-qa='secret-target-slot'")

    ceiling = seq_ceiling(session.logs())
    session.click("#secret-target-btn")
    session.wait_for("window.__QA_LOG.logs().some((entry) => entry.seq > %d)" % ceiling,
                     timeout=3, description="secret button click telemetry")
    time.sleep(0.6)
    require(session.js("document.querySelectorAll('#secret-target-btn').length") == 1,
            "secret button must be injected exactly once")

    cls = session.json_eval("window.__CLS") or {}
    require("error" not in cls, "layout-shift observer failed: %s" % cls.get("error"))
    offenders = [entry for entry in cls.get("entries", [])
                 if entry.get("startTime", 0) >= 0 and entry.get("value", 0) > 0
                 and any(source in ("secret-target-slot", "secret-target-btn")
                         for source in entry.get("sources", []))]
    require(not offenders, "secret injection caused layout shift: %s" % offenders[:2])
    injected_shift = (cls.get("value") or 0) - baseline_shift
    require(injected_shift < 0.02,
            "secret injection shifted layout by %.3f" % injected_shift)


def check_shadow(session):
    info = session.json_eval(r"""(() => {
      const host = document.querySelector('sandbox-shadow-card');
      if (!host) return {host: false};
      const root = host.shadowRoot;
      return {
        host: true,
        hasRoot: !!root,
        mode: root ? root.mode : null,
        innerBtn: !!(root && root.querySelector('[data-qa="shadow-inside-btn"]')),
        innerInput: !!(root && root.querySelector('[data-qa="shadow-inside-input"]'))
      };
    })()""")
    require(info["host"], "missing <sandbox-shadow-card>")
    require(info["hasRoot"] and info["mode"] == "open", "shadow root must be open")
    require(info["innerBtn"] and info["innerInput"], "shadow internals missing")

    session.js(r"""(() => {
      window.__TEST.composed = [];
      document.addEventListener('shadow-node-interact', (event) => {
        const first = event.composedPath && event.composedPath()[0];
        window.__TEST.composed.push({
          detail: event.detail,
          bubbles: event.bubbles,
          composed: event.composed,
          origin: first && first.getAttribute ? (first.getAttribute('data-qa') || first.id || first.tagName) : null
        });
      }, true);
      return true;
    })()""")
    geometry = session.json_eval(r"""(() => {
      const host = document.querySelector('sandbox-shadow-card');
      const el = host.shadowRoot.querySelector('[data-qa="shadow-inside-btn"]');
      el.scrollIntoView({block: 'center'});
      const rect = el.getBoundingClientRect();
      return {x: rect.left + rect.width / 2, y: rect.top + rect.height / 2, w: rect.width};
    })()""")
    require(geometry and geometry["w"] > 0, "shadow internal button is not clickable")
    session.click_at(geometry["x"], geometry["y"])
    session.wait_for("window.__TEST.composed.length > 0", timeout=3, description="shadow-node-interact event")
    event = session.json_eval("window.__TEST.composed[0]")
    detail = event["detail"] or {}
    require(set(detail) >= {"nodeId", "action", "valueLength", "trusted"},
            "shadow detail shape drift: %s" % detail)
    require(event["bubbles"] is True and event["composed"] is True,
            "shadow-node-interact must bubble and be composed")
    require(detail.get("trusted") is True, "real click must be trusted in the composed detail")
    require(event["origin"] == "shadow-inside-btn", "composedPath()[0] attribution drift: %r" % event["origin"])

    entry = session.log_entry(channel="shadow")
    require(entry is not None, "shadow interaction must be logged on the shadow channel")
    blob = json.dumps(entry)
    require("shadow-inside-btn" in blob, "shadow log entry must attribute the inner node, got %s" % blob[:200])

    session.js(r"""(() => {
      const host = document.querySelector('sandbox-shadow-card');
      const input = host.shadowRoot.querySelector('[data-qa="shadow-inside-input"]');
      input.focus();
      return document.activeElement === input;
    })()""")
    session.type_text("abc", delay=0.05)
    session.wait_for("window.__TEST.composed.length > 1", timeout=3, description="shadow input event")
    typed = session.json_eval("window.__TEST.composed[window.__TEST.composed.length - 1]")
    require((typed["detail"] or {}).get("valueLength", 0) >= 1,
            "shadow detail.valueLength must report masked input length")


def check_iframe(session):
    info = session.json_eval(r"""(() => {
      const frame = document.querySelector('#sandbox-iframe');
      if (!frame || !frame.contentDocument) return null;
      const doc = frame.contentDocument;
      const pick = (candidates, fallback) => {
        for (const selector of candidates) if (doc.querySelector(selector)) return selector;
        return fallback;
      };
      return {
        sandbox: frame.getAttribute('sandbox') || '',
        sourceLength: (frame.getAttribute('srcdoc') || frame.getAttribute('src') || '').length,
        form: pick(['[data-qa="iframe-form"]', 'form'], 'form'),
        input: pick(['[data-qa="iframe-user-input"]', '[data-qa="iframe-input"]', 'input[type="text"]', 'input'], 'input'),
        submit: pick(['[data-qa="iframe-submit-btn"]', '[data-qa="iframe-submit"]', 'button[type="submit"]', 'button'], 'button')
      };
    })()""")
    require(info is not None, "sandboxed iframe with a same-origin document is required")
    require("allow-scripts" in info["sandbox"] and "allow-same-origin" in info["sandbox"],
            "iframe sandbox flags must allow scripts and same-origin telemetry")
    require(info["sourceLength"] > 0, "iframe document source must be populated")

    session.js(r"""(() => {
      const frame = document.querySelector('#sandbox-iframe');
      const win = frame.contentWindow;
      win.__ACKS = [];
      win.addEventListener('message', (event) => { try { if (event.data && event.data.type === 'sandbox-form-ack') win.__ACKS.push(event.data); } catch (error) {} });
      window.__TEST.messages = [];
      return true;
    })()""")
    session.js(r"""(() => {
      const frame = document.querySelector('#sandbox-iframe');
      const doc = frame.contentDocument;
      const field = doc.querySelector(%s);
      field.focus();
      field.select && field.select();
      return true;
    })()""" % json.dumps(info["input"]))
    session.type_text("42", delay=0.05)
    session.click_in_frame("#sandbox-iframe", info["submit"])

    session.wait_for(
        "window.__TEST.messages.some((m) => m.data && m.data.type === 'sandbox-form-submit')",
        timeout=5, description="sandbox-form-submit telemetry")
    message = session.js(
        "JSON.stringify(window.__TEST.messages.find((m) => m.data && m.data.type === 'sandbox-form-submit'))")
    envelope = json.loads(message)["data"]
    require(envelope.get("v") == 1, "envelope version must be 1")
    require(envelope.get("source") == "sandbox-frame", "envelope source must be sandbox-frame")
    require(isinstance(envelope.get("requestId"), str) and envelope["requestId"], "requestId required")
    payload = envelope.get("payload") or {}
    require(isinstance(payload.get("fieldName"), str), "payload.fieldName required")
    require(isinstance(payload.get("valueLength"), int), "payload.valueLength required")
    require("submittedAt" in payload, "payload.submittedAt required")
    require(session.js("window.__TEST.messages.find((m) => m.data && m.data.type === 'sandbox-form-submit').sameSource"),
            "parent must validate event.source === iframe.contentWindow")

    session.wait_for("document.querySelector('#sandbox-iframe').contentWindow.__ACKS.length > 0",
                     timeout=3, description="sandbox-form-ack")
    ack = session.json_eval("document.querySelector('#sandbox-iframe').contentWindow.__ACKS[0]")
    require(ack.get("v") == 1 and ack.get("source") == "parent", "ack envelope drift: %s" % ack)
    require(ack.get("type") == "sandbox-form-ack", "ack type must be sandbox-form-ack")
    require((ack.get("payload") or {}).get("requestId") == envelope["requestId"],
            "ack must echo the requestId")
    require((ack.get("payload") or {}).get("reason") in ("accepted", "validation_error"),
            "ack reason must be a frozen reason code")
    ceiling_acks = session.js("document.querySelector('#sandbox-iframe').contentWindow.__ACKS.length")

    malformed = [
        "null",
        "'malformed-envelope'",
        "42",
        "{}",
        "{v: 2, source: 'parent', type: 'sandbox-form-submit', requestId: 'bad-v', payload: {}}",
        "{v: 1, source: 'parent', type: 'unknown-type', requestId: 'unknown', payload: {}}",
        "{v: 1, source: 'parent', type: 'sandbox-form-submit', requestId: 'null-payload', payload: null}",
    ]
    for expression in malformed:
        session.js("document.querySelector('#sandbox-iframe').contentWindow.postMessage(%s, '*')" % expression)
    session.js(r"""window.postMessage({v: 1, source: 'sandbox-frame', type: 'sandbox-form-submit',
      requestId: 'forged-1', payload: {fieldName: 'forged', valueLength: 1, submittedAt: Date.now()}}, '*')""")
    time.sleep(0.4)
    errors = session.page_errors()
    require(not errors, "malformed or unexpected-source messages must not throw: %s" % errors[:3])
    require(session.js("document.querySelector('#sandbox-iframe').contentWindow.__ACKS.length") == ceiling_acks,
            "malformed envelopes must not produce acknowledgements")
    require("forged-1" not in json.dumps(
        session.json_eval("document.querySelector('#sandbox-iframe').contentWindow.__ACKS")),
        "unexpected-source envelope must be ignored")
    require(session.js("document.readyState") == "complete", "page must survive hostile envelopes")


def check_routes(session, base_url, product_content):
    titles = contract.route_titles(product_content)
    initial = route_snapshot(session)
    require((initial["mirror"] or {}).get("route") == "dashboard",
            "default route must be dashboard")
    require(initial["title"] == contract.get_key(titles, "dashboard"),
            "default document title must be the dashboard product title")
    require(initial["heading"], "default route view must render #route-heading")
    ceiling = len(session.requests)

    for route in ("analytics", "settings"):
        selector = nav_selector(session, route)
        require(selector, "primary navigation control for %r is missing" % route)
        session.click(selector)
        session.wait_for("location.hash === '#/%s'" % route, timeout=3,
                         description="hash route %s" % route)
        snapshot = require_route(session, route, titles, "route %s" % route)
        require(snapshot["headingFocused"], "route change must focus #route-heading")
        require(any(route in (value or "") for value in snapshot["activeNav"]),
                "active nav state for %r is missing: %s" % (route, snapshot["activeNav"]))
    require(session.external_requests() == [], "route changes must not issue network requests")
    require(len(session.requests) == ceiling, "route changes must not trigger resource loads")
    require(session.log_entry(channel="route") is not None, "route changes must be logged on the route channel")

    session.js("history.back()")
    session.wait_for("location.hash === '#/analytics'", timeout=3, description="history back")
    require_route(session, "analytics", titles, "popstate back")
    session.js("history.forward()")
    session.wait_for("location.hash === '#/settings'", timeout=3, description="history forward")
    require_route(session, "settings", titles, "popstate forward")

    session.js(r"""(() => {
      window.__origPushState = history.pushState;
      history.pushState = function () { throw new Error('pushState blocked by contract test'); };
      return true;
    })()""")
    selector = nav_selector(session, "dashboard")
    require(selector, "primary navigation control for dashboard is missing")
    session.click(selector)
    session.wait_for("location.hash === '#/dashboard'", timeout=3,
                     description="pushState failure fallback to location.hash")
    require_route(session, "dashboard", titles, "hash fallback")
    session.js("history.pushState = window.__origPushState; true;")

    session.js("location.hash = '#/no-such-product-route'; true;")
    session.wait_for("window.__QA_ROUTE_STATE.route === 'unknown'", timeout=3,
                     description="unknown route fallback")
    unknown = route_snapshot(session)
    require(unknown["title"] == contract.UNKNOWN_ROUTE_TITLE,
            "unknown route title drift: %r" % unknown["title"])
    require(unknown["heading"], "unknown route must render a product-style heading")
    require(unknown["announcer"], "unknown route must announce through #route-announcer")

    session.navigate(base_url + "#/analytics", ready_expr=BOOT_EXPR)
    require_route(session, "analytics", titles, "deep hash load")
    require(session.js("location.protocol") == "file:", "deep load must stay on file://")
    errors = session.page_errors()
    require(not errors, "route transitions raised errors: %s" % errors[:3])


def resolve_combobox(session):
    return session.json_eval(r"""(() => {
      const visible = [...document.querySelectorAll('[role="combobox"]')]
        .filter((el) => el.getClientRects().length > 0);
      const target = visible.find((el) => el.getAttribute('aria-controls')) || visible[0];
      if (!target) return null;
      target.setAttribute('data-qa-probe', 'combobox');
      return {selector: '[data-qa-probe="combobox"]', hasControls: !!target.getAttribute('aria-controls')};
    })()""")


def combobox_state(session, selector):
    return session.json_eval(r"""(() => {
      const cb = document.querySelector(%s);
      if (!cb) return null;
      const listId = cb.getAttribute('aria-controls');
      const list = listId ? document.getElementById(listId) : document.querySelector('[role="listbox"]');
      const options = list ? [...list.querySelectorAll('[role="option"]')] : [];
      const activeId = cb.getAttribute('aria-activedescendant');
      const active = activeId ? document.getElementById(activeId) : null;
      const input = cb.querySelector('input');
      return {
        expanded: cb.getAttribute('aria-expanded'),
        activeId: activeId,
        activeText: active ? active.textContent.trim() : null,
        optionCount: options.length,
        listVisible: list ? (!list.hidden && list.getClientRects().length > 0) : null,
        selected: options.filter((o) => o.getAttribute('aria-selected') === 'true')
          .map((o) => o.textContent.trim()),
        inputValue: input ? input.value : null,
        label: (cb.textContent || '').trim()
      };
    })()""" % json.dumps(selector))


def check_combobox(session):
    info = resolve_combobox(session)
    require(info is not None, "settings must expose a WAI-ARIA combobox")
    require(info["hasControls"], "combobox must reference its listbox through aria-controls")
    selector = info["selector"]
    session.focus(selector)
    state = combobox_state(session, selector)
    require(state["expanded"] == "false", "combobox must start collapsed")
    require(state["optionCount"] >= 2, "combobox needs at least two options")

    session.press_key("ArrowDown")
    session.wait_for("document.querySelector(%s).getAttribute('aria-expanded') === 'true'" % json.dumps(selector),
                     timeout=2, description="ArrowDown expands the listbox")
    opened = combobox_state(session, selector)
    require(opened["activeId"], "aria-activedescendant must track the active option")
    require(opened["activeText"], "active option must resolve through aria-activedescendant")
    require(opened["listVisible"] is True, "listbox must be visible while expanded")

    session.press_key("ArrowDown")
    time.sleep(0.1)
    second = combobox_state(session, selector)
    require(second["activeId"] != opened["activeId"], "ArrowDown must move the active option")

    session.press_key("Enter")
    session.wait_for("document.querySelector(%s).getAttribute('aria-expanded') === 'false'" % json.dumps(selector),
                     timeout=2, description="Enter selects and collapses")
    chosen = combobox_state(session, selector)
    require(len(chosen["selected"]) == 1, "exactly one option must be aria-selected")
    selected_text = chosen["selected"][0]
    require(selected_text in (chosen["inputValue"] or "") or selected_text.lower() in (chosen["label"] or "").lower() or (chosen["label"] or "").lower() in selected_text.lower(),
            "selected option must be reflected in the control, got (%r, %r)" % (chosen["label"], chosen["inputValue"]))

    session.press_key("ArrowDown")
    time.sleep(0.1)
    session.press_key("Escape")
    session.wait_for("document.querySelector(%s).getAttribute('aria-expanded') === 'false'" % json.dumps(selector),
                     timeout=2, description="Escape collapses the listbox")

    session.press_key("ArrowDown")
    time.sleep(0.1)
    session.press_key("Tab")
    session.wait_for("document.querySelector(%s).getAttribute('aria-expanded') === 'false'" % json.dumps(selector),
                     timeout=2, description="Tab closes the listbox")

    session.focus(selector)
    session.press_key("ArrowDown")
    time.sleep(0.1)
    session.click_at(8, 8)
    session.wait_for("document.querySelector(%s).getAttribute('aria-expanded') === 'false'" % json.dumps(selector),
                     timeout=2, description="outside click closes the listbox")


def resolve_trust_input(session):
    return session.json_eval(r"""(() => {
      const candidates = ['[data-qa="trust-input"]', '[data-qa="trust-check-input"]', '#trust-input',
        '[data-qa="genuine-username-input"]', '#genuine-username-input', '[data-qa="trust-check"]'];
      let el = null;
      for (const selector of candidates) {
        const found = document.querySelector(selector);
        if (found) { el = found; break; }
      }
      if (!el) {
        el = [...document.querySelectorAll('input')].find((input) =>
          /trust/i.test((input.dataset.qa || '') + ' ' + (input.id || '') + ' ' +
                        (input.name || '') + ' ' + (input.getAttribute('aria-label') || '')));
      }
      if (!el) return null;
      el.setAttribute('data-qa-probe', 'trust-input');
      return {selector: '[data-qa-probe="trust-input"]', type: el.type,
              label: el.getAttribute('aria-label') || el.id || ''};
    })()""")


def clear_field(session, selector):
    session.focus(selector)
    session.press_shortcut("a", 2)  # Ctrl+A
    session.press_key("Backspace")


def check_trust_input(session, contract_data):
    _, trust_block = contract.find_dict(contract_data, "cadenceThresholdMs", "codes")
    require(trust_block is not contract.MISSING, "selector_contract.json missing trust cadence block")
    cadence_ms = contract.get_key(trust_block, "cadenceThresholdMs")
    info = resolve_trust_input(session)
    require(info is not None, "settings must expose the trust-check input")
    selector = info["selector"]
    session.js(VERDICT_JS)
    codes = contract.TRUST_CODES
    canary = "trust-canary-9f3a"

    clear_field(session, selector)
    session.type_text(canary, delay=(cadence_ms + 40) / 1000.0)
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes["ACCEPTED"]),
                             timeout=4, description="trusted typing accepted"),
            "trusted keyboard input must be accepted")
    time.sleep(0.25)
    require(canary not in json.dumps(session.logs()),
            "event log must never store the raw trust-input value")

    session.js(r"""(() => {
      const el = document.querySelector(%s);
      const descriptor = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
      descriptor.set.call(el, 'synthetic-setter-payload');
      return el.value;
    })()""" % json.dumps(selector))
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes["SYNTHETIC_VALUE_SETTER"]),
                             timeout=3, description="synthetic value setter rejected"),
            "synthetic value setter must be rejected")
    require("synthetic-setter-payload" not in json.dumps(session.logs()),
            "rejected synthetic payload must not be stored raw in the log")

    session.js("document.querySelector(%s).dispatchEvent(new Event('input', {bubbles: true}))"
               % json.dumps(selector))
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes["UNTRUSTED_EVENT"]),
                             timeout=3, description="untrusted dispatchEvent rejected"),
            "synthetic dispatchEvent must be rejected")

    clear_field(session, selector)
    session.press_rapid("ab")
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes["CADENCE_VIOLATION"]),
                             timeout=3, description="cadence violation rejected"),
            "keystrokes faster than %sms must be rejected as a cadence violation" % cadence_ms)


def form_state(session):
    return session.js(FORM_STATE_JS)


def wait_for_form_state(session, expected, timeout):
    return session.wait_for(
        "(%s) === %s" % (FORM_STATE_JS.replace("\n", " "), json.dumps(expected)),
        timeout=timeout, interval=0.03, description="form state %s" % expected)


def fill_profile(session, name, email):
    if name is not None:
        clear_field(session, FROZEN["profile_name"])
        session.insert_text(name)
    if email is not None:
        clear_field(session, FROZEN["profile_email"])
        session.insert_text(email)


def submit_profile(session, loading_ms, tolerance):
    session.click(FROZEN["profile_submit"])
    deadline = time.time() + max(0.05, (loading_ms + tolerance) / 1000.0)
    observed = None
    while time.time() < deadline:
        observed = form_state(session)
        if observed == "loading":
            break
        time.sleep(0.02)
    require(observed == "loading",
            "profile submit must expose the loading state for %dms, saw %r" % (loading_ms, observed))


def check_profile_form(session, timing):
    loading_ms = timing["profileSubmitLoadingMs"]
    tolerance = timing["timingToleranceMs"]
    require(session.is_visible(FROZEN["profile_form"]), "profile form must be visible on settings")
    session.js(VERDICT_JS)
    codes = contract.FORM_CODES

    fill_profile(session, "", "not-an-email")
    submit_profile(session, loading_ms, tolerance)
    require(wait_for_form_state(session, "validation_error", (loading_ms + tolerance) / 1000.0 + 2),
            "invalid profile submit must end in validation_error")
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes[0]), timeout=3),
            "missing name must report %s" % codes[0])

    fill_profile(session, "Avery Chen", "not-an-email")
    submit_profile(session, loading_ms, tolerance)
    require(wait_for_form_state(session, "validation_error", (loading_ms + tolerance) / 1000.0 + 2),
            "invalid email must end in validation_error")
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes[1]), timeout=3),
            "invalid email must report %s" % codes[1])

    fill_profile(session, "Avery Chen", "avery.chen@example.com")
    submit_profile(session, loading_ms, tolerance)
    require(wait_for_form_state(session, "success", (loading_ms + tolerance) / 1000.0 + 2),
            "valid profile submit must end in success")
    require(session.wait_for("window.__TEST.verdict(%s)" % json.dumps(codes[2]), timeout=3),
            "valid profile submit must report %s" % codes[2])

    analytics = nav_selector(session, "analytics")
    settings = nav_selector(session, "settings")
    session.click(analytics)
    session.wait_for("location.hash === '#/analytics'", timeout=3)
    session.click(settings)
    session.wait_for("location.hash === '#/settings'", timeout=3)
    require(wait_for_form_state(session, "idle", 2),
            "route change must reset the profile form state to idle")
    require(session.external_requests() == [], "profile submit must not touch the network")


def check_chaos(session, timing):
    dismiss_ms = timing["modalAutoDismissMs"]
    tolerance = timing["timingToleranceMs"]
    require(session.js("window.chaos.enabled") is False,
            "chaos must stay disabled until the QA overlay opens")
    session.js("window.__TEST.preModalFocus = document.activeElement; true;")

    opened_at = time.time()
    session.js("window.chaos.actions.popup()")
    session.wait_for("(() => { const m = document.getElementById('demo-modal');"
                     " return !!m && !m.hidden && m.getClientRects().length > 0; })()",
                     timeout=3, description="chaos popup opens the modal")
    modal = session.json_eval(MODAL_STATE_JS)
    require(modal["role"] == "dialog", "chaos modal must use role=dialog")
    require(modal["ariaModal"] == "true", "chaos modal must set aria-modal=true")
    require(modal["labelText"], "chaos modal must expose an accessible name through aria-labelledby")
    require(modal["inModal"], "chaos modal must receive initial focus")

    time.sleep(max(0.0, opened_at + (dismiss_ms - tolerance) / 1000.0 - time.time()))
    still_open = session.json_eval(MODAL_STATE_JS)
    require(still_open["visible"], "chaos modal dismissed before %dms" % (dismiss_ms - tolerance))

    session.wait_for("(() => { const m = document.getElementById('demo-modal');"
                     " return !m || m.hidden || m.getClientRects().length === 0; })()",
                     timeout=(dismiss_ms + tolerance) / 1000.0 + 2,
                     description="chaos modal auto-dismiss")
    elapsed = (time.time() - opened_at) * 1000.0
    require(elapsed >= dismiss_ms - tolerance, "chaos modal dismissed too early (%.0fms)" % elapsed)
    require(elapsed <= dismiss_ms + tolerance * 3, "chaos modal dismissed too late (%.0fms)" % elapsed)
    require(session.js("document.getElementById('demo-modal').contains(document.activeElement)") is False,
            "focus must leave the dismissed modal")
    restored = session.js(r"""(() => {
      const stored = window.__TEST.preModalFocus;
      return document.activeElement === stored || document.activeElement === document.body;
    })()""")
    require(restored, "closing the modal must restore focus to the invoking control")

    order_expr = r"""[...document.querySelectorAll('[data-qa^="card"], [id^="card-"], main > section')]
      .map((el) => el.getAttribute('data-qa') || el.id || (el.className || '').trim())"""
    baseline = session.json_eval(order_expr)
    require(len(baseline) >= 2, "Fisher-Yates mutation needs at least two product cards")
    changed = False
    for _ in range(6):
        session.js("window.chaos.actions.mutate()")
        time.sleep(0.2)
        current = session.json_eval(order_expr)
        require(sorted(current) == sorted(baseline),
                "DOM mutation must preserve card identity mapping: %s vs %s" % (current, baseline))
        if current != baseline:
            changed = True
            break
    require(changed, "Fisher-Yates mutation never changed the card order")

    target = FROZEN["dynamic_target_btn"]
    require(session.js("!!document.querySelector(%s)" % json.dumps(target)), "dynamic button missing")
    activated = False
    for argument in ("", "true"):
        session.js("window.chaos.actions.shield(%s)" % argument)
        time.sleep(0.2)
        ceiling = seq_ceiling(session.logs())
        session.click(target)
        time.sleep(0.35)
        fresh = new_entries(session, ceiling)
        intercepted = [entry for entry in fresh
                       if entry.get("channel") == "chaos"
                       and re.search(r"intercept|shield|swallow", json.dumps(entry), re.I)]
        clicked = [entry for entry in fresh
                   if entry.get("channel") == "dom" and "dynamic-target-btn" in json.dumps(entry)]
        if intercepted and not clicked:
            activated = True
            break
    require(activated, "click shield must intercept the button click and log interception telemetry")
    session.js("window.chaos.actions.shield(false)")
    require(session.js("window.chaos.enabled") is False, "chaos actions must not flip the enabled flag")


def check_event_log(session, contract_data):
    _, channels = contract.find_list(contract_data, ["dom"], exact_all=True)
    channel_names = [name.lower() for name in channels]
    logs = session.logs()
    require(logs, "event log must already contain entries after the earlier interactions")
    for entry in logs[-40:]:
        require(set(entry) >= {"seq", "ts", "channel", "type", "target", "detail", "trusted"},
                "log entry schema drift: %s" % entry)
        require(entry["channel"] in channel_names, "unknown log channel %r" % entry["channel"])
        require(isinstance(entry["trusted"], bool), "log entry trusted must be boolean")
    shadow_entry = session.log_entry(channel="shadow")
    require(shadow_entry is not None, "shadow channel entries must exist")
    require(seq_ceiling(logs) > 0, "log sequence numbers must be positive")

    session.js(r"""(() => {
      window.__TEST.subscribed = 0;
      window.__TEST.unsubscribe = window.__QA_LOG.subscribe(() => { window.__TEST.subscribed += 1; });
      window.__QA_LOG.push({seq: 0, ts: Date.now(), channel: 'dom', type: 'PROBE', target: 'probe',
        detail: {index: -1}, trusted: true});
      return window.__TEST.subscribed;
    })()""")
    session.wait_for("window.__TEST.subscribed > 0", timeout=2, description="log subscription")
    require(session.js("typeof window.__QA_LOG.flush") == "function", "log flush must be callable")

    row_expr = ("[...document.querySelectorAll('[data-qa=\"event-log-row\"]')]"
                ".map((row) => row.textContent.trim())")
    all_rows = session.json_eval(row_expr)
    require(all_rows, "event log must render rows for the diagnostics view")

    session.js(r"""(() => {
      const samples = [
        ['shadow', 'SHADOW_PROBE', 0], ['shadow', 'SHADOW_PROBE', 1], ['shadow', 'SHADOW_PROBE', 2],
        ['chaos', 'CHAOS_PROBE', 0], ['chaos', 'CHAOS_PROBE', 1],
        ['route', 'ROUTE_PROBE', 0]
      ];
      for (const [channel, type, index] of samples) {
        window.__QA_LOG.push({seq: 0, ts: Date.now(), channel: channel, type: type,
          target: 'probe-' + index, detail: {index: index}, trusted: true});
      }
      return true;
    })()""")
    time.sleep(0.2)

    filter_selector = FROZEN["log_filter"]
    session.js(MARK_DRAWER_JS)
    session.js("document.documentElement.dataset.qaOverlay = 'open';"
               " if (window.__TEST.drawer) window.__TEST.drawer.removeAttribute('hidden'); true;")
    require(session.is_visible(filter_selector), "event log filter must be reachable in the QA drawer")
    before_filter = session.json_eval(row_expr)
    session.js(r"""(() => {
      const el = document.querySelector(%s);
      el.value = 'shadow';
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
      return el.value;
    })()""" % json.dumps(filter_selector))
    time.sleep(0.25)
    shadow_rows = session.json_eval(row_expr)
    require(shadow_rows, "channel filter must keep matching rows")
    require(len(shadow_rows) < max(1, len(before_filter)),
            "channel filter must hide non-matching rows (%d of %d)" % (len(shadow_rows), len(before_filter)))
    exposes_channels = any(any(name in row.lower() for name in channel_names) for row in before_filter)
    if exposes_channels:
        require(all("shadow" in row.lower() for row in shadow_rows),
                "filtered rows must all belong to the shadow channel")

    session.js(r"""(() => {
      const el = document.querySelector(%s);
      el.value = '';
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
      const search = document.querySelector(%s);
      search.value = 'SHADOW_PROBE';
      search.dispatchEvent(new Event('input', {bubbles: true}));
      return search.value;
    })()""" % (json.dumps(filter_selector), json.dumps(FROZEN["log_search"])))
    time.sleep(0.25)
    searched = session.json_eval(row_expr)
    require(searched, "search must keep matching rows")
    require(all("shadow_probe" in row.lower() for row in searched),
            "search must filter rows to the query")
    session.js(r"""(() => {
      const search = document.querySelector(%s);
      search.value = '';
      search.dispatchEvent(new Event('input', {bubbles: true}));
      return true;
    })()""" % json.dumps(FROZEN["log_search"]))
    time.sleep(0.2)

    session.js(r"""(() => {
      window.__TEST.clipboard = null;
      try {
        Object.defineProperty(navigator, 'clipboard', {
          configurable: true,
          value: {
            writeText: async (text) => { window.__TEST.clipboard = String(text); return undefined; },
            readText: async () => window.__TEST.clipboard || ''
          }
        });
      } catch (error) { window.__TEST.clipboardError = String(error); }
      document.addEventListener('copy', (event) => {
        const selection = String(document.getSelection());
        if (selection && !window.__TEST.clipboard) window.__TEST.clipboard = selection;
      }, true);
      return true;
    })()""")
    session.click(FROZEN["log_copy"])
    try:
        session.wait_for("!!window.__TEST.clipboard", timeout=4, description="copy output")
    except AssertionError:
        raise AssertionError("copy control produced no capturable clipboard output")
    copied = session.js("window.__TEST.clipboard") or ""
    require(len(copied) > 20, "copied log output looks empty (%d chars)" % len(copied))
    require("trust-canary-9f3a" not in copied, "copied logs must redact raw trust-input values")
    require("avery.chen@example.com" not in copied, "copied logs must redact raw form values")
    require("SHADOW_PROBE" in copied or "shadow" in copied.lower(), "copied logs must contain log rows")

    size_before = session.json_eval(r"""(() => {
      const el = document.getElementById('event-log');
      return {className: el.className, expanded: el.getAttribute('aria-expanded'),
              height: el.getBoundingClientRect().height};
    })()""")
    session.click(FROZEN["log_size"])
    time.sleep(0.25)
    size_after = session.json_eval(r"""(() => {
      const el = document.getElementById('event-log');
      return {className: el.className, expanded: el.getAttribute('aria-expanded'),
              height: el.getBoundingClientRect().height};
    })()""")
    require(size_before != size_after, "size toggle must change the event log presentation")

    session.js(r"""(() => {
      for (let index = 0; index < 300; index += 1) {
        window.__QA_LOG.push({seq: 0, ts: Date.now(), channel: 'dom', type: 'BULK',
          target: 'bulk-' + index, detail: {index: index}, trusted: true});
      }
      return true;
    })()""")
    time.sleep(0.4)
    ring = session.logs()
    require(len(ring) == 250, "ring buffer must cap at 250 entries, got %d" % len(ring))
    indices = [(entry.get("detail") or {}).get("index") for entry in ring]
    require(indices[0] == 50, "ring buffer must evict in FIFO order, first index=%r" % indices[0])
    require(indices[-1] == 299, "newest entry must be retained, last index=%r" % indices[-1])
    sequences = [entry.get("seq") for entry in ring]
    require(all(isinstance(value, int) for value in sequences), "log seq values must be integers")
    require(sequences == sorted(sequences), "log sequence numbers must be monotonic")
    rendered = session.json_eval("document.querySelectorAll('[data-qa=\"event-log-row\"]').length")
    require(rendered <= 250, "rendered log rows must stay capped at 250, got %d" % rendered)
    require(rendered > 0, "log rows must still render after eviction")


def main():
    runner = contract.Runner("RUNTIME CONTRACT SUITE")
    contract_data = product_content = timing = None
    try:
        contract_data = contract.load_fixture("selector_contract.json")
        product_content = contract.load_fixture("product_content.json")
        _, timing_block = contract.find_dict(contract_data, "secretInjectionMs", "modalAutoDismissMs")
        require(timing_block is not contract.MISSING, "selector_contract.json missing timing constants")
        timing = {key: contract.get_key(timing_block, key) for key in
                  ("secretInjectionMs", "modalAutoDismissMs", "profileSubmitLoadingMs", "timingToleranceMs")}
        base_url = "file://" + contract.HTML_PATH
        chrome_binary()
    except contract.ContractBlocker as exc:
        print("BLOCKED: %s" % exc)
        return 1
    except (AssertionError, ChromeUnavailable) as exc:
        print("BLOCKED: %s" % exc)
        return 1

    try:
        with ChromeSession(base_url, capture_network=True) as session:
            runner.check("boot contract and frozen globals", check_boot, session, timing)
            runner.check("QA reveal shortcut and focus contract", check_qa_reveal, session)
            runner.check("secret button timing and layout stability", check_secret_injection, session, timing)
            runner.check("shadow DOM composed event", check_shadow, session)
            runner.check("iframe postMessage telemetry and hostile envelopes", check_iframe, session)
            runner.check("hash route transitions, history and titles", check_routes,
                         session, base_url, product_content)
            session.click(nav_selector(session, "settings"))
            session.wait_for("window.__QA_ROUTE_STATE && window.__QA_ROUTE_STATE.route === 'settings'",
                             timeout=3, description="navigate to settings for form checks")
            runner.check("WAI-ARIA combobox keyboard path", check_combobox, session)
            runner.check("trust input defenses", check_trust_input, session, contract_data)
            runner.check("profile form state machine", check_profile_form, session, timing)
            session.click(nav_selector(session, "dashboard"))
            session.wait_for("window.__QA_ROUTE_STATE && window.__QA_ROUTE_STATE.route === 'dashboard'",
                             timeout=3, description="navigate to dashboard for log and chaos checks")
            runner.check("event log ring buffer, filters, copy and redaction", check_event_log,
                         session, contract_data)
            runner.check("chaos actions and timing", check_chaos, session, timing)
            runner.check("no network activity during the session", lambda s: require(
                s.external_requests() == [], "external requests observed: %s" % s.external_requests()[:3]),
                session)
            runner.check("no page errors during the session", lambda s: require(
                not s.page_errors(), "page errors: %s" % s.page_errors()[:3]), session)

        with ChromeSession(base_url + "?qa=1", capture_network=True) as qa_session:
            runner.check("?qa=1 reveal semantics", check_qa_query_param, qa_session)
    except ChromeUnavailable as exc:
        print("BLOCKED: %s" % exc)
        return 1
    return runner.finish()


if __name__ == "__main__":
    sys.exit(main())

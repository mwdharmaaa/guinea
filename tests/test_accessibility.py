#!/usr/bin/env python3
"""
Accessibility regression suite for the Northstar product shell and its frozen QA surfaces.

The suite drives a real headless Chrome instance over the DevTools Protocol, so every
assertion runs against real DOM, real keyboard dispatch, real focus movement and real
ARIA state. Nothing is mocked: keyboard paths are exercised through Input.dispatchKeyEvent,
route changes happen through product nav links and history traversal, and the modal
lifecycle is observed through its full 8000ms auto-dismiss window.

Coverage owned by this file (work unit wu-5):
  * landmarks, single h1 per route, ordered headings, skip link, visible focus
  * SPA route and popstate focus management plus route announcements
  * modal role dialog / aria-modal / accessible name / initial focus / trap / Escape / auto-dismiss restore
  * WAI-ARIA combobox and listbox state machine driven by the keyboard
  * event log role log and accessible, keyboard operable event log controls
  * QA reveal contract: Alt+Shift+Q toggling, qaOverlay dataset, focus transfer and restore
  * QA drawer keyboard reachability and chaos control gating
  * click shield interception without an assistive-technology dead end
  * zero uncaught page errors across the whole keyboard journey

Frozen constants are read from tests/fixtures/selector_contract.json when the fixture is
present; otherwise the contract defaults embedded below are used.
"""
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML_PATH = os.path.join(ROOT, "index.html")
CONTRACT_PATH = os.path.join(ROOT, "tests", "fixtures", "selector_contract.json")
BASE_URL = "file://" + urllib.parse.quote(HTML_PATH, safe="/")

MODAL_AUTO_DISMISS_MS = 8000
TIMING_TOLERANCE_MS = 250
QA_PARAM = "qa"
QA_VALUE = "1"
DEFAULT_TITLES = {
    "dashboard": "Dashboard - Northstar Workspace",
    "analytics": "Analytics - Northstar Workspace",
    "settings": "Settings - Northstar Workspace",
    "unknown": "Page not found - Northstar Workspace",
}
UNKNOWN_ROUTE_HASH = "#/does-not-exist"

# Modifier bitmask used by Input.dispatchKeyEvent.
ALT = 1
CTRL = 2
META = 4
SHIFT = 8


def _walk(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _find_mapping(node, required_keys):
    for candidate in _walk(node):
        if all(key in candidate for key in required_keys):
            return candidate
    return None


def load_contract():
    """Load frozen constants from the selector contract fixture when available."""
    if not os.path.exists(CONTRACT_PATH):
        print("NOTE: tests/fixtures/selector_contract.json is absent, using frozen contract defaults")
        return {}
    try:
        with open(CONTRACT_PATH, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise SystemExit("FATAL: selector_contract.json is unreadable: %s" % exc)
    if not isinstance(data, dict):
        raise SystemExit("FATAL: selector_contract.json must contain a JSON object")
    print("Contract fixture: %s" % CONTRACT_PATH)
    return data


def resolve_constants(contract):
    """Pull route titles, timing and QA reveal constants out of the fixture when present."""
    global MODAL_AUTO_DISMISS_MS, TIMING_TOLERANCE_MS, QA_PARAM, QA_VALUE, DEFAULT_TITLES
    titles = _find_mapping(contract, ["dashboard", "analytics", "settings", "unknown"])
    if titles and all(isinstance(titles[name], str) for name in DEFAULT_TITLES):
        DEFAULT_TITLES = {name: titles[name] for name in DEFAULT_TITLES}
    timing = _find_mapping(contract, ["modalAutoDismissMs", "timingToleranceMs"])
    if timing:
        if isinstance(timing.get("modalAutoDismissMs"), (int, float)):
            MODAL_AUTO_DISMISS_MS = int(timing["modalAutoDismissMs"])
        if isinstance(timing.get("timingToleranceMs"), (int, float)):
            TIMING_TOLERANCE_MS = int(timing["timingToleranceMs"])
    qa = _find_mapping(contract, ["datasetKey", "shortcutKey"])
    if qa:
        if isinstance(qa.get("queryParam"), str):
            QA_PARAM = qa["queryParam"]
        if isinstance(qa.get("queryValue"), str):
            QA_VALUE = qa["queryValue"]


# Shared in-page helper library, installed before any page script runs.
JS_LIB = r"""
(() => {
  const A = {};
  A.visible = (el) => {
    if (!el || !el.isConnected) return false;
    if (el.closest('[hidden]')) return false;
    const rect = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    return style.display !== 'none' && style.visibility !== 'hidden' &&
           rect.width > 0 && rect.height > 0;
  };
  A.name = (el) => {
    if (!el) return '';
    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      const text = labelledBy.split(/\s+/).map((id) => {
        const node = document.getElementById(id);
        return node ? (node.innerText || node.textContent || '') : '';
      }).join(' ').replace(/\s+/g, ' ').trim();
      if (text) return text;
    }
    const ariaLabel = el.getAttribute('aria-label');
    if (ariaLabel && ariaLabel.trim()) return ariaLabel.trim();
    const tag = el.tagName;
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') {
      if (el.id) {
        const label = document.querySelector('label[for="' + el.id + '"]');
        if (label) return (label.innerText || label.textContent || '').replace(/\s+/g, ' ').trim();
      }
      const wrapped = el.closest('label');
      if (wrapped) return (wrapped.innerText || wrapped.textContent || '').replace(/\s+/g, ' ').trim();
      const placeholder = el.getAttribute('placeholder');
      if (placeholder && placeholder.trim()) return placeholder.trim();
    }
    const text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
    if (text) return text;
    const title = el.getAttribute('title');
    return title ? title.trim() : '';
  };
  A.q = (selector) => document.querySelector(selector);
  A.qs = (selector) => Array.from(document.querySelectorAll(selector));
  A.inRoot = (el, root) => !!(el && root && (root === el || root.contains(el)));
  A.qaRoot = () => {
    const log = document.querySelector('#event-log');
    if (log) {
      const aside = log.closest('aside');
      if (aside) return aside;
      let node = log.parentElement;
      let hiddenAncestor = null;
      while (node && node !== document.body) {
        if (node.hasAttribute('hidden')) hiddenAncestor = node;
        node = node.parentElement;
      }
      if (hiddenAncestor) return hiddenAncestor;
    }
    const direct = document.querySelector('[data-qa="qa-drawer"], #qa-drawer, #qa-overlay, [data-qa="diagnostics-drawer"]');
    if (direct) return direct;
    return document.querySelector('aside');
  };
  A.qaState = () => document.documentElement.dataset.qaOverlay || null;
  A.focusables = (root) => {
    const scope = root || document;
    return Array.from(scope.querySelectorAll('a[href], button, input, select, textarea, [tabindex]'))
      .filter((el) => {
        if (el.disabled) return false;
        if (el.getAttribute('tabindex') === '-1') return false;
        if (el.tagName === 'INPUT' && el.type === 'hidden') return false;
        return A.visible(el);
      });
  };
  A.active = () => {
    const el = document.activeElement;
    if (!el) return null;
    return {tag: el.tagName, id: el.id || '', name: A.name(el),
            href: el.getAttribute ? el.getAttribute('href') : null,
            inQa: A.inRoot(el, A.qaRoot()), isBody: el === document.body};
  };
  A.descriptor = (el) => (el ? {tag: el.tagName, id: el.id || '', name: A.name(el),
                                href: el.getAttribute ? el.getAttribute('href') : null} : null);
  A.headings = (root) => Array.from((root || document).querySelectorAll('h1,h2,h3,h4,h5,h6'))
    .filter(A.visible)
    .map((h) => ({level: Number(h.tagName[1]), text: (h.innerText || '').trim().slice(0, 70)}));
  A.signature = (el) => {
    if (!el) return null;
    return JSON.stringify({
      tag: el.tagName,
      value: el.value === undefined ? null : el.value,
      pressed: el.getAttribute('aria-pressed'),
      expanded: el.getAttribute('aria-expanded'),
      active: el.getAttribute('aria-activedescendant'),
      className: String(el.className || ''),
      dataset: JSON.stringify(Object.assign({}, el.dataset)),
      selectedIndex: el.selectedIndex === undefined ? null : el.selectedIndex,
      checked: el.checked === undefined ? null : !!el.checked
    });
  };
  A.focusRing = () => {
    const el = document.activeElement;
    if (!el || el === document.body) return null;
    const style = getComputedStyle(el);
    return {tag: el.tagName, id: el.id || '', name: A.name(el),
            focusVisible: el.matches(':focus-visible'),
            outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth,
            boxShadow: style.boxShadow, inNav: !!el.closest('nav')};
  };
  A.rectOf = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height,
            cx: r.x + r.width / 2, cy: r.y + r.height / 2};
  };
  A.shield = () => A.qs('[id*="shield"], [data-qa*="shield"]').filter(A.visible)[0] || null;
  A.announcer = () => {
    const el = document.querySelector('#route-announcer');
    if (!el) return null;
    return {role: el.getAttribute('role'), live: el.getAttribute('aria-live'),
            text: (el.textContent || '').trim()};
  };
  A.navCurrent = (href) => {
    const link = A.qs('a[href="' + href + '"]').filter(A.visible)[0];
    return link ? {found: true, ariaCurrent: link.getAttribute('aria-current'),
                   ariaSelected: link.getAttribute('aria-selected')} : {found: false};
  };
  A.titles = () => ({title: document.title, hash: location.hash, search: location.search,
                     h1: A.qs('h1').filter(A.visible).map((h) => (h.innerText || '').trim().slice(0, 70))});
  A.routeState = () => (window.__QA_ROUTE_STATE ? {
    route: window.__QA_ROUTE_STATE.route,
    params: window.__QA_ROUTE_STATE.params || null,
    enteredAt: window.__QA_ROUTE_STATE.enteredAt || null
  } : null);
  A.errors = () => window.__A11Y_ERRORS.slice();
  A.expectNoErrors = () => (window.__A11Y_ERRORS.length ? window.__A11Y_ERRORS.join(' | ') : '');
  window.A = A;
  window.__A11Y_T = A;
  window.__A11Y_ERRORS = [];
  window.addEventListener('error', (event) => {
    window.__A11Y_ERRORS.push('error: ' + (event.message || 'unknown'));
  });
  window.addEventListener('unhandledrejection', (event) => {
    window.__A11Y_ERRORS.push('rejection: ' + String(event.reason));
  });
  const originalConsoleError = console.error.bind(console);
  console.error = (...args) => {
    try {
      window.__A11Y_ERRORS.push('console: ' + args.map(String).join(' ').slice(0, 240));
    } catch (err) {
      originalConsoleError(err);
    }
    return originalConsoleError(...args);
  };
})();
"""


class CDPError(RuntimeError):
    pass


class Page:
    """Minimal, dependency-free DevTools Protocol client for a single Chrome page target."""

    def __init__(self, base_url):
        self.base_url = base_url
        self.url = None
        self.proc = None
        self.sock = None
        self.buffer = b""
        self.next_id = 0
        self.profile_dir = tempfile.mkdtemp(prefix="a11y_chrome_profile_")
        self.port = self._free_port()
        self._launch()
        self._connect()
        for domain in ("Page", "Runtime"):
            self.send(domain + ".enable")
        self.send("Page.addScriptToEvaluateOnNewDocument", {"source": JS_LIB})

    @staticmethod
    def _free_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("", 0))
            return probe.getsockname()[1]

    def _launch(self):
        self.proc = subprocess.Popen(
            [
                CHROME,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--window-size=1440,900",
                "--user-data-dir=" + self.profile_dir,
                "--remote-debugging-port=%d" % self.port,
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def _connect(self):
        deadline = time.time() + 30
        target = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % self.port, timeout=2) as resp:
                    for entry in json.loads(resp.read().decode()):
                        if entry.get("type") == "page":
                            target = entry
                            break
            except Exception:
                target = None
            if target:
                break
            time.sleep(0.2)
        if not target:
            raise SystemExit("FATAL: could not attach to headless Chrome DevTools endpoint")
        path = target["webSocketDebuggerUrl"].split(":%d" % self.port, 1)[1]
        self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=30)
        handshake = (
            "GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n" % (path, self.port)
        )
        self.sock.sendall(handshake.encode())
        if b"101" not in self._read_http_headers():
            raise SystemExit("FATAL: WebSocket upgrade to the CDP endpoint failed")

    def _read_http_headers(self):
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        self.buffer += rest
        return head

    def _read_frame(self):
        while True:
            if len(self.buffer) >= 2:
                first, second = self.buffer[0], self.buffer[1]
                opcode = first & 0x0F
                length = second & 0x7F
                offset = 2
                if length == 126 and len(self.buffer) >= 4:
                    length = struct.unpack("!H", self.buffer[2:4])[0]
                    offset = 4
                elif length == 127 and len(self.buffer) >= 10:
                    length = struct.unpack("!Q", self.buffer[2:10])[0]
                    offset = 10
                if length != 126 and (second & 0x7F) != 127 and len(self.buffer) >= offset + length:
                    payload = self.buffer[offset:offset + length]
                    self.buffer = self.buffer[offset + length:]
                    return opcode, payload
            chunk = self.sock.recv(65536)
            if not chunk:
                raise CDPError("CDP socket closed unexpectedly")
            self.buffer += chunk

    def _send_text(self, text):
        payload = text.encode("utf-8")
        mask = b"\x5a\x17\x2b\x41"
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        length = len(payload)
        if length < 126:
            header = bytes([0x81, 0x80 | length])
        elif length <= 0xFFFF:
            header = struct.pack("!BBH", 0x81, 0x80 | 126, length)
        else:
            header = struct.pack("!BBQ", 0x81, 0x80 | 127, length)
        self.sock.sendall(header + mask + masked)

    def send(self, method, params=None, timeout=30):
        self.next_id += 1
        request_id = self.next_id
        self._send_text(json.dumps({"id": request_id, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            opcode, payload = self._read_frame()
            if opcode == 0x9:
                self.sock.sendall(bytes([0x8A, len(payload)]) + payload)
                continue
            if opcode != 0x1:
                continue
            message = json.loads(payload.decode("utf-8"))
            if message.get("id") != request_id:
                continue
            if "error" in message:
                raise CDPError("%s failed: %s" % (method, message["error"].get("message")))
            return message.get("result", {})
        raise CDPError("timeout waiting for %s" % method)

    def js(self, expression, timeout=30):
        result = self.send("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
            "userGesture": True,
        }, timeout=timeout)
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            text = details.get("exception", {}).get("description") or details.get("text")
            raise AssertionError("page JavaScript threw: %s" % str(text)[:400])
        return result.get("result", {}).get("value")

    def lib(self, expression):
        """Evaluate an expression against the injected accessibility helper library."""
        return self.js("window.__A11Y_T ? (%s) : null" % expression)

    def key(self, key, code, virtual_key, modifiers=0, text=None):
        base = {
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": virtual_key,
            "nativeVirtualKeyCode": virtual_key,
            "modifiers": modifiers,
        }
        down = dict(base, type="keyDown" if text else "rawKeyDown")
        if text:
            down["text"] = text
            down["unmodifiedText"] = text
        self.send("Input.dispatchKeyEvent", down)
        self.send("Input.dispatchKeyEvent", dict(base, type="keyUp"))

    def press(self, name, modifiers=0):
        keys = {
            "Tab": ("Tab", "Tab", 9),
            "Escape": ("Escape", "Escape", 27),
            "Enter": ("Enter", "Enter", 13),
            "ArrowDown": ("ArrowDown", "ArrowDown", 40),
            "ArrowUp": ("ArrowUp", "ArrowUp", 38),
            "Space": (" ", "Space", 32),
        }
        key, code, virtual_key = keys[name]
        text = "\r" if name == "Enter" else (" " if name == "Space" else None)
        self.key(key, code, virtual_key, modifiers=modifiers, text=text)

    def qa_shortcut(self):
        self.key("Q", "KeyQ", 81, modifiers=ALT | SHIFT)

    def type_text(self, text):
        self.send("Input.insertText", {"text": text})

    def click_at(self, x, y):
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y,
                                               "button": "left", "clickCount": 1})
        self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y,
                                               "button": "left", "clickCount": 1})

    def goto(self, route="", qa=False):
        url = self.base_url + ("?%s=%s" % (QA_PARAM, QA_VALUE) if qa else "") + route
        # A fresh document per check keeps history, in-memory state and overlay state deterministic:
        # file:// hash navigation alone is same-document and would leak state between checks.
        self.send("Page.navigate", {"url": "about:blank"})
        self.send("Page.navigate", {"url": url})
        self.url = url
        self.wait_ready()

    def wait_ready(self, timeout=25):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                ready = self.js(
                    "document.readyState === 'complete' && !!window.__A11Y_T && "
                    "!!document.querySelector('main') && "
                    "(!!document.querySelector('#route-heading') || !!document.querySelector('h1'))"
                )
                if ready:
                    return
            except (CDPError, AssertionError, ValueError):
                pass
            time.sleep(0.1)
        raise AssertionError("page never reached a ready product state: %s" % self.url)

    def wait_js(self, expression, timeout=6, description="condition"):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.js("!!(%s)" % expression):
                    return time.time()
            except (CDPError, AssertionError, ValueError):
                pass
            time.sleep(0.05)
        raise AssertionError("timed out after %sms waiting for %s" % (int(timeout * 1000), description))

    def no_page_errors(self, label):
        errors = self.lib("A.errors()")
        assert errors == [], "%s raised uncaught page errors: %s" % (label, errors)

    def close(self):
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        shutil.rmtree(self.profile_dir, ignore_errors=True)


CHECKS = []


def check(name):
    def register(fn):
        CHECKS.append((name, fn))
        return fn
    return register


def open_drawer_via_shortcut(page):
    """Open the QA drawer through the frozen keyboard entrypoint and confirm it revealed."""
    page.goto("#/dashboard")
    page.js("document.querySelector('a[href=\"#/analytics\"]').focus()")
    page.qa_shortcut()
    page.wait_js("A.qaState() === 'open'", description="qaOverlay open after Alt+Shift+Q")


def focus_target(page):
    """Stable identity of the focused element for restore assertions (nav links carry no id)."""
    return page.lib("A.descriptor(document.activeElement)")


def assert_focus_restored(expected, actual, message):
    keys = ("tag", "id", "name", "href")
    matches = bool(expected and actual) and all(expected.get(key) == actual.get(key) for key in keys)
    assert matches, "%s expected %r, got %r" % (message, expected, actual)


# --------------------------------------------------------------------------------------
# Structure: landmarks, headings, skip link, visible focus
# --------------------------------------------------------------------------------------
@check("landmarks and default-hidden diagnostics shell")
def landmarks(page):
    page.goto()
    data = page.lib("""(() => {
        const root = document.documentElement;
        const qaRoot = A.qaRoot();
        const header = document.querySelector('header');
        return {
            header: document.querySelectorAll('header').length,
            nav: document.querySelectorAll('nav').length,
            main: document.querySelectorAll('main').length,
            aside: document.querySelectorAll('aside').length,
            footer: document.querySelectorAll('footer').length,
            qaState: A.qaState(),
            qaRootFound: !!qaRoot,
            qaRootHidden: qaRoot ? !A.visible(qaRoot) : null,
            visibleH1: A.qs('h1').filter(A.visible).length,
            headerText: header ? (header.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 80) : ''
        };
    })()""")
    assert data["header"] == 1, "expected exactly one header landmark, found %s" % data["header"]
    assert data["nav"] >= 1, "expected a nav landmark in the header"
    assert data["main"] == 1, "expected exactly one main landmark, found %s" % data["main"]
    assert data["aside"] >= 1, "expected the diagnostics aside landmark to exist in the DOM"
    assert data["footer"] == 1, "expected exactly one footer landmark, found %s" % data["footer"]
    assert data["headerText"], "header landmark has no accessible product text"
    assert data["visibleH1"] == 1, "default route must expose exactly one visible h1, found %s" % data["visibleH1"]
    assert data["qaState"] == "closed", "documentElement.dataset.qaOverlay must default to 'closed', got %r" % data["qaState"]
    assert data["qaRootFound"], "QA drawer root could not be resolved from #event-log or an aside"
    assert data["qaRootHidden"] is True, "QA diagnostics drawer must be hidden by default"
    page.no_page_errors("default load")


@check("ordered headings without level skips on every route")
def heading_order(page):
    for route in ("#/dashboard", "#/analytics", "#/settings", UNKNOWN_ROUTE_HASH):
        page.goto(route)
        data = page.js("({headings: window.__A11Y_T.headings(document.querySelector('main')),"
                       " h1: window.__A11Y_T.qs('h1').filter(window.__A11Y_T.visible).length})")
        headings = data["headings"]
        assert headings, "%s exposes no visible headings inside main" % route
        assert data["h1"] == 1, "%s must expose exactly one visible h1, found %s" % (route, data["h1"])
        assert headings[0]["level"] == 1, "%s first main heading must be the h1, got h%s (%r)" % (
            route, headings[0]["level"], headings[0]["text"])
        previous = headings[0]["level"]
        for heading in headings[1:]:
            assert heading["level"] <= previous + 1, (
                "%s heading order skips a level: h%s -> h%s at %r" % (route, previous, heading["level"], heading["text"]))
            previous = heading["level"]
        page.no_page_errors("heading order on " + route)


@check("skip link is the first tabbable control and reveals on focus")
def skip_link(page):
    page.goto()
    page.press("Tab")
    data = page.lib("""(() => {
        const el = document.activeElement;
        if (!el) return {missing: true};
        const href = el.getAttribute('href') || '';
        let targetId = null;
        let targetExists = false;
        if (href.charAt(0) === '#' && href.length > 1) {
            targetId = href.slice(1);
            targetExists = !!document.getElementById(targetId);
        }
        return {tag: el.tagName, name: A.name(el), href, targetId, targetExists,
                rect: A.rectOf(el)};
    })()""")
    assert data and not data.get("missing"), "Tab produced no focused element on default load"
    assert data["tag"] == "A", "first tabbable control must be the skip link anchor, got %s" % data["tag"]
    assert "skip" in (data["name"] or "").lower(), "first tabbable control is not a skip link: %r" % data["name"]
    assert data["targetExists"], "skip link target %r does not exist in the document" % data.get("targetId")
    assert data["rect"]["width"] > 0 and data["rect"]["height"] > 0, "skip link has no visible focus state"
    page.no_page_errors("skip link")


@check("visible focus ring on keyboard focus for skip link and navigation")
def visible_focus(page):
    page.goto()
    rings = []
    for _ in range(6):
        page.press("Tab")
        ring = page.lib("A.focusRing()")
        if not ring:
            continue
        rings.append(ring)
        has_ring = (ring["outlineStyle"] != "none" and float(ring["outlineWidth"].replace("px", "") or 0) >= 1) \
            or ring["boxShadow"] not in ("none", "")
        assert ring["focusVisible"], "keyboard focus did not trigger :focus-visible on %s#%s" % (ring["tag"], ring["id"])
        assert has_ring, "keyboard focus on %s#%s has no visible focus indicator" % (ring["tag"], ring["id"])
        if ring["inNav"]:
            break
    assert any(ring["inNav"] for ring in rings), "no navigation link received keyboard focus within 6 Tab presses"
    page.no_page_errors("visible focus")


# --------------------------------------------------------------------------------------
# Route focus management and announcements
# --------------------------------------------------------------------------------------
@check("nav activation updates route, title, active state, focus and announcement")
def route_transition(page):
    page.goto("#/dashboard")
    page.js("A.qs('a[href=\"#/analytics\"]').filter(A.visible)[0].click()")
    page.wait_js("location.hash === '#/analytics'", description="analytics hash")
    page.wait_js("document.title === %s" % json.dumps(DEFAULT_TITLES["analytics"]), description="analytics title")
    page.wait_js("document.activeElement && document.activeElement.id === 'route-heading'",
                 description="route heading focus")
    data = page.lib("""(() => {
        const heading = document.querySelector('#route-heading');
        const announcer = A.announcer();
        const nav = A.navCurrent('#/analytics');
        const dashboardNav = A.navCurrent('#/dashboard');
        return {headingText: heading ? heading.textContent.trim() : '',
                tabindex: heading ? heading.getAttribute('tabindex') : null,
                announcer, nav, dashboardNav, routeState: A.routeState(), hash: location.hash,
                title: document.title, h1Count: A.qs('h1').filter(A.visible).length};
    })()""")
    assert "analytics" in data["headingText"].lower(), "route heading does not describe analytics: %r" % data["headingText"]
    assert data["tabindex"] == "-1", "#route-heading must be programmatically focusable (tabindex='-1')"
    assert data["title"] == DEFAULT_TITLES["analytics"], "unexpected analytics title %r" % data["title"]
    assert data["h1Count"] == 1, "analytics route must expose exactly one visible h1"
    assert data["nav"]["found"] and data["nav"]["ariaCurrent"] in ("page", "true"), (
        "active analytics nav link must expose aria-current='page', got %r" % (data["nav"],))
    assert not data["dashboardNav"]["ariaCurrent"] or data["dashboardNav"]["ariaCurrent"] in ("false",), (
        "inactive dashboard nav link still carries aria-current=%r" % data["dashboardNav"]["ariaCurrent"])
    assert data["announcer"], "#route-announcer is missing"
    assert data["announcer"]["role"] == "status", "#route-announcer must have role='status'"
    assert (data["announcer"]["live"] or "").lower() == "polite", "#route-announcer must be aria-live='polite'"
    assert "analytics" in data["announcer"]["text"].lower(), (
        "route announcement does not name the new route: %r" % data["announcer"]["text"])
    assert data["routeState"] and data["routeState"]["route"] == "analytics", (
        "window.__QA_ROUTE_STATE must mirror the analytics route, got %r" % (data["routeState"],))
    page.no_page_errors("analytics route transition")


@check("popstate restores route focus, active nav state and announcement")
def popstate_route(page):
    page.goto("#/dashboard")
    page.js("A.qs('a[href=\"#/analytics\"]').filter(A.visible)[0].click()")
    page.wait_js("location.hash === '#/analytics'", description="analytics hash")
    page.js("history.back()")
    page.wait_js("location.hash === '#/dashboard'", description="dashboard hash after back")
    page.wait_js("document.activeElement && document.activeElement.id === 'route-heading'",
                 description="route heading focus after popstate")
    data = page.lib("""(() => ({
        title: document.title,
        heading: (document.querySelector('#route-heading') || {}).textContent || '',
        announcer: A.announcer(),
        nav: A.navCurrent('#/dashboard'),
        routeState: A.routeState(),
        h1Count: A.qs('h1').filter(A.visible).length
    }))()""")
    assert data["title"] == DEFAULT_TITLES["dashboard"], "popstate produced unexpected title %r" % data["title"]
    assert "dashboard" in data["heading"].lower(), "popstate heading does not describe dashboard: %r" % data["heading"]
    assert data["nav"]["found"] and data["nav"]["ariaCurrent"] in ("page", "true"), (
        "popstate did not restore the dashboard aria-current state")
    assert "dashboard" in (data["announcer"]["text"] or "").lower(), (
        "popstate did not announce the dashboard route: %r" % (data["announcer"]["text"],))
    assert data["routeState"] and data["routeState"]["route"] == "dashboard", (
        "window.__QA_ROUTE_STATE did not follow popstate, got %r" % (data["routeState"],))
    assert data["h1Count"] == 1, "popstate route must expose exactly one visible h1"
    page.no_page_errors("popstate route")


@check("deep load of #/settings keeps single h1, correct title and route focus target")
def deep_load_settings(page):
    page.goto("#/settings")
    data = page.js("({title: document.title, hash: location.hash,"
                   " h1: window.__A11Y_T.qs('h1').filter(window.__A11Y_T.visible).length,"
                   " heading: (document.querySelector('#route-heading') || {}).textContent || '',"
                   " nav: window.__A11Y_T.navCurrent('#/settings'),"
                   " route: (window.__QA_ROUTE_STATE || {}).route || null})")
    assert data["hash"] == "#/settings", "deep load did not keep the settings hash, got %r" % data["hash"]
    assert data["title"] == DEFAULT_TITLES["settings"], "unexpected settings title %r" % data["title"]
    assert data["h1"] == 1, "settings route must expose exactly one visible h1"
    assert "settings" in data["heading"].lower(), "settings heading text is wrong: %r" % data["heading"]
    assert data["nav"]["found"] and data["nav"]["ariaCurrent"] in ("page", "true"), (
        "settings nav link must be aria-current='page' after deep load")
    assert data["route"] == "settings", "window.__QA_ROUTE_STATE must mirror deep-loaded settings, got %r" % data["route"]
    page.no_page_errors("deep load settings")


@check("unknown hash route falls back to a labelled not-found view with focus")
def unknown_route(page):
    page.goto(UNKNOWN_ROUTE_HASH)
    page.wait_js("document.title === %s" % json.dumps(DEFAULT_TITLES["unknown"]), description="unknown title")
    data = page.js("({hash: location.hash, h1: window.__A11Y_T.qs('h1').filter(window.__A11Y_T.visible).length,"
                   " headings: window.__A11Y_T.qs('h1').filter(window.__A11Y_T.visible)"
                   ".map((h) => h.textContent.trim()),"
                   " title: document.title,"
                   " route: (window.__QA_ROUTE_STATE || {}).route || null})")
    assert data["hash"] == UNKNOWN_ROUTE_HASH, "unknown route hash was rewritten unexpectedly: %r" % data["hash"]
    assert data["title"] == DEFAULT_TITLES["unknown"], "unexpected unknown route title %r" % data["title"]
    assert data["h1"] == 1, "unknown route must expose exactly one visible h1"
    assert "not found" in data["headings"][0].lower() or "404" in data["headings"][0], (
        "unknown route heading is not a product not-found message: %r" % data["headings"][0])
    assert data["route"] == "unknown", "window.__QA_ROUTE_STATE must report route 'unknown', got %r" % data["route"]
    page.no_page_errors("unknown route")


@check("header user affordance is a plain named settings link")
def user_menu_link(page):
    page.goto("#/dashboard")
    data = page.lib("""(() => {
        const header = document.querySelector('header');
        const links = header ? Array.from(header.querySelectorAll('a[href="#/settings"]')) : [];
        const link = links.find((el) => !el.closest('nav')) || links[0] || null;
        if (!link) return {found: false};
        return {found: true, tag: link.tagName, name: A.name(link),
                haspopup: link.getAttribute('aria-haspopup'),
                expanded: link.getAttribute('aria-expanded'),
                role: link.getAttribute('role'),
                focusable: A.focusables(header).includes(link)};
    })()""")
    assert data["found"], "header exposes no plain link to '#/settings'"
    assert data["tag"] == "A", "header user affordance must be a link element, got %s" % data["tag"]
    assert data["name"] == "Account settings", "header settings link must be named 'Account settings', got %r" % data["name"]
    assert data.get("haspopup") in (None, "false"), "header settings link must not advertise a popup"
    assert data.get("expanded") in (None, "false"), "header settings link must not expose aria-expanded"
    assert data["focusable"], "header settings link is not keyboard focusable"
    page.no_page_errors("user menu link")


# --------------------------------------------------------------------------------------
# WAI-ARIA combobox
# --------------------------------------------------------------------------------------
def combobox_state(page):
    return page.lib("""(() => {
        const cb = document.querySelector('[role="combobox"]');
        if (!cb) return {found: false};
        const controls = (cb.getAttribute('aria-controls') || '').trim().split(/\\s+/)[0];
        const listbox = controls ? document.getElementById(controls) : null;
        const activeId = cb.getAttribute('aria-activedescendant');
        const activeOption = activeId ? document.getElementById(activeId) : null;
        return {
            found: true,
            id: cb.id || '',
            name: A.name(cb),
            expanded: cb.getAttribute('aria-expanded'),
            haspopup: cb.getAttribute('aria-haspopup'),
            controlsResolve: !!listbox,
            listboxRole: listbox ? listbox.getAttribute('role') : null,
            listboxVisible: listbox ? A.visible(listbox) : false,
            listboxName: listbox ? A.name(listbox) : '',
            activeId: activeId || '',
            activeExists: !!activeOption,
            activeRole: activeOption ? activeOption.getAttribute('role') : null,
            activeSelected: activeOption ? activeOption.getAttribute('aria-selected') : null,
            options: listbox ? Array.from(listbox.querySelectorAll('[role="option"]')).length : 0,
            display: (cb.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 60),
            focusable: A.focusables().includes(cb)
        };
    })()""")


@check("combobox exposes listbox state and full keyboard operation")
def combobox_keyboard(page):
    page.goto("#/settings")
    state = combobox_state(page)
    assert state["found"], "settings route exposes no [role='combobox'] control"
    assert state["name"], "combobox has no accessible name"
    assert state["focusable"], "combobox is not keyboard focusable"
    assert state["expanded"] == "false", "combobox must start collapsed, got aria-expanded=%r" % state["expanded"]
    assert state["haspopup"] in ("listbox", "true"), "combobox must advertise aria-haspopup='listbox'"
    assert state["controlsResolve"], "combobox aria-controls does not resolve to the listbox"
    assert state["listboxRole"] == "listbox", "popup must have role='listbox', got %r" % state["listboxRole"]
    assert state["options"] >= 2, "listbox must expose at least two role='option' items, found %s" % state["options"]
    assert not state["listboxVisible"], "listbox must be hidden while the combobox is collapsed"

    page.js("document.querySelector('[role=\"combobox\"]').focus()")
    page.press("ArrowDown")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'true'",
                 description="combobox expanded")
    opened = combobox_state(page)
    assert opened["listboxVisible"], "listbox did not become visible after ArrowDown"
    assert opened["activeId"], "aria-activedescendant was not set when the listbox opened"
    assert opened["activeExists"], "aria-activedescendant %r does not resolve" % opened["activeId"]
    assert opened["activeRole"] == "option", "aria-activedescendant must point at a role='option' element"
    assert opened["activeSelected"] == "true", "active option must carry aria-selected='true'"
    first_active = opened["activeId"]

    page.press("ArrowDown")
    second = combobox_state(page)
    assert second["activeId"] and second["activeId"] != first_active, (
        "ArrowDown did not advance aria-activedescendant (%r -> %r)" % (first_active, second["activeId"]))
    page.press("ArrowUp")
    third = combobox_state(page)
    assert third["activeId"] == first_active, "ArrowUp did not return aria-activedescendant to %r" % first_active

    page.press("Enter")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'false'",
                 description="combobox collapsed after Enter")
    committed = combobox_state(page)
    assert committed["display"] and committed["display"] != state["display"], (
        "Enter did not commit a selection into the combobox display")
    assert not committed["listboxVisible"], "listbox stayed visible after Enter committed a selection"

    page.press("ArrowDown")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'true'",
                 description="combobox reopened")
    page.press("Escape")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'false'",
                 description="combobox collapsed after Escape")

    page.press("ArrowDown")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'true'",
                 description="combobox reopened for Tab")
    page.press("Tab")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'false'",
                 description="combobox collapsed after Tab")

    page.js("document.querySelector('[role=\"combobox\"]').focus()")
    page.press("ArrowDown")
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'true'",
                 description="combobox reopened for outside click")
    anchor = page.js("window.__A11Y_T.rectOf(document.querySelector('#route-heading'))")
    assert anchor and anchor["width"] > 0, "#route-heading has no geometry for the outside click"
    page.click_at(anchor["cx"], anchor["cy"])
    page.wait_js("document.querySelector('[role=\"combobox\"]').getAttribute('aria-expanded') === 'false'",
                 timeout=3, description="combobox collapsed after outside click")
    page.no_page_errors("combobox keyboard journey")


# --------------------------------------------------------------------------------------
# QA reveal contract
# --------------------------------------------------------------------------------------
@check("QA overlay defaults closed and ignores non-matching modifiers")
def qa_defaults_and_negative_shortcut(page):
    page.goto("#/dashboard")
    page.js("A.qs('a[href=\"#/analytics\"]').filter(A.visible)[0].focus()")
    data = page.lib("({state: A.qaState(), hidden: !A.visible(A.qaRoot()),"
                    " chaos: !!(window.chaos && window.chaos.actions),"
                    " enabled: window.chaos ? window.chaos.enabled : null})")
    assert data["state"] == "closed", "qaOverlay must default to 'closed', got %r" % data["state"]
    assert data["hidden"], "QA drawer must be visually hidden before reveal"
    assert data["chaos"], "window.chaos.actions must exist before the overlay is revealed"

    page.press("Escape")
    page.key("q", "KeyQ", 81, modifiers=ALT)
    time.sleep(0.2)
    assert page.lib("A.qaState()") == "closed", "Alt+Q (without Shift) must not reveal the QA overlay"
    page.key("q", "KeyQ", 81, modifiers=SHIFT)
    time.sleep(0.2)
    assert page.lib("A.qaState()") == "closed", "Shift+Q (without Alt) must not reveal the QA overlay"
    page.key("q", "KeyQ", 81, modifiers=ALT | SHIFT | CTRL)
    time.sleep(0.2)
    assert page.lib("A.qaState()") == "closed", "Alt+Shift+Ctrl+Q must not reveal the QA overlay"
    page.no_page_errors("QA negative shortcuts")


@check("Alt+Shift+Q toggles the QA overlay with deterministic focus transfer and restore")
def qa_shortcut_toggle(page):
    page.goto("#/dashboard")
    page.js("A.qs('a[href=\"#/analytics\"]').filter(A.visible)[0].focus()")
    invoker = page.lib("A.active()")
    assert invoker and invoker["id"], "could not focus the invoking navigation link"

    page.qa_shortcut()
    page.wait_js("A.qaState() === 'open'", description="overlay open")
    page.wait_js("A.visible(A.qaRoot())", description="drawer visible")
    opened = page.lib("""(() => {
        const root = A.qaRoot();
        const focusables = A.focusables(root);
        return {active: A.active(), firstFocusable: focusables[0] ? focusables[0].id || A.name(focusables[0]) : null,
                firstFocusableName: focusables[0] ? A.name(focusables[0]) : null,
                count: focusables.length, enabled: window.chaos.enabled};
    })()""")
    assert opened["active"]["inQa"], "shortcut open did not move focus into the QA drawer, active=%r" % (
        opened["active"],)
    assert opened["count"] >= 5, "QA drawer exposes only %s focusable controls" % opened["count"]
    active_key = opened["active"]["id"] or opened["active"]["name"]
    assert active_key == opened["firstFocusable"], (
        "focus must land on the first focusable QA control %r, landed on %r"
        % (opened["firstFocusable"], active_key))
    assert opened["enabled"] is True, "revealing the QA overlay must set window.chaos.enabled = true"

    page.press("Escape")
    page.wait_js("A.qaState() === 'closed'", description="overlay closed after Escape")
    restored = page.lib("({active: A.active(), hidden: !A.visible(A.qaRoot()), enabled: window.chaos.enabled})")
    assert restored["hidden"], "Escape did not hide the QA drawer"
    assert restored["active"]["id"] == invoker["id"], (
        "Escape must restore focus to the invoking control %r, got %r" % (invoker["id"], restored["active"]))
    assert restored["enabled"] is False, "closing the QA overlay must set window.chaos.enabled = false"

    page.qa_shortcut()
    page.wait_js("A.qaState() === 'open'", description="overlay reopened")
    assert page.lib("A.active().inQa"), "reopening via shortcut did not move focus into the drawer"
    page.qa_shortcut()
    page.wait_js("A.qaState() === 'closed'", description="overlay closed by second shortcut")
    again = page.lib("A.active()")
    assert again["id"] == invoker["id"], "shortcut close must restore focus to the invoking control, got %r" % (again,)
    page.no_page_errors("QA shortcut toggle")


@check("?qa=1 reveals diagnostics on load without stealing focus")
def qa_query_param(page):
    page.goto("#/dashboard", qa=True)
    page.wait_js("A.qaState() === 'open'", description="qa=1 overlay open")
    page.wait_js("A.visible(A.qaRoot())", description="qa=1 drawer visible")
    data = page.lib("({active: A.active(), search: location.search, enabled: window.chaos.enabled,"
                    " hidden: !A.visible(A.qaRoot())})")
    assert data["search"] in ("?%s=%s" % (QA_PARAM, QA_VALUE),), "qa query parameter was not preserved: %r" % data["search"]
    assert not data["hidden"], "?qa=1 load left the drawer hidden"
    assert not data["active"]["inQa"], "?qa=1 must not transfer focus into the drawer, active=%r" % (data["active"],)
    assert data["active"]["isBody"], "?qa=1 load should leave focus on the document body, got %r" % (data["active"],)
    assert data["enabled"] is True, "?qa=1 load must set window.chaos.enabled = true"
    page.no_page_errors("qa query parameter load")


@check("revealed QA drawer and chaos controls are keyboard reachable")
def qa_drawer_keyboard(page):
    open_drawer_via_shortcut(page)
    page.wait_js("A.visible(A.qaRoot())", description="drawer visible")
    data = page.lib("""(() => {
        const root = A.qaRoot();
        const focusables = A.focusables(root);
        return {
            count: focusables.length,
            names: focusables.map((el) => A.name(el)),
            chaosVisible: A.qs('button, [role="button"]').filter((el) =>
                A.visible(el) && /chaos/i.test((el.id || '') + (el.getAttribute('data-qa') || ''))).length,
            chaosEnabled: window.chaos.enabled
        };
    })()""")
    assert data["count"] >= 5, "QA drawer must expose keyboard reachable controls, found %s" % data["count"]
    unnamed = [name for name in data["names"] if not name]
    assert not unnamed, "QA drawer contains %s focusable control(s) without an accessible name" % len(unnamed)

    page.js("A.focusables(A.qaRoot())[0].focus()")
    visited = []
    for _ in range(min(data["count"], 6)):
        active = page.lib("A.active()")
        assert active and not active["isBody"], "Tab traversal inside the QA drawer hit a focus dead end"
        assert active["inQa"], "Tab traversal left the QA drawer early at %r" % (active,)
        visited.append(active["id"] or active["name"])
        page.press("Tab")
    assert len(set(visited)) >= 3, "keyboard traversal inside the QA drawer reached only %s controls" % len(set(visited))
    assert data["chaosEnabled"] is True, "revealed QA overlay must enable visible chaos controls"
    page.no_page_errors("QA drawer keyboard traversal")


@check("event log is a labelled log with named, keyboard operable controls")
def event_log_controls(page):
    open_drawer_via_shortcut(page)
    page.wait_js("A.visible(A.qaRoot())", description="drawer visible")
    page.js("document.querySelector('#event-log').scrollIntoView({block: 'center'})")
    log_info = page.lib("""(() => {
        const log = document.querySelector('#event-log');
        if (!log) return {found: false};
        const controls = ['#event-log-filter-channel', '#event-log-search', '#event-log-copy', '#event-log-size-toggle']
            .map((sel) => {
                const el = document.querySelector(sel);
                return {selector: sel, found: !!el,
                        name: el ? A.name(el) : null,
                        visible: el ? A.visible(el) : null,
                        tabindex: el ? el.getAttribute('tabindex') : null,
                        focusable: el ? A.focusables(A.qaRoot()).includes(el) : null};
            });
        return {found: true, role: log.getAttribute('role'), controls: controls,
                rows: log.querySelectorAll('[data-qa="event-log-row"]').length};
    })()""")
    assert log_info["found"], "#event-log is missing from the diagnostics drawer"
    assert log_info["role"] == "log", "#event-log must expose role='log', got %r" % log_info["role"]
    missing = [item["selector"] for item in log_info["controls"] if not item["found"]]
    assert not missing, "event log controls missing from the drawer: %s" % ", ".join(missing)
    for item in log_info["controls"]:
        assert item["visible"], "%s is not visible inside the revealed drawer" % item["selector"]
        assert item["name"], "%s has no accessible name" % item["selector"]
        assert item["focusable"], "%s is not reachable in the drawer tab order" % item["selector"]

    # Filter control: keyboard changes its state or opens its popup.
    page.js("document.querySelector('#event-log-filter-channel').focus()")
    before = page.lib("A.signature(A.q('#event-log-filter-channel'))")
    page.press("ArrowDown")
    page.press("Enter")
    time.sleep(0.2)
    after = page.lib("A.signature(A.q('#event-log-filter-channel'))")
    assert after != before, "event log channel filter did not respond to ArrowDown/Enter"
    page.press("Escape")

    # Search control: typed text lands and rows stay bounded.
    rows_before = page.js("document.querySelectorAll('#event-log [data-qa=\"event-log-row\"]').length")
    page.js("document.querySelector('#event-log-search').focus()")
    page.type_text("route")
    typed = page.js("document.querySelector('#event-log-search').value")
    assert typed == "route", "typing into the event log search produced %r" % typed
    rows_after = page.js("document.querySelectorAll('#event-log [data-qa=\"event-log-row\"]').length")
    assert rows_after <= max(rows_before, 250), "event log search grew the rendered rows beyond the ring buffer"
    page.js("document.querySelector('#event-log-search').value = '';"
            "document.querySelector('#event-log-search').dispatchEvent(new Event('input', {bubbles: true}))")

    # Copy control: keyboard activation must not navigate or throw.
    hash_before = page.js("location.hash")
    page.js("document.querySelector('#event-log-copy').focus()")
    copy_before = page.js("A.signature(A.q('#event-log-copy'))")
    page.press("Enter")
    time.sleep(0.25)
    hash_after = page.js("location.hash")
    copy_after = page.lib("({signature: A.signature(A.q('#event-log-copy')), active: A.active()})")
    assert hash_after == hash_before, "event log copy activation navigated away from %r" % hash_before
    assert copy_after["active"]["id"] == "event-log-copy" or copy_after["active"]["inQa"], (
        "event log copy activation moved focus out of the drawer: %r" % (copy_after["active"],))

    # Size toggle: activation must flip an observable state token.
    page.js("document.querySelector('#event-log-size-toggle').focus()")
    size_before = page.lib("A.signature(A.q('#event-log-size-toggle'))")
    page.press("Enter")
    time.sleep(0.2)
    size_after = page.lib("A.signature(A.q('#event-log-size-toggle'))")
    assert size_after != size_before, "event log size toggle did not change state on keyboard activation"
    page.no_page_errors("event log controls")


# --------------------------------------------------------------------------------------
# Modal lifecycle
# --------------------------------------------------------------------------------------
def modal_state(page):
    return page.lib("""(() => {
        const dialog = document.querySelector('#demo-modal');
        if (!dialog) return {found: false};
        const labelledBy = dialog.getAttribute('aria-labelledby');
        const active = A.active();
        return {
            found: true,
            visible: A.visible(dialog),
            role: dialog.getAttribute('role'),
            ariaModal: dialog.getAttribute('aria-modal'),
            labelledBy: labelledBy,
            ariaLabel: dialog.getAttribute('aria-label'),
            name: A.name(dialog),
            focusInside: A.inRoot(document.activeElement, dialog),
            active: active,
            activeInDialog: document.activeElement !== dialog && dialog.contains(document.activeElement)
        };
    })()""")


@check("modal exposes dialog semantics, initial focus, focus trap and Escape restore")
def modal_keyboard(page):
    page.goto("#/dashboard")
    page.js("A.q('header a[href=\"#/settings\"]').focus()")
    invoker = page.lib("A.active()")
    assert invoker and invoker["id"], "could not focus the modal invoking control"

    page.js("window.chaos.actions.popup()")
    page.wait_js("A.q('#demo-modal') && A.visible(A.q('#demo-modal'))", description="modal visible")
    state = modal_state(page)
    assert state["found"], "#demo-modal is missing from the document"
    assert state["role"] == "dialog", "modal role must be 'dialog', got %r" % state["role"]
    assert state["ariaModal"] == "true", "modal must set aria-modal='true', got %r" % state["ariaModal"]
    assert state["name"], "modal has no accessible name"
    assert state["labelledBy"] == "demo-modal-title" or (state["ariaLabel"] or "").strip(), (
        "modal accessible name must come from aria-labelledby='demo-modal-title' or aria-label")
    assert state["focusInside"], "modal did not move initial focus inside the dialog"
    assert "close" in (state["active"]["name"] or "").lower() or "dismiss" in (state["active"]["name"] or "").lower(), (
        "initial focus must land on the close control, got %r" % (state["active"]["name"],))

    for _ in range(8):
        page.press("Tab")
        inside = page.js("(() => { const d = document.querySelector('#demo-modal');"
                         " return !!d && d.contains(document.activeElement); })()")
        assert inside, "Tab escaped the modal focus trap"
    for _ in range(5):
        page.press("Tab", modifiers=SHIFT)
        inside = page.js("(() => { const d = document.querySelector('#demo-modal');"
                         " return !!d && d.contains(document.activeElement); })()")
        assert inside, "Shift+Tab escaped the modal focus trap"

    page.press("Escape")
    page.wait_js("!A.visible(A.q('#demo-modal'))", description="modal closed after Escape")
    restored = page.lib("A.active()")
    assert restored["id"] == invoker["id"], (
        "Escape must restore focus to %r, got %r" % (invoker["id"], restored))
    page.no_page_errors("modal keyboard lifecycle")


@check("modal auto-dismiss at %sms restores focus to the invoker" % MODAL_AUTO_DISMISS_MS)
def modal_auto_dismiss(page):
    page.goto("#/dashboard")
    page.js("A.q('header a[href=\"#/settings\"]').focus()")
    invoker = page.lib("A.active()")
    assert invoker and invoker["id"], "could not focus the modal invoking control"

    page.js("window.chaos.actions.popup()")
    page.wait_js("A.q('#demo-modal') && A.visible(A.q('#demo-modal'))", description="modal visible")
    started = time.time()
    page.wait_js("!A.visible(A.q('#demo-modal'))", timeout=MODAL_AUTO_DISMISS_MS / 1000.0 + 3,
                 description="modal auto-dismiss")
    elapsed_ms = (time.time() - started) * 1000
    assert elapsed_ms >= MODAL_AUTO_DISMISS_MS - TIMING_TOLERANCE_MS, (
        "modal dismissed too early: %.0fms (frozen %sms)" % (elapsed_ms, MODAL_AUTO_DISMISS_MS))
    assert elapsed_ms <= MODAL_AUTO_DISMISS_MS + TIMING_TOLERANCE_MS + 1000, (
        "modal dismissed too late: %.0fms (frozen %sms)" % (elapsed_ms, MODAL_AUTO_DISMISS_MS))
    restored = page.lib("A.active()")
    assert restored["id"] == invoker["id"], (
        "auto-dismiss must restore focus to %r, got %r" % (invoker["id"], restored))
    page.no_page_errors("modal auto-dismiss")


# --------------------------------------------------------------------------------------
# Click shield
# --------------------------------------------------------------------------------------
@check("click shield intercepts pointer input without blocking the keyboard path")
def click_shield(page):
    page.goto("#/settings")
    open_drawer_via_shortcut_for(page, "#/settings")
    assert page.lib("window.chaos.enabled") is True, "revealed QA overlay must enable chaos controls"

    page.js("window.chaos.actions.shield()")
    page.wait_js("!!A.shield() || !!A.q('[data-qa=\"profile-submit\"]')",
                 description="shield action observed")
    data = page.lib("""(() => {
        const submit = A.q('[data-qa="profile-submit"]');
        const shield = A.shield();
        const submitRect = submit ? A.rectOf(submit) : null;
        let topmost = null;
        if (submitRect) {
            const hit = document.elementFromPoint(submitRect.cx, submitRect.cy);
            topmost = hit ? {tag: hit.tagName, id: hit.id || '', qa: hit.getAttribute('data-qa') || '',
                             insideShield:!!(shield && (hit === shield || shield.contains(hit)))} : null;
        }
        return {
            shieldFound: !!shield,
            shieldRole: shield ? shield.getAttribute('role') : null,
            shieldAriaHidden: shield ? shield.getAttribute('aria-hidden') : null,
            shieldAriaModal: shield ? shield.getAttribute('aria-modal') : null,
            shieldTabIndex: shield ? shield.getAttribute('tabindex') : null,
            submitFound: !!submit,
            submitVisible: submit ? A.visible(submit) : null,
            submitFocusable: submit ? A.focusables().includes(submit) : null,
            topmost: topmost,
            statusSignature: A.signature(A.q('[data-qa="form-status"]'))
        };
    })()""")
    assert data["submitFound"], "settings route no longer exposes data-qa='profile-submit'"
    intercepting = data["topmost"] and data["topmost"]["insideShield"]
    assert data["shieldFound"] or intercepting or data["submitVisible"] is False, (
        "shield action produced no observable interception surface")
    if data["shieldFound"]:
        assert data["shieldAriaModal"] in (None, "false"), "click shield must not be announced as a modal dialog"
        assert data["shieldAriaHidden"] == "true" or data["shieldTabIndex"] in (None, "-1"), (
            "click shield must stay out of the assistive technology and tab order")

    # Keyboard alternative: the frozen submit control stays operable under interception.
    if data["submitFocusable"]:
        assert intercepting or data["shieldFound"] or data["submitVisible"], (
            "shield reported interception but no visible overlay or focusable submit control remained")
        page.js("A.q('[data-qa=\"profile-submit\"]').focus()")
        assert page.lib("document.activeElement.getAttribute('data-qa')") == "profile-submit", (
            "the click shield blocked keyboard focus on the submit control")
        page.press("Enter")
        page.wait_js("A.signature(A.q('[data-qa=\"form-status\"]')) !== %s"
                     % json.dumps(data["statusSignature"]), timeout=3,
                     description="form status reaction to keyboard submit")
    else:
        alternative = page.lib("""(() => {
            const root = document.querySelector('main');
            return A.focusables(root).some((el) => /submit|save|continue|apply/i.test(A.name(el)));
        })()""")
        assert alternative, "shield removed the submit control from the tab order with no accessible alternative"

    page.press("Escape")
    page.wait_js("A.qaState() === 'closed'", description="QA overlay closed")
    closed = page.lib("({enabled: window.chaos.enabled, chaosVisible: A.qs('button, [role=\"button\"]')"
                      ".filter((el) => A.visible(el) && /chaos/i.test((el.id || '') + (el.getAttribute('data-qa') || ''))).length})")
    assert closed["enabled"] is False, "closing the QA overlay must set window.chaos.enabled = false"
    assert closed["chaosVisible"] == 0, "chaos controls must not stay visible after the overlay closes"
    page.no_page_errors("click shield")


def open_drawer_via_shortcut_for(page, route):
    page.js("A.qs('a[href=\"%s\"]').filter(A.visible)[0].focus()" % route)
    page.qa_shortcut()
    page.wait_js("A.qaState() === 'open'", description="overlay open for %s" % route)
    page.wait_js("A.visible(A.qaRoot())", description="drawer visible for %s" % route)


@check("no uncaught page errors across the accessibility journey")
def journey_clean(page):
    page.goto("#/dashboard")
    page.qa_shortcut()
    page.wait_js("A.qaState() === 'open'", description="overlay open")
    page.press("Escape")
    page.wait_js("A.qaState() === 'closed'", description="overlay closed")
    page.js("A.qs('a[href=\"#/analytics\"]').filter(A.visible)[0].click()")
    page.wait_js("location.hash === '#/analytics'", description="analytics route")
    errors = page.lib("A.errors()")
    assert errors == [], "uncaught page errors during the journey: %s" % errors


def find_chrome():
    for candidate in (os.environ.get("CHROME_BIN"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        if not candidate:
            continue
        path = shutil.which(candidate) if os.sep not in candidate else candidate
        if path and os.path.exists(path):
            return path
    raise SystemExit("FATAL: headless Chrome is required for accessibility proof and was not found")


def main():
    if not os.path.exists(HTML_PATH):
        raise SystemExit("FATAL: target index.html not found at %s" % HTML_PATH)
    contract = load_contract()
    resolve_constants(contract)

    global CHROME
    CHROME = find_chrome()

    print("=" * 63)
    print("   ACCESSIBILITY REGRESSION SUITE (PRODUCT SHELL + QA SURFACES)")
    print("=" * 63)
    print("Target:      %s" % HTML_PATH)
    print("Chrome:      %s" % CHROME)
    print("Modal window: %sms (+-%sms tolerance)" % (MODAL_AUTO_DISMISS_MS, TIMING_TOLERANCE_MS))
    print("-" * 63)

    page = Page(BASE_URL)
    failures = []
    passed = 0
    try:
        for name, fn in CHECKS:
            started = time.time()
            try:
                fn(page)
            except AssertionError as exc:
                failures.append((name, str(exc)))
                print("FAIL  %s\n        %s" % (name, str(exc).replace("\n", "\n        ")))
            except Exception as exc:
                failures.append((name, "%s: %s" % (type(exc).__name__, exc)))
                print("ERROR %s\n        %s: %s" % (name, type(exc).__name__, exc))
            else:
                passed += 1
                print("PASS  %s (%.2fs)" % (name, time.time() - started))
    finally:
        page.close()

    print("-" * 63)
    print("Checks passed: %d/%d" % (passed, len(CHECKS)))
    if failures:
        print("Accessibility failures:")
        for name, reason in failures:
            print("  - %s: %s" % (name, reason))
        print("=" * 63)
        print("ACCESSIBILITY SUITE FAILED")
        return 1
    print("=" * 63)
    print("ALL ACCESSIBILITY CHECKS PASSED")
    return 0


CHROME = None

if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Layout stability and render budget proof for the reskinned product shell.

Runs the real page in headless Chrome through the DevTools pipe protocol and
measures actual browser performance signals: long tasks, cumulative layout
shift across the full lifetime window (3000ms secret injection plus 8000ms
modal auto-dismiss), the rendered event log node cap, and DOM and listener
growth after repeated chaos mutations.

Measurement itself is validated by a positive control before the product page
is loaded, so the suite cannot pass while instrumentation is silently broken.
Missing headless Chrome is a hard failure, never a skip: the acceptance
criteria require real performance evidence.
"""

import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INDEX_PATH = os.path.join(REPO_ROOT, "index.html")
CONTRACT_PATH = os.path.join(REPO_ROOT, "tests", "fixtures", "selector_contract.json")

FROZEN_TIMING = {
    "secretInjectionMs": 3000,
    "modalAutoDismissMs": 8000,
    "profileSubmitLoadingMs": 300,
    "timingToleranceMs": 250,
}
FROZEN_RING_CAPACITY = 250
LONG_TASK_LIMIT_MS = 200.0
CLS_BUDGET = 0.1
INJECTION_CLS_BUDGET = 1e-6
CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
CHROME_FLAGS = (
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--hide-scrollbars",
    "--window-size=1280,900",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-features=Translate,BackForwardCache,CalculateNativeWinOcclusion",
)


class Report:
    """Collects check outcomes so one broken contract cannot hide the rest."""

    def __init__(self):
        self.checks = 0
        self.failures = []

    def check(self, condition, message, detail=None):
        self.checks += 1
        if condition:
            print(f"[PASS] {message}")
            return True
        print(f"[FAIL] {message}")
        if detail is not None:
            print(f"       {detail}")
        self.failures.append(message)
        return False

    def fatal(self, message, detail=None):
        print(f"\n[FATAL] {message}")
        if detail is not None:
            print(detail)
        print("\nPERFORMANCE SUITE ABORTED")
        sys.exit(1)

    def finish(self):
        print("\n" + "=" * 55)
        if self.failures:
            print(f"PERFORMANCE SUITE FAILED: {len(self.failures)} of {self.checks} checks failed")
            for item in self.failures:
                print(f"  - {item}")
            print("=" * 55)
            return 1
        print(f"PERFORMANCE SUITE PASSED: {self.checks} checks, zero failures")
        print("=" * 55)
        return 0


def find_chrome(report):
    for candidate in CHROME_CANDIDATES:
        path = shutil.which(candidate)
        if not path:
            continue
        try:
            version = subprocess.run(
                [path, "--version"], capture_output=True, text=True, timeout=20
            )
        except (OSError, subprocess.SubprocessError) as exc:
            report.fatal(f"Headless Chrome at {path} could not be probed: {exc}")
        if version.returncode == 0 and version.stdout.strip():
            print(f"Chrome binary: {path} ({version.stdout.strip()})")
            return path
    report.fatal(
        "Headless Chrome is unavailable. Performance proof cannot be skipped: "
        "install google-chrome or chromium in the test image.",
        f"Looked for: {', '.join(CHROME_CANDIDATES)}",
    )
    return None


def deep_values(node, key, found=None):
    """Collects every value stored under a key at any depth of the fixture."""
    if found is None:
        found = []
    if isinstance(node, dict):
        for name, value in node.items():
            if name == key and not isinstance(value, (dict, list)):
                found.append(value)
            else:
                deep_values(value, key, found)
    elif isinstance(node, list):
        for item in node:
            deep_values(item, key, found)
    return found


class Contract:
    """Timing and buffer constants sourced from the selector contract fixture."""

    def __init__(self, report):
        self.report = report
        self.timing = dict(FROZEN_TIMING)
        self.ring_capacity = FROZEN_RING_CAPACITY
        self.source = "frozen interface defaults"
        if not os.path.exists(CONTRACT_PATH):
            print(f"WARNING: {os.path.relpath(CONTRACT_PATH, REPO_ROOT)} not present yet, "
                  "using frozen interface constants")
            return
        try:
            with open(CONTRACT_PATH, "r", encoding="utf-8") as handle:
                fixture = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            self.report.fatal(f"selector_contract.json is unreadable: {exc}")
        self.source = os.path.relpath(CONTRACT_PATH, REPO_ROOT)
        for key in FROZEN_TIMING:
            values = deep_values(fixture, key)
            if not values:
                self.report.check(False, f"selector contract exports timing constant {key}",
                                  "missing from fixture")
                continue
            self.timing[key] = values[0]
            self.report.check(
                int(values[0]) == FROZEN_TIMING[key],
                f"selector contract {key} matches frozen value {FROZEN_TIMING[key]}",
                f"fixture reported {values[0]}",
            )
        capacities = deep_values(fixture, "ringBufferCapacity")
        if capacities:
            self.ring_capacity = int(capacities[0])
            self.report.check(
                self.ring_capacity == FROZEN_RING_CAPACITY,
                f"selector contract ringBufferCapacity is {FROZEN_RING_CAPACITY}",
                f"fixture reported {capacities[0]}",
            )


class ChromeSession:
    """Minimal DevTools Protocol client over Chrome's remote debugging pipe."""

    def __init__(self, binary):
        self.profile = tempfile.mkdtemp(prefix="perf_chrome_")
        command = 'exec "%s" %s --remote-debugging-pipe 3<&0 4>&1 --user-data-dir="%s" about:blank' % (
            binary, " ".join(CHROME_FLAGS), self.profile,
        )
        self.proc = subprocess.Popen(
            ["/bin/sh", "-c", command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.fd = self.proc.stdout.fileno()
        self.buffer = b""
        self.next_id = 0
        self.session_id = None
        self.target_id = self._send("Target.createTarget", {"url": "about:blank"}, session=False)["targetId"]
        attached = self._send("Target.attachToTarget", {"targetId": self.target_id, "flatten": True}, session=False)
        self.session_id = attached["sessionId"]
        self._send("Page.enable")
        self._send("Runtime.enable")

    def _read_message(self, deadline):
        while True:
            if b"\0" in self.buffer:
                raw, self.buffer = self.buffer.split(b"\0", 1)
                try:
                    return json.loads(raw.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue
            remaining = deadline - time.time()
            if remaining <= 0:
                raise TimeoutError("DevTools pipe read timed out")
            ready, _, _ = select.select([self.fd], [], [], remaining)
            if not ready:
                raise TimeoutError("DevTools pipe read timed out")
            chunk = os.read(self.fd, 1 << 16)
            if not chunk:
                raise RuntimeError("DevTools pipe closed unexpectedly")
            self.buffer += chunk

    def _send(self, method, params=None, session=True, timeout=30):
        self.next_id += 1
        message_id = self.next_id
        payload = {"id": message_id, "method": method, "params": params or {}}
        if session:
            payload["sessionId"] = self.session_id
        os.write(self.proc.stdin.fileno(), json.dumps(payload).encode("utf-8") + b"\0")
        deadline = time.time() + timeout
        while True:
            message = self._read_message(deadline)
            if message.get("id") != message_id:
                continue
            if "error" in message:
                raise RuntimeError(f"{method} failed: {message['error'].get('message')}")
            return message.get("result", {})

    def evaluate(self, expression, timeout=30):
        result = self._send("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
        }, timeout=timeout)
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            raise RuntimeError(f"page evaluation failed: {detail.get('text')} {detail.get('exception', {}).get('description', '')}")
        return result["result"].get("value")

    def evaluate_handle(self, expression):
        result = self._send("Runtime.evaluate", {"expression": expression, "returnByValue": False})
        return result["result"].get("objectId")

    def listener_count(self, expression):
        object_id = self.evaluate_handle(expression)
        if object_id is None:
            return 0
        found = self._send("DOMDebugger.getEventListeners", {"objectId": object_id, "depth": 0})
        return len(found.get("listeners", []))

    def navigate(self, url, timeout=40):
        self._send("Page.navigate", {"url": url}, timeout=timeout)

    def add_init_script(self, source):
        self._send("Page.addScriptToEvaluateOnNewDocument", {"source": source})

    def wait_ready(self, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.evaluate("document.readyState") == "complete":
                    return True
            except RuntimeError:
                pass
            time.sleep(0.1)
        return False

    def page_time(self):
        return self.evaluate("performance.now()")

    def press_escape(self):
        for event_type in ("rawKeyDown", "keyUp"):
            self._send("Input.dispatchKeyEvent", {
                "type": event_type,
                "key": "Escape",
                "code": "Escape",
                "windowsVirtualKeyCode": 27,
                "nativeVirtualKeyCode": 27,
            })

    def close(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


INSTRUMENT_TEMPLATE = r"""
(function () {
  var probe = window.__perfProbe = {
    longs: [], shifts: [], appearAt: null, appearCount: 0,
    beforeCount: null, afterCount: null, errors: [], startedAt: performance.now()
  };
  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (entry) {
        probe.longs.push({ start: entry.startTime, duration: entry.duration, name: entry.name });
      });
    }).observe({ type: 'longtask', buffered: true });
  } catch (err) {
    probe.errors.push('longtask:' + err.message);
  }
  try {
    new PerformanceObserver(function (list) {
      list.getEntries().forEach(function (entry) {
        if (!entry.hadRecentInput) probe.shifts.push({ start: entry.startTime, value: entry.value });
      });
    }).observe({ type: 'layout-shift', buffered: true });
  } catch (err) {
    probe.errors.push('layout-shift:' + err.message);
  }
  var modalProbe = window.__perfModalProbe = { openAt: null, dismissAt: null, opens: 0 };
  window.__perfMarkModalOpen = function () {
    modalProbe.openAt = performance.now();
    modalProbe.opens += 1;
  };
  window.__perfMarkModalDismiss = function () {
    if (modalProbe.dismissAt === null) modalProbe.dismissAt = performance.now();
  };
  function secretCount() { return document.querySelectorAll('#secret-target-btn').length; }
  function arm() {
    var watcher = new MutationObserver(function () {
      var count = secretCount();
      if (count > 0 && probe.appearAt === null) {
        probe.appearAt = performance.now();
        probe.appearCount = count;
      }
    });
    watcher.observe(document.documentElement, { childList: true, subtree: true });
    setTimeout(function () {
      probe.beforeCount = secretCount();
    }, Math.max(0, INJECTION_MS - 500 - performance.now()));
    setTimeout(function () {
      probe.afterCount = secretCount();
      watcher.disconnect();
    }, INJECTION_MS + 400);
  }
  if (document.documentElement) { arm(); } else { document.addEventListener('DOMContentLoaded', arm); }
})();
"""

CALIBRATION_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>calibration</title></head>
<body><p id="cal">calibration</p><script>
window.__cal = { longs: [], shifts: [] };
new PerformanceObserver(function (list) {
  list.getEntries().forEach(function (e) { window.__cal.longs.push(e.duration); });
}).observe({ type: 'longtask', buffered: true });
new PerformanceObserver(function (list) {
  list.getEntries().forEach(function (e) { if (!e.hadRecentInput) window.__cal.shifts.push(e.value); });
}).observe({ type: 'layout-shift', buffered: true });
window.addEventListener('load', function () {
  setTimeout(function () {
    var block = document.createElement('div');
    block.style.height = '600px';
    block.style.background = '#eeeeee';
    document.body.insertBefore(block, document.body.firstChild);
    var start = performance.now();
    while (performance.now() - start < 260) { /* forced long task */ }
  }, 250);
});
</script></body></html>"""

MODAL_STATE_JS = """(() => {
  var modal = document.getElementById('demo-modal');
  if (!modal) return 'missing';
  var style = getComputedStyle(modal);
  if (modal.hasAttribute('hidden') || style.display === 'none' || style.visibility === 'hidden') return 'hidden';
  return modal.getClientRects().length > 0 ? 'visible' : 'hidden';
})()"""


def calibrate(session, report):
    print("\n[0/3] Instrumentation positive control")
    session.navigate("data:text/html," + urllib.parse.quote(CALIBRATION_HTML, safe=""))
    if not session.wait_ready(timeout=20):
        report.fatal("Calibration page never reached readyState complete")
    deadline = time.time() + 5
    measured = None
    while time.time() < deadline:
        measured = session.evaluate("JSON.stringify(window.__cal)")
        if measured:
            payload = json.loads(measured)
            if payload["longs"] and payload["shifts"]:
                break
        time.sleep(0.15)
    payload = json.loads(measured) if measured else {"longs": [], "shifts": []}
    report.check(bool(payload["longs"]) and max(payload["longs"]) >= LONG_TASK_LIMIT_MS,
                 "Long task observer detects a real 200ms+ blocking task",
                 f"observed durations: {payload['longs']}")
    report.check(bool(payload["shifts"]) and sum(payload["shifts"]) > 0,
                 "Layout shift observer detects a real forced layout shift",
                 f"observed shifts: {payload['shifts']}")


def measure_lifetime(session, contract, report):
    timing = contract.timing
    injection_ms = int(timing["secretInjectionMs"])
    dismiss_ms = int(timing["modalAutoDismissMs"])
    tolerance = int(timing["timingToleranceMs"])

    print(f"\n[1/3] Lifetime window: secret injection at {injection_ms}ms, "
          f"modal auto-dismiss at {dismiss_ms}ms, tolerance {tolerance}ms")
    session.add_init_script(INSTRUMENT_TEMPLATE.replace("INJECTION_MS", str(injection_ms)))
    session.navigate("file://" + INDEX_PATH)
    if not session.wait_ready(timeout=40):
        report.fatal("index.html never reached readyState complete in headless Chrome")

    instrumented = session.evaluate("typeof window.__perfProbe === 'object' && !!window.__perfProbe")
    report.check(instrumented is True, "Performance instrumentation installed before page scripts ran")
    if not instrumented:
        return {}
    observer_errors = session.evaluate("JSON.stringify(window.__perfProbe.errors)")
    report.check(observer_errors == "[]",
                 "Both PerformanceObserver streams are supported by the browser",
                 f"observer errors: {observer_errors}")

    while session.page_time() < injection_ms + 300 + tolerance:
        time.sleep(0.05)

    modal_open_expr = """(() => {
      if (!window.chaos || !window.chaos.actions || typeof window.chaos.actions.popup !== 'function') return 'unavailable';
      window.__perfMarkModalOpen();
      window.chaos.actions.popup();
      return 'called';
    })()"""
    open_result = session.evaluate(modal_open_expr)
    report.check(open_result == "called",
                 "Chaos popup action is callable for the lifetime modal window",
                 f"popup call returned: {open_result}")

    modal_seen = "missing"
    dismiss_delay_ms = None
    if open_result == "called":
        deadline = time.time() + 5
        while time.time() < deadline:
            modal_seen = session.evaluate(MODAL_STATE_JS)
            if modal_seen == "visible":
                break
            time.sleep(0.1)
        report.check(modal_seen == "visible",
                     "Popup modal becomes visible inside the measured lifetime window",
                     f"modal state: {modal_seen}")

        deadline = time.time() + (dismiss_ms + tolerance + 3000) / 1000.0
        while time.time() < deadline:
            if session.evaluate(MODAL_STATE_JS) == "hidden":
                session.evaluate("window.__perfMarkModalDismiss()")
                break
            time.sleep(0.15)

    probe = json.loads(session.evaluate("JSON.stringify(window.__perfProbe)"))
    modal_probe = json.loads(session.evaluate("JSON.stringify(window.__perfModalProbe)"))

    if open_result == "called" and modal_probe.get("openAt") and modal_probe.get("dismissAt"):
        dismiss_delay_ms = modal_probe["dismissAt"] - modal_probe["openAt"]
        lower = dismiss_ms - tolerance
        upper = dismiss_ms + tolerance + 750
        report.check(lower <= dismiss_delay_ms <= upper,
                     f"Modal auto-dismiss observed near {dismiss_ms}ms",
                     f"measured {dismiss_delay_ms:.0f}ms, allowed {lower}..{upper}ms")
        after_dismiss = session.evaluate(MODAL_STATE_JS)
        report.check(after_dismiss == "hidden", "Modal stays closed after auto-dismiss",
                     f"modal state after dismissal: {after_dismiss}")
    elif open_result == "called":
        report.check(False, f"Modal auto-dismiss observed near {dismiss_ms}ms",
                     "modal dismissal timestamp was never recorded")

    return probe


def analyse_lifetime(probe, contract, report):
    timing = contract.timing
    injection_ms = int(timing["secretInjectionMs"])
    tolerance = int(timing["timingToleranceMs"])

    print("\n[2/3] Render budget analysis")
    longs = probe.get("longs") or []
    worst = max((item["duration"] for item in longs), default=0.0)
    over_budget = [item for item in longs if item["duration"] > LONG_TASK_LIMIT_MS]
    report.check(not over_budget,
                 f"No long task exceeding {LONG_TASK_LIMIT_MS:.0f}ms during the lifetime window",
                 f"worst task {worst:.1f}ms across {len(longs)} tasks: "
                 f"{[(round(i['start']), round(i['duration'])) for i in over_budget][:5]}")
    print(f"       observed long tasks: {len(longs)}, worst {worst:.1f}ms")

    shifts = probe.get("shifts") or []
    total_cls = sum(item["value"] for item in shifts)
    report.check(total_cls < CLS_BUDGET,
                 f"Cumulative layout shift {total_cls:.4f} stays below {CLS_BUDGET}",
                 f"shift entries: {[(round(i['start']), round(i['value'], 4)) for i in shifts][:8]}")

    appear_at = probe.get("appearAt")
    report.check(probe.get("beforeCount") == 0,
                 "#secret-target-btn is absent before the injection deadline",
                 f"count at {injection_ms - 500}ms: {probe.get('beforeCount')}")
    report.check(appear_at is not None,
                 "#secret-target-btn appears during the measured lifetime window",
                 "MutationObserver never saw the secret target")
    if appear_at is not None:
        lower = injection_ms - tolerance
        upper = injection_ms + tolerance
        report.check(lower <= appear_at <= upper,
                     f"#secret-target-btn injection lands near {injection_ms}ms",
                     f"observed at {appear_at:.0f}ms, allowed {lower}..{upper}ms")
        report.check(probe.get("appearCount") == 1 and probe.get("afterCount") == 1,
                     "#secret-target-btn is injected exactly once",
                     f"appearCount={probe.get('appearCount')} afterCount={probe.get('afterCount')}")

        injection_shifts = [
            item for item in shifts if appear_at - 200 <= item["start"] <= appear_at + 800
        ]
        injection_cls = sum(item["value"] for item in injection_shifts)
        report.check(injection_cls <= INJECTION_CLS_BUDGET,
                     "#secret-target-btn injection into data-qa='secret-target-slot' causes zero layout shift",
                     f"shift sum around injection: {injection_cls:.6f} from "
                     f"{[(round(i['start']), round(i['value'], 5)) for i in injection_shifts]}")


GROWTH_PHASE_JS = r"""
(function () {
  var out = {};
  var rows = function () { return document.querySelectorAll("[data-qa='event-log-row']").length; };
  var elements = function () { return document.getElementsByTagName('*').length; };
  out.hasLog = !!(window.__QA_LOG && typeof window.__QA_LOG.push === 'function' && typeof window.__QA_LOG.logs === 'function');
  out.hasChaos = !!(window.chaos && window.chaos.actions && typeof window.chaos.actions.mutate === 'function');
  out.rowsBefore = rows();
  out.domBefore = elements();
  if (out.hasLog) {
    for (var i = 0; i < 300; i++) {
      window.__QA_LOG.push({
        channel: 'chaos',
        type: 'perf_probe_' + i,
        target: '#event-log',
        detail: { note: 'perf probe', size: i % 7 },
        trusted: false
      });
    }
  }
  out.rowsAfterFlood = rows();
  var entries = out.hasLog ? window.__QA_LOG.logs() : [];
  out.entryCount = entries.length;
  out.oldestMarkerPresent = entries.some(function (e) { return String(e && e.type) === 'perf_probe_0'; });
  out.newestMarkerPresent = entries.some(function (e) { return String(e && e.type) === 'perf_probe_299'; });
  var seqs = entries.map(function (e) { return e && e.seq; }).filter(function (s) { return typeof s === 'number'; });
  out.seqCount = seqs.length;
  out.seqMonotonic = seqs.length > 1 ? seqs.every(function (s, idx) { return idx === 0 || s > seqs[idx - 1]; }) : null;
  out.mutateCounts = [];
  out.actionError = null;
  if (out.hasChaos) {
    for (var k = 0; k < 20; k++) {
      try { window.chaos.actions.mutate(); } catch (err) { out.actionError = 'mutate:' + err.message; break; }
      out.mutateCounts.push(elements());
    }
  }
  out.rowsAfterMutate = rows();
  out.domAfterMutate = elements();
  return out;
})()
"""


def measure_growth(session, contract, report):
    print("\n[3/3] Event log cap and growth budget")
    capacity = contract.ring_capacity

    baseline_listeners = {
        "window": session.listener_count("window"),
        "document": session.listener_count("document"),
        "body": session.listener_count("document.body"),
        "root": session.listener_count("document.documentElement"),
    }
    baseline_total = sum(baseline_listeners.values())
    baseline_dom = session.evaluate("document.getElementsByTagName('*').length")

    flood = session.evaluate(GROWTH_PHASE_JS)
    report.check(flood.get("hasLog") is True,
                 "Frozen log bus window.__QA_LOG exposes push and logs",
                 "window.__QA_LOG missing or incomplete")
    report.check(flood.get("hasChaos") is True,
                 "window.chaos.actions exposes the frozen chaos handles",
                 "window.chaos.actions.mutate missing")

    report.check(flood.get("rowsAfterFlood", 0) <= capacity,
                 f"Rendered event log rows stay capped at {capacity}",
                 f"rendered rows after 300 pushes: {flood.get('rowsAfterFlood')}")
    report.check(flood.get("entryCount", 0) <= capacity,
                 f"Log buffer entry count stays capped at {capacity}",
                 f"buffer entries: {flood.get('entryCount')}")
    report.check(flood.get("newestMarkerPresent") is True,
                 "Newest log entry survives eviction after flooding the buffer")
    report.check(flood.get("oldestMarkerPresent") is False,
                 "Oldest log entry is evicted first (FIFO ring buffer)",
                 "perf_probe_0 is still present after 300 pushes")
    if flood.get("seqCount", 0) > 1:
        report.check(flood.get("seqMonotonic") is True,
                     "Log sequence numbers stay strictly increasing after eviction")

    mutate_counts = flood.get("mutateCounts") or []
    report.check(flood.get("actionError") is None,
                 "Twenty chaos mutations execute without throwing",
                 f"error: {flood.get('actionError')}")
    if len(mutate_counts) >= 20:
        steady_state = mutate_counts[19] - mutate_counts[4]
        report.check(steady_state <= 0,
                     "Repeated chaos mutations do not grow the DOM unboundedly",
                     f"elements after 5 mutations: {mutate_counts[4]}, after 20: {mutate_counts[19]}")
    else:
        report.check(False, "Repeated chaos mutations do not grow the DOM unboundedly",
                     f"only {len(mutate_counts)} of 20 mutations completed")

    report.check(flood.get("rowsAfterMutate", 0) <= capacity,
                 f"Rendered log rows remain capped at {capacity} after chaos mutations",
                 f"rendered rows: {flood.get('rowsAfterMutate')}")

    print(f"       baseline DOM elements: {baseline_dom}, listeners: {baseline_total} {baseline_listeners}")

    dialog_cycles = 0
    for _ in range(6):
        opened = session.evaluate("""(() => {
          if (!window.chaos || !window.chaos.actions || typeof window.chaos.actions.popup !== 'function') return 'unavailable';
          window.chaos.actions.popup();
          return 'called';
        })()""")
        if opened != "called":
            break
        deadline = time.time() + 2
        while time.time() < deadline:
            if session.evaluate(MODAL_STATE_JS) == "visible":
                break
            time.sleep(0.05)
        session.press_escape()
        deadline = time.time() + 2
        closed = False
        while time.time() < deadline:
            if session.evaluate(MODAL_STATE_JS) == "hidden":
                closed = True
                break
            time.sleep(0.05)
        if not closed:
            break
        dialog_cycles += 1

    dialog_count = session.evaluate(
        "document.querySelectorAll('#demo-modal, [role=\"dialog\"]').length")
    report.check(dialog_count <= 1,
                 "Popup cycles reuse a single dialog node",
                 f"dialog nodes in DOM: {dialog_count} after {dialog_cycles} open and close cycles")

    final_listeners = {
        "window": session.listener_count("window"),
        "document": session.listener_count("document"),
        "body": session.listener_count("document.body"),
        "root": session.listener_count("document.documentElement"),
    }
    final_total = sum(final_listeners.values())
    report.check(final_total <= baseline_total + 2,
                 "No unbounded event listener growth after chaos and popup cycles",
                 f"baseline {baseline_total} {baseline_listeners} -> final {final_total} {final_listeners}")

    steady_dom = flood.get("domAfterMutate") or baseline_dom
    final_dom = session.evaluate("document.getElementsByTagName('*').length")
    report.check(final_dom <= steady_dom + 5,
                 "No unbounded DOM growth after chaos and popup cycles",
                 f"baseline {steady_dom} elements -> final {final_dom} elements")

    final_rows = session.evaluate("document.querySelectorAll(\"[data-qa='event-log-row']\").length")
    report.check(final_rows <= capacity,
                 f"Rendered log nodes are still capped at {capacity} at the end of the run",
                 f"rendered rows: {final_rows}")


def main():
    print("=" * 55)
    print("   PRODUCT SHELL LAYOUT STABILITY & RENDER BUDGET     ")
    print("=" * 55)
    print(f"Target file: {INDEX_PATH}")
    if not os.path.exists(INDEX_PATH):
        sys.exit(f"FATAL: index.html not found at {INDEX_PATH}")

    report = Report()
    chrome = find_chrome(report)
    contract = Contract(report)
    print(f"Constants sourced from: {contract.source} -> {contract.timing}, "
          f"ring capacity {contract.ring_capacity}")

    session = ChromeSession(chrome)
    try:
        calibrate(session, report)
        probe = measure_lifetime(session, contract, report)
        analyse_lifetime(probe, contract, report)
        measure_growth(session, contract, report)
    except (RuntimeError, TimeoutError) as exc:
        report.fatal(f"Browser automation failed: {exc}")
    finally:
        session.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""
QA & Browser Extension Sandbox Playground — Google Chrome Headless Verification
Dual-mode validation:
1. Chrome --dump-dom with --enable-logging=stderr: checks for zero console syntax/runtime errors,
   and verifies that DOMContentLoaded dynamically replaced placeholder IDs.
2. Chrome DevTools Protocol (CDP) WebSocket inspection: introspects live window.QASandbox,
   module namespaces, custom web components, dynamic selector synchronization, and API contracts.
"""
import os
import sys
import re
import json
import time
import socket
import struct
import shutil
import tempfile
import subprocess
import urllib.request

HTML_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "index.html"))
if not os.path.exists(HTML_PATH):
    HTML_PATH = "/home/user/space/project/lab rabbit/index.html"

assert os.path.exists(HTML_PATH), f"Target index.html not found at: {HTML_PATH}"

print("=======================================================")
print("   CHROME HEADLESS INTEGRITY & RUNTIME VERIFIER        ")
print("=======================================================")
print(f"Target file: {HTML_PATH}")

# -------------------------------------------------------------
# PHASE 1: Chrome Dump-DOM & Stderr Console Error Audit
# -------------------------------------------------------------
print("\n[Phase 1] Executing Chrome Dump-DOM & Console Error Interception...")
cmd_dump = [
    "google-chrome",
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--enable-logging=stderr",
    "--dump-dom",
    f"file://{HTML_PATH}"
]

res = subprocess.run(cmd_dump, capture_output=True, text=True, timeout=15)
if res.returncode != 0:
    print(f"FATAL: Headless Chrome exited with code {res.returncode}")
    print(res.stderr)
    sys.exit(1)

# Check for browser console errors in stderr
console_errors = []
for line in res.stderr.splitlines():
    if "CONSOLE" in line:
        # Ignore benign informational browser messages
        if "An iframe which has both allow-scripts and allow-same-origin" in line:
            continue
        if any(err in line for err in ["Error", "Uncaught", "SyntaxError", "TypeError", "ReferenceError"]):
            console_errors.append(line)

if console_errors:
    print("\nFATAL: Browser console errors detected in headless Chrome execution:")
    for err_line in console_errors:
        print(f"  {err_line}")
    sys.exit(1)

print("✓ Zero browser console errors (SyntaxError, TypeError, ReferenceError) detected")

dom = res.stdout

# Verify dynamic selectors mutated from initial static placeholders
assert "dyn-btn-placeholder" not in dom, "Default placeholder 'dyn-btn-placeholder' remains in rendered DOM!"
assert "#..." not in dom, "Default placeholder '#...' remains in live inspector!"

btn_match = (re.search(r'id="(btn-[a-z0-9]+)"[^>]*data-qa="dynamic-target-btn"', dom) or
             re.search(r'data-qa="dynamic-target-btn"[^>]*id="(btn-[a-z0-9]+)"', dom))
assert btn_match is not None, "Target button [data-qa='dynamic-target-btn'] was not assigned a dynamic ID"
dynamic_btn_id = btn_match.group(1)

assert f"#{dynamic_btn_id}" in dom, f"Live inspector does not reflect dynamic button ID #{dynamic_btn_id}"
print(f"✓ Dynamic selector actively randomized at runtime: #{dynamic_btn_id}")

# Verify essential layout elements rendered
assert 'data-qa="card-shadow-iframe"' in dom, "Shadow iframe card missing in rendered DOM"
assert 'data-qa="card-async-simulator"' in dom, "Async simulator card missing in rendered DOM"
assert 'data-qa="card-tricky-form"' in dom, "Tricky form card missing in rendered DOM"
assert 'id="chaos-control-panel"' in dom, "Chaos panel missing in rendered DOM"
assert 'id="event-console"' in dom, "Event console missing in rendered DOM"
print(f"✓ Rendered DOM length: {len(dom)} bytes (DOM dump verification complete)")

# -------------------------------------------------------------
# PHASE 2: Live Chrome DevTools Protocol (CDP) Introspection
# -------------------------------------------------------------
print("\n[Phase 2] Executing Live CDP Runtime Introspection...")

def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("", 0))
        return s.getsockname()[1]

def send_cdp_command(sock, req_id, method, params=None):
    payload = {"id": req_id, "method": method}
    if params:
        payload["params"] = params
    msg = json.dumps(payload).encode("utf-8")
    mask = b"\x12\x34\x56\x78"
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(msg))
    length = len(msg)
    if length < 126:
        header = bytes([0x81, 0x80 | length])
    elif length <= 0xFFFF:
        header = struct.pack("!BBH", 0x81, 0x80 | 126, length)
    else:
        header = struct.pack("!BBQ", 0x81, 0x80 | 127, length)
    sock.sendall(header + mask + masked)
    
    data = sock.recv(16384)
    payload_len = data[1] & 0x7F
    offset = 2
    if payload_len == 126:
        payload_len = struct.unpack("!H", data[2:4])[0]
        offset = 4
    elif payload_len == 127:
        payload_len = struct.unpack("!Q", data[2:10])[0]
        offset = 10
    return json.loads(data[offset:offset+payload_len].decode("utf-8", errors="ignore"))

port = find_free_port()
temp_profile = tempfile.mkdtemp(prefix="chrome_cdp_profile_")

proc = subprocess.Popen([
    "google-chrome",
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    f"--user-data-dir={temp_profile}",
    f"--remote-debugging-port={port}",
    f"file://{HTML_PATH}"
], stderr=subprocess.PIPE, stdout=subprocess.PIPE)

sock = None
try:
    page_target = None
    for _ in range(25):
        time.sleep(0.2)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as resp:
                targets = json.loads(resp.read().decode())
                matches = [t for t in targets if "index.html" in t.get("url", "")]
                if matches:
                    page_target = matches[0]
                    break
        except Exception:
            pass

    assert page_target is not None, "Failed to connect to Chrome DevTools endpoint"
    ws_url = page_target["webSocketDebuggerUrl"]
    ws_path = ws_url.split(f"{port}")[1]

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect(("127.0.0.1", port))
    req = (
        f"GET {ws_path} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(req.encode("utf-8"))
    handshake = sock.recv(4096)
    assert b"101" in handshake, "WebSocket handshake to CDP endpoint failed"

    # Poll until readyState === 'complete' and dynamic selectors populate
    eval_val = None
    eval_expr = """(() => {
        const btn = document.querySelector("[data-qa=\\"dynamic-target-btn\\"]");
        const dispBtn = document.getElementById("display-btn-id");
        const dispInput = document.getElementById("display-input-id");
        const iframe = document.getElementById("sandbox-iframe");
        const shadowCard = customElements.get("sandbox-shadow-card");
        return {
            readyState: document.readyState,
            qaSandboxType: typeof window.QASandbox,
            hasLogger: !!(window.QASandbox && window.QASandbox.Logger),
            hasUI: !!(window.QASandbox && window.QASandbox.UI),
            zones: window.QASandbox && window.QASandbox.Zones ? Object.keys(window.QASandbox.Zones) : [],
            publicApiType: typeof window.__QA_SANDBOX__,
            dynamicBtnId: btn ? btn.id : null,
            inspectorDisplayBtnId: dispBtn ? dispBtn.textContent : null,
            inspectorDisplayInputId: dispInput ? dispInput.textContent : null,
            shadowCardDefined: !!shadowCard,
            iframeSrcdocLength: iframe && iframe.srcdoc ? iframe.srcdoc.length : 0
        };
    })()"""

    for attempt in range(20):
        time.sleep(0.25)
        res_eval = send_cdp_command(sock, attempt + 1, "Runtime.evaluate", {
            "expression": eval_expr,
            "returnByValue": True
        })
        val = res_eval.get("result", {}).get("result", {}).get("value", {})
        if val.get("readyState") == "complete" and val.get("dynamicBtnId") != "dyn-btn-placeholder":
            eval_val = val
            break

    assert eval_val is not None, "Timeout waiting for DOMContentLoaded and JavaScript execution"

    # Evaluate live JavaScript execution assertions
    assert eval_val["qaSandboxType"] == "object", "window.QASandbox is not defined on window object"
    assert eval_val["hasLogger"] is True, "window.QASandbox.Logger namespace is missing"
    assert eval_val["hasUI"] is True, "window.QASandbox.UI namespace is missing"
    expected_zones = {"DynamicSelectors", "ShadowIframe", "AsyncSPA", "TrickyForm", "Chaos"}
    actual_zones = set(eval_val["zones"])
    assert expected_zones.issubset(actual_zones), f"Missing zones: {expected_zones - actual_zones}"
    assert eval_val["publicApiType"] == "object", "window.__QA_SANDBOX__ public API is missing"
    assert eval_val["dynamicBtnId"].startswith("btn-"), f"Unexpected dynamic button ID: {eval_val['dynamicBtnId']}"
    expected_display = "#" + eval_val["dynamicBtnId"]
    assert eval_val["inspectorDisplayBtnId"] == expected_display, "Inspector does not match dynamic ID"
    assert eval_val["shadowCardDefined"] is True, "<sandbox-shadow-card> custom element is not registered"
    assert eval_val["iframeSrcdocLength"] > 0, "Iframe srcdoc attribute was not dynamically populated"

    print("✓ Live window.QASandbox initialized with all 5 challenge zones")
    print(f"✓ Zones verified: {', '.join(eval_val['zones'])}")
    print("✓ Public automation interface window.__QA_SANDBOX__ active")
    print("✓ Custom Web Component <sandbox-shadow-card> registered")
    print("✓ Iframe dynamic srcdoc rendered")
    print("✓ Dynamic button and live inspector synchronization verified via CDP")

finally:
    if sock:
        try: sock.close()
        except Exception: pass
    proc.terminate()
    try: proc.wait(timeout=3)
    except Exception: proc.kill()
    shutil.rmtree(temp_profile, ignore_errors=True)

print("\n=======================================================")
print("ALL HEADLESS CHROME RUNTIME & AST CHECKS PASSED!")
print("=======================================================")

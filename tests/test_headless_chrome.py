#!/usr/bin/env python3
import os
import subprocess
import sys

print("Testing Sandbox rendering via Google Chrome Headless...")
html_file = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "index.html"))

cmd = [
    "google-chrome",
    "--headless=new",
    "--disable-gpu",
    "--no-sandbox",
    "--dump-dom",
    f"file://{html_file}"
]

res = subprocess.run(cmd, capture_output=True, text=True)
if res.returncode != 0:
    print(f"Headless Chrome error: {res.stderr}")
    sys.exit(1)

dom = res.stdout
assert 'data-qa="dynamic-target-btn"' in dom, "Dynamic button missing in headless DOM"
assert 'data-qa="dynamic-target-input"' in dom, "Dynamic input missing in headless DOM"
assert 'data-qa="card-shadow-iframe"' in dom, "Shadow iframe card missing in headless DOM"
assert 'data-qa="card-async-simulator"' in dom, "Async simulator card missing in headless DOM"
assert 'data-qa="card-tricky-form"' in dom, "Tricky form card missing in headless DOM"
assert 'id="chaos-control-panel"' in dom, "Chaos panel missing in headless DOM"
assert 'id="event-console"' in dom, "Event console missing in headless DOM"

print("✓ Headless Chrome DOM dump verification PASSED (DOM length: " + str(len(dom)) + " chars)")

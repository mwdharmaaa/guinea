#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 9: Zone 4 Genuine Keystroke Validator
assert 'Object.defineProperty(genuineInput, 'value'' in HTML_CONTENT or 'Object.defineProperty' in HTML_CONTENT, "Missing property descriptor setter trap"
assert 'e.isTrusted' in HTML_CONTENT, "Missing event.isTrusted check"
assert 'trustedKeystrokeBuffer' in HTML_CONTENT, "Missing trusted keystroke sequence buffer"
assert 'TAMPER_ALERT' in HTML_CONTENT or 'tamperReason' in HTML_CONTENT, "Missing anti-tamper alert"
assert 'btn-hack-value' in HTML_CONTENT, "Missing test hack value button"
assert 'btn-hack-dispatch' in HTML_CONTENT, "Missing test hack dispatch button"
print("✓ Test 9 Passed: Multi-layer genuine keystroke validator verified")

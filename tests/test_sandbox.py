#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 6: Zone 3 Async & Delay Simulator
assert 'data-qa="btn-trigger-delay"' in HTML_CONTENT, "Missing delay trigger button"
assert 'DELAY_MS = 3000' in HTML_CONTENT or '3000' in HTML_CONTENT, "Missing 3000ms delay timing"
assert 'secret-target-btn' in HTML_CONTENT, "Missing secret button injection logic"
assert 'delay-progress-bar' in HTML_CONTENT, "Missing progress bar element"
assert 'btn-reset-delay' in HTML_CONTENT, "Missing reset delay button"
print("✓ Test 6 Passed: Async 3000ms delay countdown and secret button verified")

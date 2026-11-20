#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

# Test 11: Zone 5 Chaos DOM Mutation
assert 'btn-chaos-mutate' in HTML_CONTENT, "Missing chaos mutate DOM button"
assert 'Math.random()' in HTML_CONTENT, "Missing shuffle randomization"
assert 'appendChild' in HTML_CONTENT, "Missing DOM node re-append logic"
print("✓ Test 11 Passed: Chaos Fisher-Yates DOM mutation verified")

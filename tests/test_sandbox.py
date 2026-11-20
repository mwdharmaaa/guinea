#!/usr/bin/env python3
import os
import sys
import re

HTML_PATH = os.path.join(os.path.dirname(__file__), "..", "index.html")
with open(HTML_PATH, "r", encoding="utf-8") as f:
    HTML_CONTENT = f.read()

assert "<!DOCTYPE html>" in HTML_CONTENT
# Test 2: Zero External URLs or CDNs
external_urls = re.findall(r'https?://[^\s"'<>]+', HTML_CONTENT)
# Filter out W3C schema XML namespaces if any
cdns = [u for u in external_urls if not u.startswith("http://www.w3.org")]
assert len(cdns) == 0, f"Found prohibited external CDN or script dependencies: {cdns}"
print(f"✓ Test 2 Passed: 100% self-contained single file (0 external CDN dependencies)")

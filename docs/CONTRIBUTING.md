# Contributing

## Ground rules

1. The automation contract is frozen. Presentation work may change layout, copy, and styling, but not selectors, identifiers, event names, route names, timing constants, log schema, trust codes, or chaos semantics.
2. One file delivers the application: `index.html`. No framework, no bundler, no package manager, no dependency.
3. Everything runs from `file://` with zero network access.
4. Source, copy, and documentation are written in English.
5. No emojis and no em dashes anywhere: not in markup, styles, scripts, copy, tests, commits, or docs.

## Contract-first workflow

`tests/fixtures/selector_contract.json` is the single source of truth. If a change touches a selector, event, route, timing value, envelope field, trust code, QA reveal key, or chaos flag, the fixture changes first and the documentation changes in the same commit. `tests/test_docs_contract.py` fails on drift.

`tests/fixtures/product_content.json` is the second source of truth. It must stay byte-equivalent to the embedded `<script id="product-content" type="application/json">` payload, and it owns every product string the suites assert.

## Presentation changes

Allowed under a reskin:

- Layout, spacing, typography, color tokens, and component styling.
- Product copy that is not asserted by fixtures.
- Framing of QA surfaces as product diagnostics inside the hidden drawer.
- Accessibility improvements that do not change frozen behavior.

Not allowed:

- Renaming, removing, or duplicating frozen selectors.
- Changing injection or dismissal timings.
- Removing trust checks or relaxing the cadence threshold.
- Changing the 250-entry ring buffer, channels, or redaction behavior.
- Introducing network requests, remote assets, fonts, or a build step.
- Persisting user input, credentials, tokens, or secrets.

## Copy hygiene

The default rendered view is a product, not a test harness. Forbidden visible vocabulary in the rendered page: sandbox, challenge, QA playground, punching bag, chaos panel, trap, debug console.

Use product vocabulary instead: dashboard, analytics, settings, activity, notifications, diagnostics, scenario controls, workspace, report.

QA surface labels live inside the hidden drawer and must still read as product diagnostics rather than tester jargon.

## Accessibility expectations

- Every route has a single `h1` and ordered headings.
- Landmarks exist: `header`, `nav`, `main`, `aside`, `footer`.
- Focus is always visible.
- Route transitions move focus to `#route-heading` and announce through `#route-announcer`.
- The modal traps focus, closes on Escape, and restores focus.
- Hidden QA surfaces are keyboard reachable once revealed, and no path ends at a dead end behind the click shield.

## Testing before review

```bash
bash tests/run_tests.sh
```

Narrower loops while iterating:

```bash
python3 tests/test_sandbox.py
python3 tests/test_headless_chrome.py
python3 tests/test_accessibility.py
python3 tests/test_performance.py
python3 tests/test_docs_contract.py
python3 tests/audit_offline.py
```

Tests must exercise real DOM and real browser boundaries. A test that mocks the unit under test, asserts a tautology, or silently swallows an assertion error is rejected.

## Documentation changes

- Keep README commands accurate; they are asserted by the documentation contract suite.
- Keep internal links resolving.
- Update [CHANGELOG.md](CHANGELOG.md) for user-visible changes.
- Update [SELECTORS_GUIDE.md](SELECTORS_GUIDE.md) and [API_REFERENCE.md](API_REFERENCE.md) whenever the fixture changes.
- Keep [VERIFICATION.md](VERIFICATION.md) commands runnable as written.

## Commit expectations

- Small, atomic commits with specific English messages.
- One logical change per commit.
- No mixed presentation and contract changes in a single commit when they can be separated.
- Reference the affected contract area in the message when a fixture changes.

## Review checklist

- [ ] Contract fixtures unchanged unless the change is intentionally a contract change.
- [ ] Docs updated in the same commit as any contract or command change.
- [ ] Full gate passes locally.
- [ ] No external reference introduced.
- [ ] No forbidden vocabulary in the default rendered view.
- [ ] No emojis or em dashes.
- [ ] Focus and announcements still deterministic.
- [ ] Log output still redacted.

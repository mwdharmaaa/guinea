# Sandbox Technical Architecture

## 1. Modularity & Namespacing
All components operate under the global namespace `window.QASandbox`:
- `QASandbox.Logger`: Universal capture-phase telemetry bus.
- `QASandbox.UI`: Theme switcher and viewport controller.
- `QASandbox.Zones.DynamicSelectors`: Randomized selector generator with stable QA anchors.
- `QASandbox.Zones.ShadowIframe`: Web Component with open Shadow DOM & sandboxed iframe.
- `QASandbox.Zones.AsyncSPA`: 3000ms delay timer and pushState routing.
- `QASandbox.Zones.TrickyForm`: ARIA combobox and genuine keystroke validator.
- `QASandbox.Zones.Chaos`: Popups, DOM mutation shuffle, and click interception shield.

## 2. Zero Dependency Guarantee
The sandbox uses pure HTML5, CSS3, and ES6+ Vanilla JavaScript with zero external CDN dependencies.

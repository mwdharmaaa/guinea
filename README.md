# QA & Browser Extension Sandbox Playground

Sebuah target uji coba interaktif mandiri dalam satu file HTML (`index.html`) tanpa dependensi eksternal (100% pure HTML, CSS, Vanilla JS) untuk menguji dan melatih keandalan browser extension, web scraper, dan script automasi QA.

## Daftar Tantangan
1. **Dynamic Selector Trap**:
   - `id` dan `class` berubah acak saat muat halaman atau klik 'Regenerate ID & Classes'.
   - Memiliki atribut invariant stabil `data-qa="dynamic-target-btn"` dan `data-qa="dynamic-target-input"`.
   - Dilengkapi Live Inspector real-time.

2. **Shadow DOM & Iframe Zone**:
   - Web Component `<sandbox-shadow-card>` dengan Open Shadow Root (`mode: 'open'`).
   - Tombol dan input internal yang memicu composed event `shadow-node-interact`.
   - Sandboxed `<iframe>` dengan form terisolasi dan telemetri `postMessage`.
   - Tombol probe untuk menguji `shadowRoot` dan `contentDocument`.

3. **Async & Delay Simulator**:
   - Countdown presisi 3000ms dengan visual progress bar.
   - Tombol rahasia `#secret-target-btn` yang diinjeksi tepat setelah 3000ms.
   - Simulasi navigasi Single Page Application via `history.pushState` dan `popstate` (Dashboard, Analytics, Settings).

4. **Tricky Form & Custom UI**:
   - Custom `<div>` dropdown berbasis WAI-ARIA 1.2 (tanpa tag `<select>` standar) dengan navigasi keyboard lengkap (ArrowUp, ArrowDown, Enter, Esc).
   - Input teks dengan validasi keaslian keyboard event (deteksi `isTrusted === true`, trapping setter `HTMLInputElement.prototype.value`, dan pengecekan cadence).
   - Tombol uji serangan injeksi (`input.value = ...` dan `dispatchEvent`).

5. **Chaos Control Panel**:
   - Menu melayang di pojok kanan bawah.
   - 'Trigger Random Pop-up': modal overlay tiba-tiba dengan auto-dismiss 8s dan tombol dismiss manual.
   - 'Mutate DOM': pengacakan urutan kartu tantangan di DOM via algoritma Fisher-Yates.
   - 'Hide/Overlap Element': click shield transparan di atas tombol utama yang menelan klik.

6. **Event Log Console**:
   - Panel log docked di bagian bawah layar.
   - Monitoring global capture-phase listeners dan penembusan Shadow DOM via `composedPath()[0]`.
   - Ring buffer 250 entri, filter chips, pencarian teks, copy ke clipboard, dan toggle ukuran.

## Cara Menjalankan
Buka file `index.html` langsung di browser:
```bash
google-chrome "space/project/lab rabbit/index.html"
```
Atau jalankan automated test suite:
```bash
bash tests/run_tests.sh
```

## Automated Verification
Run the complete automated test suite including offline audit, DOM assertions, and Headless Chrome tests:
```bash
bash tests/run_tests.sh
```

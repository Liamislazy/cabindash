# CabinDash

A clean, modular **Rainmeter** desktop suite for Windows that tracks your **GitHub activity**, **Kaggle competition rankings & activity streak**, and **live Kaggle / Google Colab notebook runs** — with a toggleable theme customizer and zero third-party Python dependencies.

---

## Widgets Included

| Widget | What it shows |
| :--- | :--- |
| **GitHub** (`GitHub.ini`) | Yearly contributions, current streak, today's count, 18×7 contribution heatmap, and 4 clickable recent activity rows. |
| **Kaggle** (`Kaggle.ini`) | Yearly actions, active streak, best rank percentile, 18×7 activity heatmap, and top 4 competition rankings with **up/down rank movement** (`▲ +N` / `▼ -N` vs previous day). |
| **Notebooks** (`Notebooks.ini`) | Unified **Kaggle + Google Colab** execution monitor with `ALL` / `KAGGLE` / `COLAB` tabs, live status badges (`● RUNNING`, `◷ QUEUED`, `✓ DONE`, `✕ ERROR`), and Windows toast notifications when runs finish or error. |
| **Customizer** (`Customizer.ini`) | Hidden by default (click **`✦`** on any widget header to toggle). Switch **Glass / Minimal** mode, opacity, 5 accent colors, scale, **4 modern fonts** (`Plus Jakarta Sans`, `Outfit`, `Space Grotesk`, `Segoe UI`), and Mond accent sync. |

---

## Requirements

- Windows 10 / 11 with [Rainmeter](https://www.rainmeter.net/) 4.5+ (tested on 5.0.3)
- Python 3.10+ (stdlib only — no `pip install` needed)
- Google Chrome (optional, for the live Colab status bridge extension)

---

## Quick Install

1. Clone this repository:
   ```powershell
   git clone https://github.com/Liamislazy/cabindash.git
   cd cabindash
   ```
2. Run the installer (add `-AddStartup` to start the background service automatically on Windows login):
   ```powershell
   .\install.ps1 -AddStartup
   ```
3. The **Setup Wizard** will open automatically — enter:
   - Your **GitHub username** (optional PAT if you want private repo contributions counted)
   - Your **Kaggle username & API key** (or import `kaggle.json`)
   - Click **Test** → **Save & Apply**

---

## Optional: Google Colab Live Tracker (Chrome Extension)

Google Colab does not offer a public execution-status API, so CabinDash includes a lightweight Manifest V3 Chrome extension that watches your open Colab tabs and reports status locally to `http://127.0.0.1:47831`.

1. Open Chrome and navigate to `chrome://extensions`
2. Enable **Developer mode** (top-right)
3. Click **Load unpacked** and select:
   `Documents\Rainmeter\Skins\CabinDash\@Resources\ColabExtension`

---

## Privacy & Security

- **All credentials stay local** in `@Resources\config.json` (git-ignored) or your existing `~/.kaggle/kaggle.json`.
- The background daemon binds strictly to loopback (`127.0.0.1:47831`) and never exposes data externally.
- Runtime state files (`*.tsv`, `kaggle_rank_history.json`, `service.log`) are git-ignored.

---

## Bundled Fonts

Includes SIL Open Font License variable TTF fonts from Google Fonts:
- `Plus Jakarta Sans`, `Outfit`, `Space Grotesk`, and `JetBrains Mono`

---

## Controls

- **`Ctrl+Alt+H`** global shortcut to fade-hide / show all stats (configurable in Setup)
- **Drag** any widget to reposition
- **Scroll** on any widget to resize
- **`✦`** header button to toggle the Theme Customizer (`×` to hide it)
- **`⚙`** header button to open the Setup Wizard
- **`↻`** header button to force-refresh data

## License

MIT — see [LICENSE](LICENSE).

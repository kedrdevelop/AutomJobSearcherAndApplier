# AutomJobSearcher

A local-first AI assistant for discovering job postings, evaluating fit, drafting cover letters, and filling out application forms directly from your computer.

Built with **Google ADK**, local **`browser-use`**, **FastAPI**, and a lightweight **Material Design 3** web cabinet. No personal data is hardcoded in the repository: every user configures their own profile, uploads their CV, and manages job sources directly through the browser UI.

## Key Features

- **Material Design 3 Web Cabinet (`http://127.0.0.1:8000`):** Track pipeline progress in real time, manage vacancies and statuses, edit personal details, and upload your CV PDF.
- **SQLite Persistence (`data/jobs.db`):** Stores job sources, URL-deduplicated vacancies, fit evaluations, and auto-exports `data/applications.csv`.
- **Plain-Text Cover Letters + On-Demand Print-to-PDF:** Cover letters are stored as clean text (ready to copy into emails or form fields) and rendered to a temporary PDF via Chromium Print-to-PDF only when a form requires a PDF attachment or when downloaded.
- **Background AI-Trace Cleaner:** Every agent output and cover letter passes through a deterministic cleaner removing invisible Unicode characters, smart quotes, and typographic dashes.
- **Supervised Browser Automation (`browser-use`):** Uses a visible local Chromium profile (`data/browser_profile/`) to preserve login sessions and pauses right before the final Submit button by default (`AUTO_SUBMIT=false`).

---

## 1. Prerequisites (From Scratch)

If this is a fresh computer without developer tools installed, set up **Git**, **Python 3.11+**, and a **Gemini API key** first.

### Install Git

- **Windows:**
  - Option A (PowerShell):
    ```powershell
    winget install --id Git.Git -e --source winget
    ```
  - Option B: Download the installer from https://git-scm.com/downloads/win and keep the default options.
- **macOS:**
  ```bash
  xcode-select --install
  ```
  (Or `brew install git` via Homebrew.)
- **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install -y git
  ```

### Install Python 3.11+

- **Windows:**
  - Option A (PowerShell):
    ```powershell
    winget install --id Python.Python.3.12 -e --source winget
    ```
  - Option B: Download Python 3.11 or 3.12 from https://www.python.org/downloads/windows/. **Important:** Check **"Add python.exe to PATH"** on the first screen of the installer.
- **macOS:**
  ```bash
  brew install python@3.12
  ```
  (Or download the macOS installer from https://www.python.org/downloads/macos/.)
- **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install -y python3 python3-venv python3-pip
  ```

Restart your terminal after installing, then verify both tools work:

```bash
git --version
python --version
```

_(On macOS/Linux, use `python3 --version` if `python` is not mapped to Python 3.)_

### Get a Gemini API Key

1. Open Google AI Studio: https://aistudio.google.com/apikey
2. Sign in with your Google account and click **Create API key**.
3. Copy the generated key (you will paste it into `.env` below).

---

## 2. Quick Setup & Verification (Recommended)

Clone the repository and run the automated setup script. It creates `.venv`, installs all Python dependencies, installs Playwright Chromium, initializes `.env` and `data/`, and verifies the configuration and unit tests:

```bash
git clone https://github.com/kedrdevelop/AutomJobSearcherAndApplier.git
cd AutomJobSearcherAndApplier
python scripts/setup.py
```

_(Use `python3 scripts/setup.py` on macOS/Linux if `python` is not available.)_

Next, open the generated `.env` file and paste your Gemini API key:

```env
GOOGLE_API_KEY=your_actual_api_key_here
```

Run a quick check at any time without reinstalling:

```bash
python scripts/setup.py --check-only
```

---

## 3. Manual Installation (Alternative)

If you prefer installing step by step instead of using `scripts/setup.py`:

1. **Clone the repository:**
   ```bash
   git clone https://github.com/kedrdevelop/AutomJobSearcher.git
   cd AutomJobSearcher
   ```
2. **Create and activate a virtual environment:**
   - **Windows (PowerShell):**
     ```powershell
     python -m venv .venv
     .venv\Scripts\Activate.ps1
     ```
     _(If PowerShell blocks script activation, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.)_
   - **macOS / Linux:**
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```
3. **Install dependencies and Chromium:**
   ```bash
   pip install --upgrade pip
   pip install -e ".[dev]"
   playwright install chromium
   ```
4. **Create `.env`:**
   - **Windows (PowerShell):** `Copy-Item .env.example .env`
   - **macOS / Linux:** `cp .env.example .env`
   - Open `.env` and set `GOOGLE_API_KEY=...`.

---

## 4. Launch & First Run

Start the local web server (your default browser opens automatically at `http://127.0.0.1:8000`):

- **Windows:**
  ```powershell
  .venv\Scripts\python.exe run.py
  ```
- **macOS / Linux:**
  ```bash
  .venv/bin/python run.py
  ```

### First-time setup inside the Web UI

1. Open **Profile & CV** (`Профиль и CV`), fill in your contact details, target roles/locations, skills, and `do_not_invent` rules, then upload your CV PDF.
2. Open **Settings** (`Настройки`) to add career page URLs (or import `examples/sources.example.json`), adjust Gemini models, and verify `auto_submit` is off while testing.
3. Open **Dashboard** (`Дашборд`) to run job discovery, review drafted cover letters in **Jobs** (`Вакансии`), and launch `browser-use` form filling when ready.

---

## Running Tests

```powershell
# Windows
.venv\Scripts\python.exe -m pytest

# macOS / Linux
.venv/bin/python -m pytest
```

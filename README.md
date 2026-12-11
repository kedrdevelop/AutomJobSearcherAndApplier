# AutomJobSearcher

A fast, local-first job discovery cabinet built with **FastAPI**, **Material Design 3**, **JobSpy**, **Bundesagentur für Arbeit REST API**, public **ATS XML/JSON feeds**, and **Gemini API**.

No personal data is hardcoded in the repository: every user configures their own profile, location aliases, exclusion keywords, and ATS sources directly through the browser UI (`http://127.0.0.1:8000`).

## Key Features

- **Fast Two-Pass Hybrid Discovery:**
  1. **Algorithmic Pass 1 (0 LLM tokens):** Concurrently fetches fresh postings strictly within `max_age_days` (default `2` days) from LinkedIn/Indeed/Google (`python-jobspy`), the official Bundesagentur für Arbeit API (`veroeffentlichtseit` + `externeURL`), and saved company ATS feeds (Personio XML, Greenhouse, Lever, Ashby).
  2. **Deterministic Pre-Filtering & Direct Links:** Filters by exact age cutoff, employment constraints, dynamic profile-driven locations/roles, resolves aggregator links to direct employer application URLs (`Прямая ссылка` vs `Агрегатор`), and deduplicates against SQLite.
  3. **Single-Batch Gemini Ranking:** Evaluates all fresh unseen candidates in a single Gemini API call (`gemini-3.5-flash-lite` by default, switchable to `gemini-3.8-flash`, `gemini-4-hydrogen`, or `gemini-4-neon` in Settings) using your priority weights.
  4. **Automatic 2nd-Pass Search:** If fewer than 2 new matching jobs remain after DB deduplication, automatically runs a broadened + `google_search` grounding pass excluding already-seen URLs, or reports clearly when no new matches exist for the selected period.
- **Material Design 3 Web Cabinet (`http://127.0.0.1:8000`):** Run searches, review direct application links and fit reasons, manage Found (`Найдено`) / Applied (`Подано`) statuses in bulk, and delete unwanted entries.
- **SQLite Persistence & CSV Export:** Stores sources, deduplicated vacancies, run history, and settings in `data/jobs.db`, and automatically exports `data/applications.csv`.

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
- **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install -y python3 python3-venv python3-pip
  ```

Restart your terminal after installing, then verify both tools work:

```bash
git --version
python --version
```

### Get a Gemini API Key

1. Open Google AI Studio: https://aistudio.google.com/apikey
2. Sign in with your Google account and click **Create API key**.
3. Copy the generated key (you will paste it into `.env` below).

---

## 2. Quick Setup & Verification (Recommended)

Clone the repository and run the automated setup script. It creates `.venv`, installs all Python dependencies (`fastapi`, `python-jobspy`, `google-genai`, `truststore`, etc.), initializes `.env` and `data/`, and verifies imports and unit tests:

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

1. **Clone the repository:**
   ```bash
   git clone https://github.com/kedrdevelop/AutomJobSearcherAndApplier.git
   cd AutomJobSearcherAndApplier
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
3. **Install dependencies:**
   ```bash
   pip install --upgrade pip
   pip install -e ".[dev]"
   ```
4. **Create `.env`:**
   - **Windows (PowerShell):** `Copy-Item .env.example .env`
   - **macOS / Linux:** `cp .env.example .env`
   - Open `.env` and set `GOOGLE_API_KEY=...`.

---

## 4. Launch & One-Click Shortcut

### Option A: Terminal Launch
Start the local web server (your default browser opens automatically at `http://127.0.0.1:8000`):

- **Windows:**
  ```powershell
  .venv\Scripts\python.exe run.py
  ```
- **macOS / Linux:**
  ```bash
  .venv/bin/python run.py
  ```

### Option B: Windows 1-Click Desktop Shortcut (with Icon)
Create a Desktop shortcut (`AutomJobSearcher`) that starts the server (or focuses the browser if already running on port `8000`):

```powershell
.venv\Scripts\python.exe scripts/create_shortcut.py
```

To place it on your **Windows Taskbar**, right-click the **AutomJobSearcher** shortcut on your Desktop → **Pin to taskbar** (*Закрепить на панели задач*).

### First-time setup inside the Web UI

1. Open **Profile & CV** (`Профиль и CV`), fill in your target roles, locations, skills, and optionally upload your CV PDF.
2. Open **Settings** (`Настройки`) to import `examples/sources.example.json` (or add your own company ATS URLs), pick your Gemini model, and configure `search_country`, `exclude_keywords`, `location_aliases`, and priority weights.
3. Open **Dashboard** (`Дашборд`), set the strict **Period (days)** (e.g. `2`), and click **Find fresh jobs** (`Найти свежие вакансии`). Review results and direct links in **Jobs** (`Вакансии`).

---

## 5. Build Standalone Windows App (`.exe`)

Package AutomJobSearcher into a standalone Windows desktop app (with system tray icon, zero Python/terminal required):

```powershell
.venv\Scripts\python.exe -m pip install -e ".[build]"
.venv\Scripts\python.exe scripts/build_exe.py
```

- Output executable: `dist\AutomJobSearcher\AutomJobSearcher.exe` (or pass `--onefile` for a single binary).
- On first launch, `AutomJobSearcher.exe` opens the cabinet in your browser (`http://127.0.0.1:8000`) and adds a system tray icon (`Открыть кабинет`, `Открыть папку данных`, `Выход`).
- User data (`data/`, `.env`, `logs/`) is saved in `%LOCALAPPDATA%\AutomJobSearcher` by default, or next to the `.exe` if a `portable` file or `data\` folder exists alongside it.

---

## Running Tests

```powershell
# Windows
.venv\Scripts\python.exe -m pytest -q

# macOS / Linux
.venv/bin/python -m pytest -q
```

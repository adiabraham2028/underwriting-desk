# Underwriting Desk

A single-user desktop workspace for multifamily underwriting. Compare properties, review a trailing twelve-month statement (T12), check the rent roll, and generate an Excel model. SQLite stores the documents, workbook templates, reviews, and project history on the computer. Each edition has a separate workspace.

## Install

Get the **application ZIP** for Apple silicon or Windows x64 from [Releases](https://github.com/adiabraham2028/underwriting-desk/releases). The GitHub source ZIP by itself lacks the runtime. Extract everything locally. On Windows keep the path short. On a Mac move the app to Applications after setup.

1. Run **Install model** next to the extracted app. This separate step fetches the pinned 2.74 GB Qwen3.5 4B Q4_K_M model from Hugging Face and checks its SHA-256. It never needs your files. If you received a larger standalone ZIP with the model already inside, skip setup.
2. Open the app. It runs on CPU, with networking restricted to loopback by the app. No API credentials or database setup are required. The builds are pilots. The Mac build is ad hoc signed and lacks notarization. Windows builds are unsigned. Have IT approve the software if prompted. Keep security protections enabled.
3. Make one deal per property. Start with the two fictional examples. Excel, CSV and TSV work for T12s and rent rolls. Some rent roll PDFs are supported. Month names can have a separate row of years. Matching income and expense sections are joined when their headings and property match. A period-to-date summary cannot supply 12 monthly amounts. Check period ordering, totals, occupancy and floor plans before using an export. Inspect source workbooks in Excel when formulas lack cached results.
4. On the next reporting date add documents **inside the existing deal**. Review T12 changes under **Save changes for**. Select this deal only for property-specific choices. Sharing checks the source layout, chart overlap and row identity. A prior decision in this project wins over compatible suggestions. In **Saved categories**, assign older rules, review conflicting choices or forget obsolete entries. Workbook imports require a target deal.
5. A floor plan label can carry forward between compatible versions of one rent roll. To share suggestions, explicitly offer the reviewed labels to matching deals. Confirm them at the destination. Changing a code or its underlying evidence can require a fresh review.

### Keep a backup

**On this device → Download backup** creates a SQLite copy containing original documents. It is sensitive and is not separately encrypted. Use disk encryption and a protected folder outside this checkout. Close the app before restoring into a new Data folder. Preserve the old folder intact. Restoration replaces the visible workspace and does not merge two profiles.

## Update from Git

The installed app contains the Python, Electron and inference runtimes. The checkout supplies the worker and compiled interface. Only use a checkout you trust. Code run from it can access the local workspace.

Clone this repository as a folder named **Updates** next to the extracted application folder. For macOS, the app can also live in Applications. Clone once using a terminal in the parent folder.

```sh
git clone https://github.com/adiabraham2028/underwriting-desk.git Updates
cd Updates
```

Quit the app completely and save a backup before each update. In Updates, run `git pull --ff-only` and open **Start.cmd** on Windows or **Start.command** on Mac. **Update.cmd** and **Update.command** do both in order. The original app icon always opens its bundled code. Data stays in the OS user profile. Runtime, shell or dependency changes require a new ZIP. Never commit source documents, exports, workspaces or software credentials.

## Development

The worker is in `backend`. `desktop_app.py` opens the local schema and authenticates only this launcher. `services/t12_profiles.py` checks compatible statements. `services/classification_memory.py` isolates reviewed examples. `services/local_desc1_memory.py` retains plan decisions. `services/local_classification.py` combines deterministic rules, scoped retrieval, constrained model output and manual review. Model output is limited to categories. Source amounts stay with their rows.

Use Python 3.12 in a fresh virtual environment and a current Node.js LTS. The smoke test creates a disposable workspace and uses a simulated inference failure.

```sh
python -m pip install -r requirements.txt
python -B smoke.py
cd frontend
npm ci
node build-ui.mjs
```

Include regenerated `ui` assets with any frontend changes. The runtime manifest must match the installed edition and runtime generation. The code includes a generic example vocabulary. A launcher can reuse the factory vocabulary from the installed application. Analyst choices are always local.

This is a review tool. It can miss source rows or produce incorrect categories. No performance guarantee is made for 8 GB machines or for analyst time relative to any cloud model. Verify each deal against the original statements.

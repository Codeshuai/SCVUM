<div align="center">

# SCVUM: Automated Cross-Version API Compatibility Detection and Adaptation for HarmonyOS Applications

[![Code License](https://img.shields.io/badge/Code%20License-Apache%202.0-orange.svg)](LICENSE)
[![Data License](https://img.shields.io/badge/Data%20License-CC%20BY%204.0-lightgrey.svg)](https://creativecommons.org/licenses/by/4.0/)
[![Hosted on GitHub](https://img.shields.io/badge/Hosted%20on-GitHub-181717?logo=github)](https://github.com/Codeshuai/SCVUM)

</div>

---

## 📖 Overview

This repository contains the source code, structured API evolution knowledge base, benchmark datasets, and evaluation scripts for **SCVUM**, an automated framework for detecting and adapting cross-version SDK API compatibility issues in HarmonyOS / OpenHarmony applications (covering SDK **API Levels 12–20** across ArkTS `.ets`/`.ts`/`.js` and Native C/C++ `.cpp`/`.c`/`.h` source files).

By combining **knowledge-driven static candidate localization** with **LLM-based AST/scene consistency reasoning and code adaptation**, SCVUM identifies genuine incompatible API usages and synthesizes behavior-preserving patches while filtering out benign call sites that require no modification.

To support both interactive developer workflows and batch empirical replication, this unified repository provides **two integrated editions**:
1. **Web Version (Interactive Workbench)**: A FastAPI-based web application offering visual project upload, SDK upgrade range planning, semantic incompatibility detection, side-by-side diff inspection, automated regression verification, and `.zip` / `.xlsx` export.
2. **Experimental Version (Batch CLI Pipeline)**: Standalone command-line scripts (`evaluation/`) implementing the research pipeline end-to-end—from official changelog extraction and LLM-based knowledge expansion to batch API localization and adaptation generation.

---

## 🔄 Web Version vs. Experimental Version

Both editions are merged into a single workspace so they share core data and dependencies out of the box, while differing in how they are deployed and executed.

### Shared Foundations (Commonalities)
- **Unified Python Environment**: Both versions run under the same Python 3.10+ virtual environment and share a single [`requirements.txt`](requirements.txt).
- **Shared API Evolution Knowledge Base**: Both versions read directly from `data/knowledge base/` (`API12_change.json`–`API20_change.json` and `API12_list.txt`–`API20_list.txt`), guaranteeing consistent API signatures, change scenarios, and adaptation guidance.
- **Zero Hardcoded Secrets & Unified `.env` Loading**: All hardcoded API keys have been removed. Both versions automatically load LLM credentials from the root `.env` file (copied from [`.env.example`](.env.example)) or system environment variables.

### Differences in Deployment & Execution

| Dimension | Web Version (Interactive Workbench) | Experimental Version (Batch CLI Pipeline) |
| :--- | :--- | :--- |
| **Target Scenario** | Interactive project migration, visual diff review, and online demo deployment | Paper experiment replication, batch CSV evaluation, and knowledge base construction |
| **Entry Point** | `main.py` (`uvicorn main:app`, long-running HTTP server) | `evaluation/API_position.py`, `evaluation/code_generation.py`, and `evaluation/data_preparation/*.py` |
| **API Key Setup** | Server `.env` (`SCVUM_LLM_API_KEY`) **OR** per-session input via the browser UI (*Model Service* dialog, kept in memory only; supports DeepSeek, GLM, Kimi) | Environment variables or root `.env` (`DEEPSEEK_API_KEY` / `SCVUM_LLM_API_KEY`; optional `DASHSCOPE_API_KEY` for Qwen and `ZHIPUAI_API_KEY` for GLM) |
| **Input & Output** | Browser upload (`.zip`, directory, or `.ets` files) $\rightarrow$ side-by-side diffs, regression checks, adapted `.zip` & `.xlsx` report | Local source folder / benchmark CSVs $\rightarrow$ `evaluation/output/position.csv` & `evaluation/output/adaptation.csv` |
| **Extra Toolchains** | Pure Python + FastAPI (SQLite session storage managed automatically in `.apipilot/`) | Optional headless Chromium (`playwright install chromium`) required **only** when re-crawling raw HarmonyOS web changelogs from scratch |

---

## ⚙️ Shared Environment Setup (Both Versions)

### Prerequisites
- **OS**: Ubuntu 22.04 LTS / macOS / Windows 10+ (or WSL2)
- **Python**: Python 3.10+
- **Hardware**: CPU-only execution (minimum 8 GB RAM recommended; LLM inference is performed via API)

### 1. Clone & Install Dependencies

```bash
# 1. Clone the repository from GitHub
git clone https://github.com/Codeshuai/SCVUM.git
cd SCVUM

# 2. Create and activate a virtual environment
conda create -n scvum python=3.10 -y
conda activate scvum

# 3. Install shared dependencies for both Web and Experimental versions
pip install -r requirements.txt
```

### 2. Configure LLM API Keys

Copy the template file [`.env.example`](.env.example) to `.env` and fill in your own API key (`.env` is git-ignored so your credentials stay local):

```bash
cp .env.example .env
```

Edit `.env` and set your LLM key (DeepSeek OpenAI-compatible endpoint is used by default):
```ini
SCVUM_LLM_API_KEY=your-own-api-key-here
DEEPSEEK_API_KEY=your-own-api-key-here
APIPILOT_LLM_BASE_URL=https://api.deepseek.com
APIPILOT_LLM_MODEL=deepseek-v4-flash
```

---

## 🚀 Deployment & Execution Guide

### Mode A: Web Version (Interactive Workbench)

#### 1. Local Startup
Start the FastAPI server directly from the repository root:

```bash
python main.py
# Or explicitly via Uvicorn:
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open **`http://127.0.0.1:8000`** in your browser:
1. **Configure Model (if `.env` is left blank)**: Click **Model Service Configuration** in the top bar, choose *Custom Model Service* (DeepSeek / GLM / Kimi), and enter a temporary session API key (kept strictly in memory, never persisted to disk or browser storage).
2. **Load Sample or Upload Code**: Click **Load Example** (loads `data/example/camera.ets`) or upload your HarmonyOS `.ets`/`.cpp` files or `.zip` archive.
3. **Select SDK Upgrade Range & Run**: Choose the source SDK level (e.g., `API 11`) and target SDK level (e.g., `API 20`), then launch compatibility detection and code adaptation.
4. **Review & Export**: Inspect localized API changes, side-by-side diffs, adaptation rationale, and export the adapted project archive or Excel report.

#### 2. Server / Access-Controlled Deployment
When exposing the Web Workbench on a shared server (behind an HTTPS reverse proxy), enable production mode and require an access token (>= 24 characters) in `.env`:

```bash
export APIPILOT_ENV=production
export APIPILOT_ACCESS_TOKEN="replace-with-a-random-token-at-least-24-chars"
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

---

### Mode B: Experimental Version (Batch CLI Pipeline)

The experimental pipeline executes compatibility detection and code adaptation in two decoupled stages, outputting structured CSV artifacts for quantitative analysis.

#### Stage 1: Candidate API Localization & Semantic Context Extraction
Scans `.ets` and `.cpp` files under `--input-dir` against `data/knowledge base/API*_list.txt`, verifies semantic API usage via LLM, extracts affected context lines, and writes `evaluation/output/position.csv`:

```bash
python evaluation/API_position.py \
  --start-level 11 \
  --end-level 20 \
  --input-dir data/example \
  --output-csv evaluation/output/position.csv
```

#### Stage 2: Knowledge-Guided Scene Reasoning & Code Adaptation
Reads the localized call sites from `position.csv`, retrieves structured change knowledge from `data/knowledge base/API*_change.json`, performs 3-step AST/scene consistency and adaptation necessity reasoning, and writes indentation-preserved patches to `evaluation/output/adaptation.csv`:

```bash
python evaluation/code_generation.py \
  --position-csv evaluation/output/position.csv \
  --output-csv evaluation/output/adaptation.csv
```

---

## 📊 Pre-Built Datasets & Knowledge Base Construction

All processed artifacts are already included in `data/` so you can run both the Web Workbench and Experimental Pipeline immediately without re-crawling documentation:

- **Raw Official Changelogs**: `data/information/api12.json` – `api20.json`
- **Expanded Structured Knowledge Base**: `data/knowledge base/API12_change.json` – `API20_change.json` (enriched with inferred usage scenes, collaborating APIs, 5-category change taxonomy, and 7-aspect API usage specifications)
- **Paired Compatibility Benchmark Dataset**: `data/output/API13_code.csv` – `API18_code.csv` (containing pre-upgrade `Input code` and post-upgrade `Ground-truth` across both adaptation-required and no-adaptation scenarios)

### Rebuilding the Knowledge Base & Benchmark from Scratch (Optional)

If you wish to re-run the data construction scripts from scratch:

1. **Crawl Raw HarmonyOS SDK Changelogs** *(requires installing headless Chromium once)*:
   ```bash
   playwright install chromium
   python evaluation/data_preparation/get_basic_knowledge.py
   ```
2. **Expand Scene, Taxonomy & API Usage Knowledge**:
   ```bash
   python evaluation/data_preparation/knowledge_expantion.py
   ```
3. **Synthesize Paired Benchmark Test Cases**:
   ```bash
   python evaluation/data_preparation/input_generation.py
   ```

---

## 🛠️ Applying SCVUM to Custom HarmonyOS Projects

- **Via Web Workbench**: Compress your HarmonyOS project directory (containing `entry/src/main/ets/` or `cpp/`) into a `.zip` archive (or select the folder directly in the browser), upload it at `http://127.0.0.1:8000`, set your current `compileSdkVersion` / `targetSdkVersion` range, and download the reviewed patches.
- **Via Experimental CLI**:
  ```bash
  python evaluation/API_position.py --start-level 12 --end-level 20 --input-dir /path/to/your/harmonyos_project
  python evaluation/code_generation.py
  ```
  Inspect `evaluation/output/adaptation.csv` for per-API adaptation advice and updated code snippets.

---

## 📄 License

- **Source Code**: Licensed under the [Apache License 2.0](LICENSE).
- **Knowledge Base & Benchmark Datasets**: Licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

---

## 📬 Feedback

For questions, bug reports, or assistance with reproducing the experiments, please open an **Issue** in this repository.

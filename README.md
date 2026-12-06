<div align="center">

# AMOVE: Updating Incompatible API Usages across Mobile OS Versions Beyond Explicit API Change

[![Code License](https://img.shields.io/badge/Code%20License-Apache%202.0-orange.svg)](LICENSE)
[![Data License](https://img.shields.io/badge/Data%20License-CC%20BY%204.0-lightgrey.svg)](https://creativecommons.org/licenses/by/4.0/)
[![Hosted on GitHub](https://img.shields.io/badge/Hosted%20on-GitHub-181717?logo=github)](https://github.com/Codeshuai/SCVUM)

</div>

---

## 📖 Overview

This repository contains the source code, API evolution knowledge base, benchmark datasets, and evaluation scripts for the paper **"AMOVE: Updating Incompatible API Usages across Mobile OS Versions Beyond Explicit API Change"**.

When mobile applications migrate to newer operating system (OS) versions—such as **Android** (e.g., Android 14–16, API levels 34–36) and **HarmonyOS** (e.g., HarmonyOS 5.0–6.0, API levels 12–20)—SDK API evolution can break existing usages. Existing rule-based and LLM-based approaches focus primarily on *explicit API changes* (such as API deprecation, renaming, or parameter signature changes), struggling with *implicit API changes* (return-value, invocation-protocol, and behavioral changes) where API names and signatures remain unchanged while runtime semantics shift.

**AMOVE** updates incompatible API usages across mobile OS versions by addressing **both explicit and implicit API changes** through three core phases:
1. **Phase I — API Knowledge Construction with Impact Conditions**: Extracts change semantics and infers *impact conditions* and collaborating APIs from official mobile OS change logs, supplemented with API properties retrieved from SDK documentation.
2. **Phase II — Detection through Context Alignment**: Resolves candidate API calls, extracts affected code contexts, and semantically aligns inferred impact conditions with code evidence to accurately identify affected usages while filtering out compatible ones.
3. **Phase III — Dynamic Update Based on Change Type**: Dynamically retrieves change-type-specific API properties and formulates an explicit modification plan across five API change types (*interface replacement*, *parameter change*, *return-value change*, *invocation change*, and *behavioral change*) to guide the LLM in generating functionality-preserving patches.

<div align="center">
  <img src="docs/figures/overview.png" alt="Overall Framework of AMOVE" width="95%">
  <br>
  <em>Figure 1: Overall Framework of AMOVE.</em>
</div>

---

## 🔄 Web Version vs. Experimental Version

To support both interactive developer migration workflows and batch empirical replication, this unified repository integrates **two editions** of AMOVE into a single workspace:

- **Web Version (Interactive Workbench)**: A FastAPI-based visual migration workbench supporting project/file upload, target OS SDK version range selection, context-aligned incompatibility detection, side-by-side diff inspection, regression verification, and `.zip` / `.xlsx` patch export.
- **Experimental Version (Batch CLI Pipeline)**: Standalone command-line scripts (`evaluation/`) implementing the three-phase research pipeline for knowledge base construction, batch context-aligned detection, dynamic patch generation, and quantitative benchmark evaluation.

### Shared Foundations (Commonalities)
- **Unified Python Environment**: Both versions run in the same Python 3.10+ environment and share a single [`requirements.txt`](requirements.txt).
- **Shared API Change Knowledge Base**: Both versions operate on the same structured knowledge schema (`data/knowledge base/`, storing change semantics, inferred impact conditions, collaborating APIs, change types, and API usage properties across mobile OS SDK releases).
- **Unified `.env` Credential Management**: All hardcoded API keys have been removed. Both versions load LLM credentials from the root `.env` file (copied from [`.env.example`](.env.example)) or environment variables.

### Differences in Deployment & Execution

| Dimension | Web Version (Interactive Workbench) | Experimental Version (Batch CLI Pipeline) |
| :--- | :--- | :--- |
| **Target Scenario** | Interactive mobile app migration, developer review, and live demonstration | Paper experiment replication, batch CSV evaluation, and knowledge base construction |
| **Entry Point** | `main.py` (`uvicorn main:app`, long-running HTTP web service) | `evaluation/API_position.py`, `evaluation/code_generation.py`, and `evaluation/data_preparation/*.py` |
| **API Key Setup** | Server `.env` (`AMOVE_LLM_API_KEY`) **OR** temporary per-session browser UI input (*Model Service* dialog, kept strictly in memory; supports DeepSeek, GLM, Kimi) | Environment variables or root `.env` (`AMOVE_LLM_API_KEY` / `DEEPSEEK_API_KEY`; optional `DASHSCOPE_API_KEY` for Qwen and `ZHIPUAI_API_KEY` for GLM) |
| **Input & Output** | Browser upload (`.zip`, project folder, or source files) → interactive diff view, regression check, adapted `.zip` & `.xlsx` report | Local source directory / benchmark CSVs → `evaluation/output/position.csv` & `evaluation/output/adaptation.csv` |
| **Extra Toolchains** | Pure Python + FastAPI (SQLite session state stored automatically in `.apipilot/`) | Optional headless Chromium (`playwright install chromium`) required **only** when re-crawling raw official OS web changelogs from scratch |

---

## ⚙️ Shared Environment Setup (Both Versions)

### Prerequisites
- **OS**: Ubuntu 22.04 LTS / macOS / Windows 10+ (or WSL2)
- **Python**: Python 3.10+
- **Hardware**: CPU-only execution for API-based LLM backbones (minimum 8 GB RAM recommended; GPU required only if deploying local open-source models such as Qwen)

### 1. Clone & Install Dependencies

```bash
# 1. Clone the repository from GitHub
git clone https://github.com/Codeshuai/SCVUM.git
cd SCVUM

# 2. Create and activate a virtual environment
conda create -n amove python=3.10 -y
conda activate amove

# 3. Install shared dependencies for both Web and Experimental versions
pip install -r requirements.txt
```

### 2. Configure LLM API Keys

Copy [`.env.example`](.env.example) to `.env` and fill in your own API key (`.env` is git-ignored to prevent accidental credential leakage):

```bash
cp .env.example .env
```

Edit `.env` with your preferred OpenAI-compatible LLM endpoint (DeepSeek-V4-Flash is used as the default cost-effective backbone):
```ini
AMOVE_LLM_API_KEY=your-own-api-key-here
DEEPSEEK_API_KEY=your-own-api-key-here
APIPILOT_LLM_BASE_URL=https://api.deepseek.com
APIPILOT_LLM_MODEL=deepseek-v4-flash
```

---

## 🚀 Deployment & Execution Guide

### Mode A: Web Version (Interactive Workbench)

#### 1. Local Startup
Launch the FastAPI server from the repository root:

```bash
python main.py
# Or explicitly via Uvicorn:
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open **`http://127.0.0.1:8000`** in your browser:
1. **Configure Model Service (if `.env` is left empty)**: Click **Model Service Configuration** in the top bar, select *Custom Model Service* (DeepSeek / GLM / Kimi), and enter a session API key (held in memory only and never written to disk or browser storage).
2. **Import Mobile App Code**: Click **Load Example** (loads `data/example/camera.ets`) or upload your mobile application source files or `.zip` project archive.
3. **Select SDK Version Transition & Run**: Specify the source and target OS SDK API levels, then trigger context-aligned detection and dynamic patch generation.
4. **Inspect & Export**: Review detected incompatible usages, impact rationale, and side-by-side diffs, then apply or export the updated project archive / Excel report.

#### 2. Server / Access-Controlled Deployment
For shared server deployment behind an HTTPS reverse proxy, enable production mode with an access token (>= 24 characters):

```bash
export APIPILOT_ENV=production
export APIPILOT_ACCESS_TOKEN="replace-with-a-random-token-at-least-24-chars"
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --workers 1
```

---

### Mode B: Experimental Version (Batch CLI Pipeline)

The experimental CLI executes **Phase II (Detection through Context Alignment)** and **Phase III (Dynamic Update Based on Change Type)** in batch mode, producing structured CSV outputs for evaluation.

#### Stage 1: Detection through Context Alignment (`API_position.py`)
Scans mobile application source files under `--input-dir` against the target SDK version range's changed API list, verifies API identities, extracts bounded affected code contexts, and outputs localized records to `evaluation/output/position.csv`:

```bash
python evaluation/API_position.py \
  --start-level 11 \
  --end-level 20 \
  --input-dir data/example \
  --output-csv evaluation/output/position.csv
```

#### Stage 2: Dynamic Update Based on Change Type (`code_generation.py`)
Reads localized candidate contexts from `position.csv`, retrieves change semantics, inferred impact conditions, and change-type-specific API properties from `data/knowledge base/`, formulates modification plans, and writes generated patches to `evaluation/output/adaptation.csv`:

```bash
python evaluation/code_generation.py \
  --position-csv evaluation/output/position.csv \
  --output-csv evaluation/output/adaptation.csv
```

---

## 📊 Knowledge Base & Benchmark Datasets

Pre-constructed knowledge base files and benchmark datasets are included under `data/` so you can immediately inspect artifacts and run evaluations without re-crawling official OS documentation:

- **Extracted Change Logs**: `data/information/` — structured change summaries, reasons, before/after behaviors, and adaptation guidance parsed from official mobile OS release logs.
- **API Knowledge Base with Impact Conditions**: `data/knowledge base/` — enriched records containing inferred *impact conditions*, *collaborating APIs*, five-category *change types* (*interface replacement*, *parameter change*, *return-value change*, *invocation change*, *behavioral change*), and six-dimensional *API properties*.
- **Cross-Version Benchmark Instances**: `data/output/` — paired positive samples (`C_old ≠ C_new`, where impact conditions are satisfied and updates are required) and negative samples (`C_old = C_new`, where usages remain compatible and evaluate false positive rates).

### Rebuilding the Knowledge Base & Benchmark from Scratch (Optional)

To re-run **Phase I (API Knowledge Construction)** and benchmark task synthesis from scratch:

1. **Basic Knowledge Extraction** *(requires installing headless Chromium once)*:
   ```bash
   playwright install chromium
   python evaluation/data_preparation/get_basic_knowledge.py
   ```
2. **Impact Condition Inference & API Property Retrieval**:
   ```bash
   python evaluation/data_preparation/knowledge_expantion.py
   ```
3. **LLM-Assisted Benchmark Instance Generation**:
   ```bash
   python evaluation/data_preparation/input_generation.py
   ```

---

## 🛠️ Applying AMOVE to Custom Mobile Applications

AMOVE supports cross-version migration across mobile ecosystems (such as **Android** and **HarmonyOS**):
1. **Select or Extend the Knowledge Base**: Place the corresponding OS SDK change knowledge files (`API<level>_change.json` and `API<level>_list.txt`) under `data/knowledge base/`.
2. **Run Interactive or Batch Migration**:
   - **Web Workbench**: Upload your mobile project archive at `http://127.0.0.1:8000` to interactively inspect context-aligned findings and apply patches.
   - **Batch CLI**:
     ```bash
     python evaluation/API_position.py --start-level <src_sdk> --end-level <tgt_sdk> --input-dir /path/to/mobile_app
     python evaluation/code_generation.py
     ```

---

## 📄 License

- **Source Code**: Licensed under the [Apache License 2.0](LICENSE).
- **Knowledge Base & Benchmark Datasets**: Licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

---

## 📬 Feedback

For questions, bug reports, or assistance with reproducing the experiments, please open an **Issue** in this repository.

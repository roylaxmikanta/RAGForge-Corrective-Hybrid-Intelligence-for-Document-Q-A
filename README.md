<div align="center">

# ⚡ RAGForge: Corrective Hybrid Search RAG Assistant

**Corrective Hybrid-Intelligence Retrieval-Augmented Generation for Multi-Document Q&A**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B.svg?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![LangChain](https://img.shields.io/badge/Framework-LangChain-1C3C3C.svg?logo=langchain&logoColor=white)](https://www.langchain.com/)
[![Groq](https://img.shields.io/badge/LLM-Groq%20Llama%203.3--70B-F05032.svg)](https://groq.com/)
[![FAISS](https://img.shields.io/badge/Vector%20DB-FAISS-00599C.svg)](https://github.com/facebookresearch/faiss)
[![RAGAS](https://img.shields.io/badge/Evaluation-RAGAS-8A2BE2.svg)](https://github.com/explodinggradients/ragas)

</div>

---

## 📌 Table of Contents
- [Overview](#-overview)
- [Key Features](#-key-features)
- [System Architecture](#-system-architecture)
- [Tech Stack](#-tech-stack)
- [Project Directory Structure](#-project-directory-structure)
- [Quick Start Guide](#-quick-start-guide)
- [Configuration Reference](#-configuration-reference)
- [Evaluation Suite (RAGAS)](#-evaluation-suite-ragas)
- [Future Roadmap](#-future-roadmap)
- [Author](#-author)

---

## 📖 Overview

**RAGForge** is an enterprise-grade, locally-run Retrieval-Augmented Generation (RAG) assistant engineered for complex Q&A over multiple PDF documents. By combining **Dense Semantic Search (FAISS)** and **Sparse Keyword Retrieval (BM25)** via **Reciprocal Rank Fusion (RRF)**, re-scoring candidates with a **Cross-Encoder Reranker**, and validating context using **Corrective RAG (CRAG)** principles, RAGForge eliminates hallucinations and delivers ultra-accurate responses with precise source citations.

---

## 🔥 Key Features

- 📄 **Multi-Document Ingestion**: Upload, chunk, and index multiple PDF files simultaneously.
- 🔀 **Hybrid Retrieval Engine**: Fuses dense vector embeddings (`all-MiniLM-L6-v2`) with sparse keyword matching (`BM25`) using **Reciprocal Rank Fusion (RRF)**.
- 🎯 **Cross-Encoder Reranking**: Re-evaluates top RRF candidates using `cross-encoder/ms-marco-MiniLM-L-6-v2` for precise relevance ordering.
- 🛠️ **Corrective RAG (CRAG)**: LLM-based Document Grader evaluates context relevance, triggers query rewrites when context quality is low, or falls back gracefully.
- ⚖️ **Double Round-Robin Diversity Filter**: Ensures balanced representation across multiple documents for comparison queries, preventing "lost-in-the-middle" context bias.
- 💬 **Conversational Memory & Intent Routing**: Remembers interaction history and routes follow-up questions intelligently without redundant retrieval calls.
- 🔍 **Interactive Retrieval Inspector**: Streamlit debug dashboard displaying retrieved text chunks, similarity/rerank scores, intent routing paths, and CRAG grades.
- 📊 **RAGAS Benchmark Evaluation**: Embedded evaluation pipeline measuring **Faithfulness**, **Answer Relevancy**, **Context Precision**, and **Context Recall**.

---

## 🏗 System Architecture

The following diagram illustrates the complete end-to-end processing pipeline in RAGForge:

```mermaid
graph TD
    subgraph Ingestion["1. Document Ingestion"]
        A[User PDF Documents] -->|PyPDFLoader| B[Text Chunks]
        B -->|all-MiniLM-L6-v2| C[(FAISS Vector Store)]
        B -->|rank_bm25| D[(BM25 Sparse Index)]
    end

    subgraph Retrieval["2. Hybrid Retrieval & Ranking"]
        E[User Input Query] --> F{Intent Router}
        F -->|Follow-up Chat| O[Llama-3.3-70b Engine]
        F -->|New Search Query| H[Hybrid Retrieval Engine]
        
        H -->|Semantic Vector Search| C
        H -->|Sparse Keyword Search| D
        
        C --> I(Reciprocal Rank Fusion - RRF)
        D --> I
        
        I --> J{Multi-Doc Comparison?}
        J -- Yes --> K[Pre-Rerank Round Robin]
        J -- No --> L[Top N Candidates]
        
        K --> M(Cross-Encoder Reranker)
        L --> M
    end

    subgraph CorrectiveRAG["3. CRAG & Verification"]
        M --> N[CRAG Document Grader]
        N --> P{Context Quality Grade}
        
        P -- High Quality --> O
        P -- Low Quality --> Q[Query Rewriter & Retry]
        Q --> H
    end

    subgraph Generation["4. Answer Generation & Citation"]
        O --> V[Answer Verifier & Guardrail]
        V --> R[Streamed Markdown Response + Source Citations]
    end
```

---

## 🛠 Tech Stack

| Domain | Technology / Library | Description |
| :--- | :--- | :--- |
| **Frontend UI** | [Streamlit](https://streamlit.io/) | Interactive web user interface with debug panels |
| **LLM Engine** | [Groq API](https://groq.com/) | `llama-3.3-70b-versatile` high-throughput inference |
| **Embeddings** | [HuggingFace](https://huggingface.co/) | `sentence-transformers/all-MiniLM-L6-v2` |
| **Reranker** | [Cross-Encoder](https://huggingface.co/cross-encoder) | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| **Vector DB** | [FAISS](https://github.com/facebookresearch/faiss) | Dense similarity index (`faiss-cpu`) |
| **Keyword DB** | [rank_bm25](https://pypi.org/project/rank-bm25/) | BM25 Okapi sparse keyword search index |
| **Orchestration** | [LangChain](https://www.langchain.com/) | `PyPDFLoader`, `RecursiveCharacterTextSplitter` |
| **Evaluation** | [RAGAS](https://github.com/explodinggradients/ragas) | Faithfulness, Relevancy, Precision, Recall benchmarks |

---

## 📂 Project Directory Structure

```text
RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A/
├── app.py                  # Main Streamlit UI dashboard and event loop
├── config.py               # Central configuration (models, thresholds, chunk size)
├── evaluate.py             # RAGAS evaluation runner script
├── requirements.txt        # Python dependency requirements
├── README.md               # Project documentation
└── rag/                    # Modular RAG Architecture Package
    ├── __init__.py         # Package initializer
    ├── loader.py           # Document loading and text chunking logic
    ├── embeddings.py       # SentenceTransformers embedding factory
    ├── vector_store.py     # FAISS vector store manager
    ├── bm25.py             # Sparse BM25 retrieval index engine
    ├── retriever.py        # Hybrid RRF search & Round-Robin ranker
    ├── reranker.py         # Cross-Encoder reranking module
    ├── document_grader.py  # CRAG context evaluator & query rewriter
    ├── confidence.py       # Context confidence scoring engine
    ├── answer_verifier.py  # LLM answer verification & hallucination check
    ├── llm.py              # Groq LLM initialization
    └── chain.py            # Main processing chain pipeline
```

---

## 🚀 Quick Start Guide

### Prerequisites
- **Python 3.10+** installed
- **Groq API Key** (Get one at [console.groq.com](https://console.groq.com/))

### 1. Clone & Navigate
```bash
git clone https://github.com/your-username/RAGForge.git
cd RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A
```

### 2. Create Virtual Environment
```bash
# On Linux/macOS
python3 -m venv venv
source venv/bin/activate

# On Windows
python -m venv venv
.\venv\Scripts\activate
```

### 3. Install Dependencies
```bash
pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Create a `.env` file in the root directory:
```env
GROQ_API_KEY=your_groq_api_key_here
```

### 5. Launch Application
```bash
streamlit run app.py
```
Open your browser to `http://localhost:8501`.

---

## ⚙️ Configuration Reference

All core hyperparameters and model selections are centralized in [`config.py`](file:///c:/LKANTA/ALL_PROJECTS/RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A/config.py):

| Parameter | Default Value | Description |
| :--- | :--- | :--- |
| `EMBEDDING_MODEL` | `"all-MiniLM-L6-v2"` | HuggingFace embedding model for vector search |
| `GROQ_LLM_MODEL` | `"llama-3.3-70b-versatile"` | Groq LLM engine for generation & grading |
| `RERANKER_MODEL` | `"cross-encoder/ms-marco-MiniLM-L-6-v2"` | Cross-Encoder model for context reranking |
| `CHUNK_SIZE` | `1000` | Character size per text chunk |
| `CHUNK_OVERLAP` | `200` | Overlap character count between adjacent chunks |
| `BM25_K` | `10` | Top candidates retrieved from dense and sparse search |
| `RRF_K` | `60` | Reciprocal Rank Fusion rank constant |
| `TOP_K` | `5` | Final chunk count supplied to LLM context window |
| `FALLBACK_THRESHOLD` | `40.0` | Minimum context confidence percentage required |
| `MEMORY_WINDOW` | `5` | Number of previous chat turns kept in memory |

---

## 📊 Evaluation Suite (RAGAS)

RAGForge includes a dedicated evaluation framework built with **RAGAS** ([`evaluate.py`](file:///c:/LKANTA/ALL_PROJECTS/RAGForge-Corrective-Hybrid-Intelligence-for-Document-Q-A/evaluate.py)) to evaluate retrieval and response quality objectively.

### Metrics Evaluated
1. **Faithfulness**: Measures if the answer is grounded solely in the retrieved context.
2. **Answer Relevancy**: Assesses how directly the answer addresses the user's question.
3. **Context Precision**: Evaluates whether relevant chunks are ranked higher.
4. **Context Recall**: Checks if all necessary ground-truth information was retrieved.

### Running Evaluation
```bash
python evaluate.py
```

---

## 🔮 Future Roadmap

- [ ] **Agentic Multi-Step Reasoning**: Integrate ReAct agent loops for complex multi-hop inference.
- [ ] **Expanded Document Support**: Support `.docx`, `.pptx`, `.txt`, and `.md` ingestion.
- [ ] **Persistent Vector Storage**: Save/load FAISS indexes to disk to prevent re-indexing large PDFs across sessions.
- [ ] **Custom System Prompts**: UI controls to toggle response tone (academic, concise, detailed).

---

## 👤 Author

**Laxmikanta Roy**

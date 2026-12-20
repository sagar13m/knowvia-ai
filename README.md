# Knowvia AI

**Intelligent document search and knowledge management powered by Generative AI**

Knowvia AI is a full-stack document intelligence application that turns uploaded files into a searchable knowledge workspace. It combines Retrieval-Augmented Generation (RAG), semantic and keyword search, local text embeddings and OpenAI-powered answer generation to help users find information in their own documents.

Users can upload documents, ask questions in natural language, inspect supporting sources and continue saved conversations in a personal workspace.

**[Live Demo](https://knowvia-ai.duckdns.org/) · [Source Code](https://github.com/sagar13m/knowvia-ai)**

> **Project status:** Live portfolio demonstration hosted on AWS Lightsail. Sign-in is required for the knowledge workspace. This is a small-scale demo, not a production service with guaranteed availability or accuracy.

## Application Preview

### Authentication

![Knowvia AI custom sign-in page](docs/screenshots/login.png)

### Knowledge Workspace

![Knowvia AI dashboard with documents, saved conversations and source panel](docs/screenshots/workspace-1.png)

![Knowvia AI dashboard with documents, saved conversations and source panel](docs/screenshots/workspace-2.png)

## Features

| Area | Capabilities |
| --- | --- |
| Document management | PDF, DOCX, TXT and Markdown uploads, drag-and-drop, document search, duplicate detection, deletion and document selection |
| Document processing | Text extraction, overlapping chunks, local embeddings and OCR for supported scanned PDF pages |
| Hybrid retrieval | pgvector cosine similarity, PostgreSQL full-text search and Reciprocal Rank Fusion (RRF) |
| AI question answering | OpenAI integration, retrieved-context grounding, streamed responses and relevant excerpts when AI generation is unavailable |
| Conversational RAG | Context-aware query rewriting, saved conversations, follow-up questions and document-scoped retrieval |
| Source references | Supporting excerpts, document and chunk references, page information where available, and retrieval scores |
| Authentication | Custom sign-in and account flows using AWS Cognito, authenticated APIs and per-user document and conversation scoping |
| Usage controls | Daily request and AI-call quotas, upload and storage limits, concurrency controls and a workspace usage panel |
| Evaluation | Retrieval benchmark comparing semantic and hybrid search, with an interactive report viewer; optional cross-encoder evaluation |
| Engineering | Docker Compose, automated GitHub Actions checks, structured logs, health/readiness checks and database backup scripts |

The demonstration interface supports files up to 10 MB, with PDF limits of 100 pages and up to 20 pages of OCR processing. Limits may vary by deployment configuration.

## System Architecture

```mermaid
flowchart TD
    U["User / Browser"] -->|HTTPS| C["Caddy reverse proxy"]
    subgraph AWS["AWS Lightsail · Ubuntu · Docker Compose"]
        C --> N["Nginx gateway"]
        N -->|Web application| FE["Next.js · React · Material UI"]
        N -->|REST API / streaming| BE["FastAPI · Python"]
        FE -->|Same-origin API requests| N
        BE --> D["Document parsing / OCR"]
        D --> CH["Overlapping text chunks"]
        CH --> E["Sentence Transformers"]
        E --> DB[("PostgreSQL + pgvector")]
        BE --> Q["Conversation-aware query"]
        Q --> S["Semantic + keyword retrieval"]
        DB --> S
        S --> R["Reciprocal Rank Fusion"]
        R --> CTX["Grounded context"]
        CTX -->|Retrieved excerpts| BE
        DB <-->|Documents, chats and usage| BE
    end
    FE <-->|Sign-in and tokens| AUTH["AWS Cognito"]
    BE -.->|JWT validation against user pool keys| AUTH
    CTX -->|Optional generation| LLM["OpenAI API"]
    LLM -->|Generated answer| BE
```

The public HTTPS endpoint routes traffic through Caddy and a private Nginx gateway. The frontend and API share an origin; the application services and PostgreSQL do not require publicly exposed ports.

## How It Works

1. **Ingest documents:** Extract text from supported files, using OCR for eligible scanned PDF pages.
2. **Index content:** Split text into overlapping chunks and convert each chunk into a 384-dimensional vector using the local all-MiniLM-L6-v2 model.
3. **Retrieve evidence:** Rewrite follow-up questions when appropriate, search within the authenticated user's selected documents, and combine semantic and keyword rankings using RRF.
4. **Generate answers:** Construct a prompt from retrieved evidence and optionally call OpenAI to generate a grounded answer. Stream answer events to the frontend when using the streaming endpoint.
5. **Inspect and revisit:** Display retrieved excerpts alongside the answer and preserve conversations so users can revisit previous questions.

If AI generation is disabled or an external model is unavailable, the application can return retrieved excerpts. References help users verify answers, but they do not guarantee factual correctness or complete retrieval.

## Technology Stack

| Layer | Technologies |
| --- | --- |
| Frontend | Next.js, React, TypeScript, Material UI |
| Backend | Python, FastAPI, Uvicorn |
| Data layer | PostgreSQL, pgvector, SQLAlchemy, Pydantic |
| Embeddings | Sentence Transformers, all-MiniLM-L6-v2 |
| Retrieval | Cosine similarity, PostgreSQL full-text search, Reciprocal Rank Fusion |
| Generative AI | OpenAI API (configurable model; gpt-4o-mini by default) |
| Document processing | PDF/DOCX/text parsing, Tesseract OCR |
| Authentication | AWS Cognito, AWS Amplify, JWT validation |
| Infrastructure | Docker, Docker Compose, Nginx, Caddy |
| Cloud deployment | AWS Lightsail, Ubuntu, DuckDNS, HTTPS |
| Testing and automation | Pytest, frontend tests, GitHub Actions |
| Observability | Structured logging, request IDs, health and readiness endpoints; optional Prometheus/Grafana configuration |

## Getting Started

### Prerequisites

- Git
- Docker Desktop or Docker Engine with Docker Compose
- An AWS Cognito user pool and public app client (without a client secret)
- An OpenAI API key if generated answers are desired
- Internet access on first run to download dependencies and embedding model files

### Clone the Repository

```bash
git clone https://github.com/sagar13m/knowvia-ai.git
cd knowvia-ai
```

### Configure the Environment

Create a local `.env` file in the project root. Use your own Cognito identifiers and retain any other settings required by the repository's Compose configuration.

```dotenv
COGNITO_REGION=ap-south-1
COGNITO_USER_POOL_ID=your_user_pool_id
COGNITO_CLIENT_ID=your_public_app_client_id

NEXT_PUBLIC_COGNITO_REGION=ap-south-1
NEXT_PUBLIC_COGNITO_USER_POOL_ID=your_user_pool_id
NEXT_PUBLIC_COGNITO_CLIENT_ID=your_public_app_client_id
NEXT_PUBLIC_API_URL=http://localhost:8000

OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
KNOWVIA_LLM_ENABLED=false
RAG_RERANKER_ENABLED=false
```

The same Cognito user pool and app client must be configured for the frontend and backend. Check that `docker-compose.yml` forwards the backend environment variables and frontend build arguments; `NEXT_PUBLIC_*` settings are embedded at frontend build time.

To use generated answers, supply your own valid OpenAI API key and enable `KNOWVIA_LLM_ENABLED=true` in the backend environment. OpenAI API calls may incur charges. The extractive retrieval mode does not require an OpenAI key.

Never commit API keys, database passwords, SSH private keys, production environment files or database backups.

### Run Locally

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

| Service | Local URL |
| --- | --- |
| Web application | http://localhost:3000 |
| Backend API | http://localhost:8000 |
| Swagger documentation, when enabled | http://localhost:8000/docs |
| Health check | http://localhost:8000/health |
| Database readiness | http://localhost:8000/ready |

Sign in using your Cognito account, upload a sample document and ask a question about its content.

Stop the application without deleting stored data:

```bash
docker compose down
```

## REST API

The local API uses the paths below. The hosted gateway exposes application routes under `/api`. Private document, conversation, usage and question-answering routes require a valid Cognito access token.

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/health` | Process liveness |
| GET | `/ready` | Database and schema readiness |
| GET | `/auth/me` | Authenticated user information |
| GET | `/usage` | Workspace usage and remaining quotas |
| POST | `/documents/upload` | Upload and index a document |
| GET | `/documents` | List the authenticated user's documents |
| DELETE | `/documents/{document_id}` | Delete an owned document |
| POST | `/ask` | Retrieve evidence and return an answer |
| POST | `/ask/stream` | Stream answer events |
| GET | `/conversations` | List saved conversations |
| GET | `/conversations/{conversation_id}` | Retrieve a saved conversation |
| DELETE | `/conversations/{conversation_id}` | Delete an owned conversation |

### Example Question

```bash
curl -X POST http://localhost:8000/ask \
  -H "Authorization: Bearer YOUR_COGNITO_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question":"What are the key findings in this document?","top_k":4}'
```

Use a real access token only in your own development session. Never publish tokens in screenshots, documentation or logs.

Interactive Swagger API documentation is available in local development when enabled. Public Swagger, OpenAPI and operator metrics routes are intended to remain blocked by the hosted gateway.

## RAG Evaluation

Knowvia AI includes a synthetic retrieval benchmark and a frontend report viewer for comparing retrieval strategies without requiring paid answer generation.

```bash
docker compose exec backend python -m evaluation.run
docker compose cp backend:/tmp/knowvia-rag-report.json ./knowvia-rag-report.json
```

Open **RAG evaluation** in the signed-in local workspace and load the generated JSON report. The benchmark provides Recall@4, Precision@4, MRR@4, nDCG@4, Hit@4 and P50/P95 retrieval latency.

An optional cross-encoder comparison is available with `--with-reranker`. It is resource-intensive and is best run in a capable local environment, not on the small demonstration instance. Benchmark results are dataset- and configuration-dependent; no fixed performance or accuracy score is claimed.

## Testing and Continuous Integration

The project includes backend tests covering document processing, retrieval, evaluation, request safety, quotas and observability, together with frontend checks, database integration tests and container smoke tests.

To run backend tests in a local development container:

```bash
docker compose exec backend python -m pip install pytest
docker compose exec backend python -m pytest tests -v
```

To run TypeScript checks locally:

```bash
cd frontend
npm ci
npx tsc --noEmit
```

The [GitHub Actions CI workflow](.github/workflows/ci.yml) validates the frontend and backend, builds Docker images and runs tests against an isolated PostgreSQL environment. Provider calls are tested without production credentials. Deployment to the demonstration server is managed separately; the CI workflow is not an automatic production deployment pipeline.

## Cloud Deployment

Knowvia AI is deployed to an Ubuntu AWS Lightsail instance in the Mumbai region using Docker Compose. Caddy provides the public HTTPS endpoint, and Nginx routes requests to internal application services.

The demonstration runs with 2 GB of RAM and 4 GB of swap, CPU-based embeddings and a locally hosted PostgreSQL/pgvector database. This configuration is intended for light usage, not high concurrency.

The repository includes an AWS-specific Compose configuration and deployment helpers under `deploy/`. On an already configured server, operators can inspect the stack, run health checks and create a database backup:

```bash
bash deploy/stack.sh ps
python3 deploy/smoke.py
bash deploy/backup-db.sh
```

Keep production secrets and backups outside version control. The public demo's availability depends on the hosting resources, external authentication and configured model services.

## Project Structure

```text
knowvia-ai/
├── .github/workflows/ci.yml     # Automated validation
├── backend/
│   ├── main.py                 # FastAPI routes
│   ├── auth.py                 # Cognito token validation
│   ├── models.py               # Database models
│   ├── schemas.py              # API schemas
│   ├── document_service.py     # Document extraction and chunking
│   ├── retrieval_service.py    # Hybrid retrieval
│   ├── conversation_context.py # Context-aware retrieval
│   ├── conversation_service.py # Persistent chat history
│   ├── streaming_service.py    # Streaming responses
│   ├── usage_service.py        # Usage tracking and limits
│   ├── evaluation/             # RAG benchmarking
│   ├── migrations/             # Database schema changes
│   ├── tests/
│   └── Dockerfile
├── frontend/
│   ├── app/                    # Next.js workspace and authentication UI
│   ├── public/
│   ├── package.json
│   └── Dockerfile
├── ci/                         # CI helpers and smoke tests
├── deploy/                     # AWS deployment and backup helpers
├── docs/screenshots/           # Application screenshots
├── docker-compose.yml          # Local development
├── docker-compose.ci.yml       # Isolated CI environment
├── docker-compose.aws.yml      # AWS demo environment
├── README.md
└── LICENSE
```

## Security and Limitations

- Cognito authentication and owner-scoped database operations are designed to separate users' workspaces.
- Upload, storage, request and AI-call limits help control resource consumption and external API usage.
- The demonstration uses HTTPS and a gateway with internal application and database services.
- Do not upload confidential, regulated or sensitive documents to the portfolio demo. With AI generation enabled, relevant excerpts are sent to the external model provider.
- Retrieval can miss evidence, OCR may introduce errors and an LLM may produce incomplete or incorrect answers. Verify important results against the source material.

## Future Improvements

The core portfolio project is deployed. Optional future work includes:

- Improving answer consistency and evaluating retrieval with more diverse documents.
- Adding document previews, structured extraction and report generation.
- Supporting larger workloads with background processing and scalable storage.
- Further hardening public access, automated deployment and operational monitoring.

## Developer & Maintainer

**Gunduboyina Sagar Reddy**  
Full Stack Developer | Generative AI Integration

[GitHub](https://github.com/sagar13m) · [LinkedIn](https://www.linkedin.com/in/gunduboyina-sagar-reddy/)

## License & Acknowledgments

Knowvia AI is distributed under the MIT License. It extends the MIT-licensed [rag-doc-assistant](https://github.com/ManideepKarre/rag-doc-assistant) project by Manideep Karre with a redesigned interface, authentication, advanced retrieval, persistent conversations, security controls, testing and cloud deployment.

Original copyright and permission notices must be retained in the [LICENSE](LICENSE) file.

---

**Knowvia AI — Making document knowledge accessible through artificial intelligence.**

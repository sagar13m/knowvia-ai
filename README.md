
# Knowvia AI

### Intelligent Knowledge Management Powered by Generative AI

Knowvia AI is a full-stack Generative AI platform designed to transform documents into accessible and searchable knowledge.

Using Retrieval-Augmented Generation (RAG), vector embeddings, semantic search, and Large Language Models (LLMs), Knowvia AI enables users to interact with documents through natural language and receive contextual answers with supporting source references.

The platform is being developed for individuals, researchers, professionals, and organizations looking to simplify document discovery, information retrieval, and knowledge management.

## Key Features

- Intelligent document processing
- Semantic document search
- Retrieval-Augmented Generation (RAG)
- Local vector embedding generation
- OpenAI-powered question answering
- Context-aware responses
- Supporting source references
- Extractive search without paid AI APIs
- REST API architecture
- Docker-based development environment

The backend supports PDF, DOCX, TXT, and Markdown documents. The current frontend supports PDF and TXT uploads.

## System Architecture

```mermaid
flowchart TD
    A[Next.js Frontend] --> B[FastAPI Backend]
    B --> C[Document Processing]
    C --> D[Text Chunking]
    D --> E[Vector Embeddings]
    E --> F[(PostgreSQL + pgvector)]
    B --> G[Semantic Retrieval]
    F --> G
    G --> H[Context Construction]
    H --> I[OpenAI LLM]
    I --> J[AI Response with Sources]
    J --> A
```

## How It Works

### Document Processing

Uploaded documents are processed to extract text and divided into overlapping chunks for efficient retrieval.

### Vector Embeddings

Document chunks are converted into 384-dimensional vectors using the all-MiniLM-L6-v2 Sentence Transformers model.

### Semantic Search

User queries are embedded and compared against stored document vectors using cosine similarity search.

### Retrieval-Augmented Generation

Relevant document context is retrieved from the vector database and passed to the language model for answer generation.

### Source References

AI responses are accompanied by document excerpts, enabling users to inspect the supporting information.

When an OpenAI API key is unavailable, the application returns relevant document excerpts instead of generated answers.

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, TypeScript |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| Vector Search | pgvector |
| ORM | SQLAlchemy |
| Data Validation | Pydantic |
| Generative AI | OpenAI API |
| Embeddings | Sentence Transformers |
| Infrastructure | Docker, Docker Compose |
| Version Control | Git, GitHub |

## Getting Started

### Prerequisites

- Git
- Docker Desktop
- Docker Compose
- OpenAI API key (optional)

### Installation

Clone the repository:

```bash
git clone https://github.com/sagar13m/knowvia-ai.git
cd knowvia-ai
```

### Environment Configuration

Create a `.env` file in the root directory:

```env
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4o-mini
NEXT_PUBLIC_API_URL=http://localhost:8000
```

Add a valid OpenAI API key to enable generative AI responses.

Do not commit API keys or sensitive environment variables.

### Start the Application

```bash
docker compose up --build
```

### Application Services

| Service | URL |
|---|---|
| Web Application | http://localhost:3000 |
| Backend API | http://localhost:8000 |
| Swagger API Documentation | http://localhost:8000/docs |
| Health Check | http://localhost:8000/health |

### Stop the Application

```bash
docker compose down
```

## REST API Reference

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Application health status |
| POST | `/documents/upload` | Upload and process documents |
| GET | `/documents` | Retrieve document list |
| DELETE | `/documents/{document_id}` | Delete a document |
| POST | `/ask` | Generate document-based answers |

### Example Query

```json
{
  "question": "What are the key findings in this document?",
  "top_k": 4
}
```

Full interactive API documentation is available through Swagger UI.

## Project Structure

```text
knowvia-ai/
├── backend/
│   ├── main.py
│   ├── models.py
│   ├── rag_core.py
│   ├── requirements.txt
│   ├── tests/
│   │   └── test_rag_core.py
│   ├── .dockerignore
│   └── Dockerfile
│
├── frontend/
│   ├── app/
│   │   ├── page.tsx
│   │   ├── layout.tsx
│   │   └── globals.css
│   ├── public/
│   ├── package.json
│   ├── .dockerignore
│   └── Dockerfile
│
├── docker-compose.yml
├── .gitignore
├── README.md
└── LICENSE
```

## Testing

Backend unit tests cover text chunking, input validation, and RAG prompt construction.

```bash
docker compose exec backend python -m pip install pytest
docker compose exec backend python -m pytest tests -v
```

## Development Roadmap

### Phase 1 - Core Architecture

- [x] Local development configuration
- [x] Docker containerization
- [x] PostgreSQL and pgvector integration
- [x] Document ingestion pipeline
- [x] Vector embedding generation
- [x] OpenAI integration
- [x] Core RAG functionality

### Phase 2 - User Experience

- [ ] Modern responsive SaaS dashboard
- [ ] Intelligent document management
- [ ] Duplicate document detection
- [ ] Multiple document selection
- [ ] Conversation history
- [ ] Real-time streaming responses
- [ ] Interactive source citations
- [ ] Document preview

### Phase 3 - Advanced Generative AI

- [ ] Hybrid search
- [ ] Semantic reranking
- [ ] OCR document processing
- [ ] Intelligent document summarization
- [ ] Document comparison
- [ ] Structured information extraction
- [ ] AI-powered report generation
- [ ] RAG evaluation and optimization

### Phase 4 - Enterprise Platform

- [ ] User authentication
- [ ] Multi-tenant workspaces
- [ ] Role-based access control
- [ ] Private document storage
- [ ] Asynchronous processing
- [ ] Usage analytics
- [ ] API rate limiting
- [ ] Security and privacy controls

### Phase 5 - Production Deployment

- [ ] Automated integration testing
- [ ] GitHub Actions CI/CD
- [ ] AWS cloud deployment
- [ ] Application monitoring
- [ ] Performance optimization
- [ ] Public beta release

## Project Status

Knowvia AI is under active development.

The core RAG pipeline and AI question-answering functionality are operational in the local development environment. Public deployment is planned following the implementation of authentication, document isolation, testing, and production security controls.

## Developer & Maintainer

**Gunduboyina Sagar Reddy**

Full Stack Developer | Generative AI Integration

- GitHub: https://github.com/sagar13m
- LinkedIn: https://www.linkedin.com/in/gunduboyina-sagar-reddy/

## License

Knowvia AI is distributed under the MIT License.

This project incorporates MIT-licensed open-source components. Original copyright and permission notices are preserved in the LICENSE file.

See [LICENSE](LICENSE) for details.

---

Knowvia AI - Making knowledge accessible through artificial intelligence.

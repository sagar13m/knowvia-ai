"""Knowvia AI API: authenticated document retrieval and saved chat history."""
import hashlib
import logging
import os
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from sentence_transformers import SentenceTransformer
from sqlalchemy import select, func, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from usage_service import (
    require_metered_user, require_ask_user, require_upload_user,
    get_usage, authorize_llm, llm_configured, ANSWER_MAX_TOKENS, ensure_storage_capacity, validate_usage_schema,
)
from quota_policy import bool_env
from request_safety import RequestSafetyMiddleware
from models import ChatTurn, Chunk, Conversation, Document, SessionLocal, engine, get_db, init_db
from schemas import AskRequest, AskResponse, DocumentOut, SourceOut, RetrievalMethod
from retrieval_service import retrieve_sources
from document_service import (
    extract_document, make_chunks, DocumentToolUnavailable,
    validate_filename,
    DocumentValidationError,
    MAX_FILE_SIZE,
)
from conversation_context import (
    MAX_HISTORY_TURNS, RetrievalQuery, build_retrieval_query,
    grounded_answer_messages, select_recent_history,
)
from streaming_service import stream_answer_events
from conversation_service import (
    router as conversation_router,
    get_owned_conversation,
    save_chat_turn,
)

from observability import METRICS, ObservabilityMiddleware, configure_logging, event, metrics_authorized

app = FastAPI(
    title="Knowvia AI",
    description="Generative AI knowledge management and document retrieval API.",
    version="1.9.0",
    docs_url="/docs" if bool_env("KNOWVIA_EXPOSE_API_DOCS", True) else None,
    redoc_url="/redoc" if bool_env("KNOWVIA_EXPOSE_API_DOCS", True) else None,
    openapi_url="/openapi.json" if bool_env("KNOWVIA_EXPOSE_API_DOCS", True) else None,
)

cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]
if "*" in cors_origins:
    raise RuntimeError("Use explicit CORS_ORIGINS; wildcard origins are not allowed.")
app.add_middleware(RequestSafetyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
    expose_headers=["Retry-After", "X-Request-ID"],
)
app.add_middleware(ObservabilityMiddleware)
app.include_router(conversation_router)

_embedding_model: Optional[SentenceTransformer] = None


def get_embedding_model() -> SentenceTransformer:
    global _embedding_model
    if _embedding_model is None:
        event("embedding_model_loading")
        _embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
    return _embedding_model


@app.on_event("startup")
def on_startup() -> None:
    configure_logging()
    try:
        init_db()
        validate_usage_schema()
    except Exception as exc:
        event("startup_failed", logging.ERROR, error_type=type(exc).__name__)
        raise
    event("startup_ready")


@app.get("/health")
def health():
    return {"status": "ok", "service": "Knowvia AI", "version": "1.9.0"}


@app.get("/ready", include_in_schema=False)
def readiness():
    # This is a DB/schema check only, not a model warmup, provider or Cognito check.
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET LOCAL statement_timeout = '2000ms'")
            conn.execute(text("SELECT 1"))
            conn.execute(text("SELECT subject, bucket, window_start, expires_at, used FROM knowvia_usage_counters LIMIT 0"))
        METRICS.readiness(True)
        return {"status": "ready"}
    except SQLAlchemyError:
        METRICS.readiness(False)
        return JSONResponse({"status": "not_ready"}, status_code=503)


@app.get("/metrics", include_in_schema=False)
def metrics(request: Request):
    # Disabled by default; even an authenticated app user cannot access operator metrics.
    if not metrics_authorized(request.headers.get("authorization", "")):
        raise HTTPException(status_code=404, detail="Not found")
    return Response(METRICS.render(), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    # Starlette's outer error handler runs after our middleware unwinds.
    # Preserve the correlation ID and security headers for unexpected 500s.
    headers = {
        "Cache-Control": "no-store, no-transform", "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    }
    rid = getattr(request.state, "request_id", None)
    if rid:
        headers["X-Request-ID"] = rid
    origin = request.headers.get("origin")
    if origin in cors_origins:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Expose-Headers"] = "Retry-After, X-Request-ID"
        headers["Vary"] = "Origin"
    return JSONResponse({"detail": "Internal server error"}, status_code=500, headers=headers)


@app.get("/auth/me")
def get_authenticated_user(user_sub: str = Depends(require_metered_user)):
    return {"authenticated": True, "user_id": user_sub}


@app.get("/usage")
def usage(user_sub: str = Depends(require_metered_user)):
    return get_usage(user_sub)


@app.post("/documents/upload", response_model=DocumentOut)
def upload_document(
    file: UploadFile,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_upload_user),
):
    try:
        filename = validate_filename(file.filename or "untitled")
        raw = file.file.read(MAX_FILE_SIZE + 1)
        if not raw:
            raise DocumentValidationError("The uploaded document is empty.")
        if len(raw) > MAX_FILE_SIZE:
            raise DocumentValidationError("Maximum supported file size is 10 MB.")
    except DocumentValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    # A renamed copy has identical bytes, so it has the same fingerprint.
    fingerprint = hashlib.sha256(raw).hexdigest()
    existing = db.execute(
        select(Document.id).where(
            Document.owner_sub == user_sub,
            Document.content_sha256 == fingerprint,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="This file already exists in your workspace.")
    # Do not keep a database transaction open during text extraction/embedding.
    db.rollback()
    try:
        extracted = extract_document(filename, raw)
    except DocumentValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    except DocumentToolUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None

    chunks = make_chunks(extracted)
    if not chunks:
        raise HTTPException(status_code=400, detail="No usable text chunks were found.")

    try:
        ensure_storage_capacity(db, user_sub, len(chunks))
        db.rollback()  # no database transaction during model inference
        embeddings = get_embedding_model().encode([chunk.text for chunk in chunks], normalize_embeddings=True)
        ensure_storage_capacity(db, user_sub, len(chunks), lock=True)
        document = Document(
            filename=filename, owner_sub=user_sub, content_sha256=fingerprint,
            page_count=extracted.page_count, ocr_page_count=extracted.ocr_page_count,
            unindexed_page_count=extracted.unindexed_page_count
        )
        db.add(document)
        db.flush()

        for index, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
            db.add(Chunk(
                document_id=document.id,
                chunk_index=index,
                content=chunk.text,
                page_number=chunk.page_number, extraction_method=chunk.extraction_method,
                embedding=embedding.tolist(),
            ))

        document_id = document.id
        db.commit()
        event("document_indexed")
        return DocumentOut(
            id=document_id, filename=filename, chunk_count=len(chunks),
            page_count=extracted.page_count, ocr_page_count=extracted.ocr_page_count,
            unindexed_page_count=extracted.unindexed_page_count,
        )
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        # Concurrent identical uploads may both pass the initial lookup.
        # The unique index is the final guard against duplicate records.
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_documents_owner_content_sha256":
            raise HTTPException(status_code=409, detail="This file already exists in your workspace.") from None
        event("document_indexing_integrity_error", logging.ERROR)
        raise HTTPException(status_code=500, detail="Unable to process the document.") from None
    except Exception as exc:
        db.rollback()
        event("document_indexing_failed", logging.ERROR, error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="Unable to process the document.") from None


@app.get("/documents", response_model=List[DocumentOut])
def list_documents(
    db: Session = Depends(get_db), user_sub: str = Depends(require_metered_user)
):
    # Count chunks inside PostgreSQL instead of loading all text and vectors.
    documents = db.execute(
        select(Document, func.count(Chunk.id).label("chunk_count"))
        .outerjoin(Chunk, Chunk.document_id == Document.id)
        .where(Document.owner_sub == user_sub)
        .group_by(Document.id)
        .order_by(Document.id.desc())
    ).all()
    return [
        DocumentOut(
            id=d.id, filename=d.filename, chunk_count=chunk_count,
            page_count=d.page_count, ocr_page_count=d.ocr_page_count,
            unindexed_page_count=d.unindexed_page_count,
        )
        for d, chunk_count in documents
    ]


@app.delete("/documents/{document_id}")
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_metered_user),
):
    document = db.execute(
        select(Document).where(
            Document.id == document_id, Document.owner_sub == user_sub
        )
    ).scalar_one_or_none()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")

    try:
        db.delete(document)
        db.commit()
    except Exception as exc:
        db.rollback()
        event("document_deletion_failed", logging.ERROR, error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="Unable to delete the document.") from None

    return {"status": "deleted", "id": document_id}


def load_rewrite_history(
    db: Session, conversation_id: int, user_sub: str,
    document_ids: list[int] | None,
):
    # Query server-side history only, and retain the owner filter even after
    # get_owned_conversation has verified this conversation.
    rows = db.execute(
        select(ChatTurn.question, ChatTurn.response)
        .join(Conversation, ChatTurn.conversation_id == Conversation.id)
        .where(Conversation.owner_sub == user_sub, Conversation.id == conversation_id)
        .order_by(ChatTurn.id.desc())
        .limit(MAX_HISTORY_TURNS)
    ).all()

    # Previous answer text is usable for disambiguation only when every source
    # still belongs to a currently authorized document in the current scope.
    source_ids = set()
    for _, response in rows:
        if not isinstance(response, dict) or not isinstance(response.get("sources"), list):
            continue
        for source in response["sources"]:
            if isinstance(source, dict) and type(source.get("document_id")) is int:
                source_ids.add(source["document_id"])
    if document_ids is not None:
        source_ids.intersection_update(document_ids)
    available = set()
    if source_ids:
        available = set(db.execute(
            select(Document.id).where(
                Document.owner_sub == user_sub, Document.id.in_(source_ids)
            )
        ).scalars().all())
    return select_recent_history(rows, document_ids, available)


def rewrite_with_openai(messages: list[dict[str, str]], user_sub: str) -> str | None:
    # First questions do not need rewriting; each actual paid attempt reserves
    # its own user + service quota. Budget denial switches to local heuristic.
    if not authorize_llm(user_sub):
        return None
    try:
        from openai import OpenAI

        with OpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=15.0, max_retries=0) as client:
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=messages,
                temperature=0.0,
                max_tokens=256,
            )
        choice = response.choices[0]
        if choice.finish_reason != "stop":
            return None
        return choice.message.content
    except Exception as exc:
        event("rewrite_unavailable", logging.WARNING, error_type=type(exc).__name__)
        return None


def prepare_question(
    payload: AskRequest, db: Session, user_sub: str,
) -> tuple[RetrievalQuery, list[SourceOut], RetrievalMethod]:
    # Reject inaccessible conversations before running retrieval or an LLM call.
    if payload.conversation_id is not None:
        get_owned_conversation(db, payload.conversation_id, user_sub)

    # An explicit scope is never broadened into all documents. Check every
    # requested ID against the authenticated owner before computing embeddings.
    if payload.document_ids is not None:
        owned_ids = set(db.execute(
            select(Document.id).where(
                Document.owner_sub == user_sub,
                Document.id.in_(payload.document_ids),
            )
        ).scalars().all())
        if owned_ids != set(payload.document_ids):
            raise HTTPException(
                status_code=404, detail="One or more selected documents are unavailable."
            )

    history = []
    if payload.conversation_id is not None:
        history = load_rewrite_history(
            db, payload.conversation_id, user_sub, payload.document_ids
        )

    # Release the DB transaction before external rewriting or model computation.
    db.rollback()
    retrieval_query = build_retrieval_query(
        payload.question, history,
        rewrite=(lambda messages: rewrite_with_openai(messages, user_sub)) if llm_configured() else None,
    )
    question_embedding = get_embedding_model().encode(
        retrieval_query.text, normalize_embeddings=True
    ).tolist()

    sources, method = retrieve_sources(
        db=db, user_sub=user_sub, document_ids=payload.document_ids,
        original_query=payload.question, retrieval_query=retrieval_query.text,
        question_embedding=question_embedding, top_k=payload.top_k,
    )

    METRICS.retrieved(method if sources else "no_sources")
    if not sources:
        raise HTTPException(
            status_code=404,
            detail=("No searchable text found in the selected documents."
                    if payload.document_ids is not None
                    else "Upload a document before asking questions."),
        )

    return retrieval_query, sources, method


@app.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_ask_user),
):
    # Preserve the original non-streaming API for existing API consumers.
    retrieval_query, sources, method = prepare_question(payload, db, user_sub)
    answer, used_llm = generate_answer(
        payload.question, retrieval_query, [source.excerpt for source in sources], user_sub
    )
    return save_chat_turn(
        db=db,
        user_sub=user_sub,
        question=payload.question,
        answer=AskResponse(
            answer=answer, sources=sources, used_llm=used_llm,
            document_ids=payload.document_ids,
            retrieval_query=retrieval_query.text,
            query_rewrite_method=retrieval_query.method,
            retrieval_method=method,
        ),
        conversation_id=payload.conversation_id,
    )


async def openai_answer_tokens(question: str, query: RetrievalQuery, excerpts: list[str]):
    """Use an asynchronous provider stream so a cancelled response can close it."""
    from openai import AsyncOpenAI

    finish_reason = None
    async with AsyncOpenAI(
        api_key=os.environ["OPENAI_API_KEY"], timeout=30.0, max_retries=0
    ) as client:
        stream = await client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            messages=grounded_answer_messages(question, query, excerpts),
            temperature=0.2,
            max_tokens=ANSWER_MAX_TOKENS,
            stream=True,
        )
        async with stream:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.delta.content:
                    yield choice.delta.content
                if choice.finish_reason is not None:
                    finish_reason = choice.finish_reason
    # Reject truncation, filtering or an abruptly closed provider stream.
    if finish_reason != "stop":
        raise RuntimeError("Model stream ended without normal completion")


def save_stream_turn(
    payload: AskRequest, user_sub: str, response: AskResponse,
) -> AskResponse:
    # A request-scoped yield dependency may be closed before StreamingResponse
    # finishes (depending on FastAPI version). Open a fresh session for commit.
    with SessionLocal() as db:
        return save_chat_turn(
            db=db, user_sub=user_sub, question=payload.question,
            answer=response, conversation_id=payload.conversation_id,
        )


@app.post("/ask/stream", response_class=StreamingResponse, tags=["Streaming"])
def ask_question_stream(
    payload: AskRequest,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_ask_user),
):
    # Ownership/validation and retrieval finish before streaming starts. Invalid
    # requests still get standard HTTP errors, not a successful 200 stream.
    query, sources, method = prepare_question(payload, db, user_sub)
    base = AskResponse(
        answer="", sources=sources, used_llm=False,
        document_ids=payload.document_ids,
        retrieval_query=query.text, query_rewrite_method=query.method,
        retrieval_method=method,
    )

    def tokens():
        return openai_answer_tokens(payload.question, query, [source.excerpt for source in sources])

    async def persist(response: AskResponse) -> AskResponse:
        return await run_in_threadpool(save_stream_turn, payload, user_sub, response)

    return StreamingResponse(
        stream_answer_events(base, tokens if authorize_llm(user_sub) else None, persist),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


def generate_answer(
    question: str, retrieval_query: RetrievalQuery, context_chunks: List[str], user_sub: str
) -> tuple[str, bool]:
    fallback = "\n\n".join(context_chunks[:2])
    if not authorize_llm(user_sub):
        return fallback, False

    try:
        from openai import OpenAI

        with OpenAI(
            api_key=os.environ["OPENAI_API_KEY"], timeout=30.0, max_retries=0
        ) as client:
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=grounded_answer_messages(question, retrieval_query, context_chunks),
                temperature=0.2,
                max_tokens=ANSWER_MAX_TOKENS,
            )

        choice = response.choices[0]
        answer = choice.message.content
        if choice.finish_reason == "stop" and answer and answer.strip():
            return answer.strip(), True
    except Exception as exc:
        event("answer_generation_failed", logging.WARNING, error_type=type(exc).__name__)

    return fallback, False

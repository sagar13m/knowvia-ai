"""Knowvia AI API: authenticated document retrieval and saved chat history."""
import hashlib
import logging
import os
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from sentence_transformers import SentenceTransformer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth import require_user
from models import ChatTurn, Chunk, Conversation, Document, get_db, init_db
from schemas import AskRequest, AskResponse, DocumentOut, SourceOut
from document_service import (
    extract_document_text,
    validate_filename,
    DocumentValidationError,
    MAX_FILE_SIZE,
)
from rag_core import chunk_text
from conversation_context import (
    MAX_HISTORY_TURNS, RetrievalQuery, build_retrieval_query,
    grounded_answer_messages, select_recent_history,
)
from conversation_service import (
    router as conversation_router,
    get_owned_conversation,
    save_chat_turn,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("knowvia")

app = FastAPI(
    title="Knowvia AI",
    description="Generative AI knowledge management and document retrieval API.",
    version="1.3.0",
)

cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
app.include_router(conversation_router)

_embedding_model: Optional[SentenceTransformer] = None


def get_embedding_model() -> SentenceTransformer:
    global _embedding_model
    if _embedding_model is None:
        logger.info("Loading embedding model")
        _embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
    return _embedding_model


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    logger.info("Knowvia AI backend started")


@app.get("/health")
def health():
    return {"status": "ok", "service": "Knowvia AI", "version": "1.3.0"}


@app.get("/auth/me")
def get_authenticated_user(user_sub: str = Depends(require_user)):
    return {"authenticated": True, "user_id": user_sub}


@app.post("/documents/upload", response_model=DocumentOut)
def upload_document(
    file: UploadFile,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_user),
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
        text = extract_document_text(filename, raw)
    except DocumentValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    chunks = chunk_text(text)
    if not chunks:
        raise HTTPException(status_code=400, detail="No usable text chunks were found.")

    try:
        embeddings = get_embedding_model().encode(chunks, normalize_embeddings=True)
        document = Document(
            filename=filename, owner_sub=user_sub, content_sha256=fingerprint
        )
        db.add(document)
        db.flush()

        for index, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
            db.add(Chunk(
                document_id=document.id,
                chunk_index=index,
                content=chunk,
                embedding=embedding.tolist(),
            ))

        document_id = document.id
        db.commit()
        logger.info("Document indexed: id=%s, chunks=%s", document_id, len(chunks))
        return DocumentOut(id=document_id, filename=filename, chunk_count=len(chunks))
    except IntegrityError as exc:
        db.rollback()
        # Concurrent identical uploads may both pass the initial lookup.
        # The unique index is the final guard against duplicate records.
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_documents_owner_content_sha256":
            raise HTTPException(status_code=409, detail="This file already exists in your workspace.") from None
        logger.error("Document indexing integrity error")
        raise HTTPException(status_code=500, detail="Unable to process the document.") from None
    except Exception as exc:
        db.rollback()
        logger.error("Document indexing failed: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Unable to process the document.") from None


@app.get("/documents", response_model=List[DocumentOut])
def list_documents(
    db: Session = Depends(get_db), user_sub: str = Depends(require_user)
):
    documents = db.execute(
        select(Document)
        .where(Document.owner_sub == user_sub)
        .order_by(Document.id.desc())
    ).scalars().all()
    return [
        DocumentOut(id=d.id, filename=d.filename, chunk_count=len(d.chunks))
        for d in documents
    ]


@app.delete("/documents/{document_id}")
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_user),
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
        logger.error("Document deletion failed: %s", type(exc).__name__)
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


def rewrite_with_openai(messages: list[dict[str, str]]) -> str | None:
    # The first question in a conversation does not call this function.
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
        logger.warning("Conversation query rewriting unavailable: %s", type(exc).__name__)
        return None


@app.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    db: Session = Depends(get_db),
    user_sub: str = Depends(require_user),
):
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
        rewrite=rewrite_with_openai if os.getenv("OPENAI_API_KEY") else None,
    )
    question_embedding = get_embedding_model().encode(
        retrieval_query.text, normalize_embeddings=True
    ).tolist()

    distance = Chunk.embedding.cosine_distance(question_embedding)
    statement = (
        select(Chunk, Document, distance.label("distance"))
        .join(Document, Chunk.document_id == Document.id)
        .where(Document.owner_sub == user_sub)
    )
    if payload.document_ids is not None:
        statement = statement.where(Document.id.in_(payload.document_ids))
    results = db.execute(
        statement.order_by(distance, Chunk.id).limit(payload.top_k)
    ).all()

    if not results:
        raise HTTPException(
            status_code=404,
            detail=("No searchable text found in the selected documents."
                    if payload.document_ids is not None
                    else "Upload a document before asking questions."),
        )

    sources = [
        SourceOut(
            document=document.filename,
            document_id=document.id,
            chunk_index=chunk.chunk_index,
            excerpt=chunk.content,
            similarity=round(max(0.0, min(1.0, 1 - dist)), 4),
        )
        for chunk, document, dist in results
    ]

    # Materialize only the required result data and release the database
    # transaction before the potentially slow external model call.
    db.rollback()
    answer, used_llm = generate_answer(
        payload.question, retrieval_query, [source.excerpt for source in sources]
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
        ),
        conversation_id=payload.conversation_id,
    )


def generate_answer(
    question: str, retrieval_query: RetrievalQuery, context_chunks: List[str]
) -> tuple[str, bool]:
    fallback = "\n\n".join(context_chunks[:2])
    if not os.getenv("OPENAI_API_KEY"):
        return fallback, False

    try:
        from openai import OpenAI

        with OpenAI(
            api_key=os.environ["OPENAI_API_KEY"], timeout=30.0, max_retries=1
        ) as client:
            response = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                messages=grounded_answer_messages(question, retrieval_query, context_chunks),
                temperature=0.2,
            )

        answer = response.choices[0].message.content
        if answer and answer.strip():
            return answer.strip(), True
    except Exception as exc:
        logger.warning("AI answer generation failed: %s", type(exc).__name__)

    return fallback, False

"""Owner-scoped semantic + English full-text search with optional reranking."""
import logging
import math
import os
from threading import Lock
from typing import Literal

from sqlalchemy import func, literal_column, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from hybrid_rank import keyword_query, reciprocal_rank_fusion, reorder_by_model_scores
from models import Chunk, Document
from schemas import RetrievalMethod, SourceOut

logger = logging.getLogger("knowvia.retrieval")
_RERANKER = None
_RERANKER_FAILED = False
_MODEL_LOCK = Lock()

# Evaluation-only mode override. Normal API calls omit it and preserve existing behavior.
RetrievalMode = Literal["semantic", "hybrid_rrf", "hybrid_rrf_cross_encoder"]


def _scope(statement, user_sub: str, document_ids: list[int] | None):
    # Every query, including the final hydration query, applies the same
    # server-verified owner and optional document selection.
    statement = statement.join(Document, Chunk.document_id == Document.id).where(
        Document.owner_sub == user_sub
    )
    if document_ids is not None:
        statement = statement.where(Document.id.in_(document_ids))
    return statement


def _score_pairs(query: str, passages: list[str], enabled: bool | None = None) -> list[float] | None:
    global _RERANKER, _RERANKER_FAILED
    if enabled is None:
        enabled = os.getenv("RAG_RERANKER_ENABLED", "false").strip().lower() in {"1", "true", "yes"}
    if not enabled:
        return None
    # Serialize model initialization and prediction; avoid concurrent,
    # expensive CPU inference. Failure leaves the rank-fusion path usable.
    with _MODEL_LOCK:
        if _RERANKER_FAILED:
            return None
        try:
            if _RERANKER is None:
                from sentence_transformers import CrossEncoder
                model = os.getenv("RAG_RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
                logger.info("Loading local cross-encoder reranker")
                _RERANKER = CrossEncoder(model, device="cpu", max_length=512)
            scores = _RERANKER.predict(
                [(query, passage) for passage in passages],
                batch_size=8, show_progress_bar=False,
            )
            return [float(score) for score in scores]
        except Exception as exc:
            _RERANKER_FAILED = True
            logger.warning("Cross-encoder unavailable until backend restart: %s", type(exc).__name__)
            return None


def retrieve_sources(
    db: Session, user_sub: str, document_ids: list[int] | None,
    original_query: str, retrieval_query: str, question_embedding: list[float],
    top_k: int,
    mode: RetrievalMode | None = None,
) -> tuple[list[SourceOut], RetrievalMethod]:
    """Retrieve two bounded candidate lists, fuse ranks, and optionally rerank.

    No LLM calls are made here; release the DB transaction before local
    cross-encoder inference. The lexical path can fail independently.
    """
    candidate_limit = max(20, top_k * 4)
    distance = Chunk.embedding.cosine_distance(question_embedding)
    semantic_stmt = _scope(select(Chunk.id), user_sub, document_ids).order_by(
        distance.asc().nulls_last(), Chunk.id
    ).limit(candidate_limit)
    semantic_ids = list(db.execute(semantic_stmt).scalars())

    keyword_ids: list[int] = []
    terms = keyword_query(original_query, retrieval_query) if mode != "semantic" else ""
    if terms:
        # Fixed regconfig matches the expression GIN index in migration 004.
        # The tsquery string is a bound SQL parameter, not SQL interpolation.
        config = literal_column("'english'::regconfig")
        vector = func.to_tsvector(config, Chunk.content)
        query = func.to_tsquery(config, terms)
        statement = _scope(select(Chunk.id), user_sub, document_ids).where(
            vector.op("@@")(query)
        ).order_by(func.ts_rank_cd(vector, query).desc(), Chunk.id).limit(candidate_limit)
        try:
            with db.begin_nested():
                keyword_ids = list(db.execute(statement).scalars())
        except SQLAlchemyError as exc:
            logger.warning("Keyword retrieval unavailable; using semantic search: %s", type(exc).__name__)

    fused = reciprocal_rank_fusion(semantic_ids, keyword_ids)
    method: RetrievalMethod = "hybrid_rrf" if keyword_ids else "semantic"
    if not fused:
        db.rollback()
        return [], method

    # Hydrate only the bounded union. Repeat owner/scope filters so deleted or
    # inaccessible rows between queries are not returned to the caller.
    details = _scope(select(
        Chunk.id, Chunk.chunk_index, Chunk.content, Chunk.page_number, Chunk.extraction_method,
        Document.id.label("document_id"), Document.filename,
        distance.label("distance"),
    ), user_sub, document_ids).where(Chunk.id.in_([r.chunk_id for r in fused]))
    rows = {row.id: row for row in db.execute(details).all()}
    db.rollback()

    fused = [row for row in fused if row.chunk_id in rows]
    if not fused:
        return [], method
    # Bound CPU work to the top fused candidates; no separate model download
    # or paid API is needed for the default rank-fusion path.
    rerank_candidates = fused[:max(20, top_k)]
    reranker_enabled = None if mode is None else mode == "hybrid_rrf_cross_encoder"
    scores = _score_pairs(retrieval_query, [rows[r.chunk_id].content for r in rerank_candidates], reranker_enabled)
    score_by_id = {}
    if scores is not None:
        try:
            ranked = reorder_by_model_scores(rerank_candidates, scores)
            fused = [candidate for candidate, _ in ranked]
            score_by_id = {candidate.chunk_id: score for candidate, score in ranked}
            method = "hybrid_rrf_cross_encoder" if keyword_ids else "semantic_cross_encoder"
        except (ValueError, TypeError, OverflowError) as exc:
            logger.warning("Invalid reranker result; preserving original ranking: %s", type(exc).__name__)

    sources = []
    for candidate in fused[:top_k]:
        row = rows[candidate.chunk_id]
        # Preserve the earlier API's clipped [0,1] cosine similarity display.
        # This is not a probability of correctness (negative cosines clip to 0).
        d = float(row.distance) if row.distance is not None else math.nan
        similarity = round(max(0.0, min(1.0, 1.0 - d)), 4) if math.isfinite(d) else 0.0
        sources.append(SourceOut(
            document=row.filename, document_id=row.document_id,
            chunk_index=row.chunk_index, excerpt=row.content, similarity=similarity,
            page_number=row.page_number, extraction_method=row.extraction_method,
            match_type=candidate.match_type,
            semantic_rank=candidate.semantic_rank, keyword_rank=candidate.keyword_rank,
            fusion_score=candidate.fusion_score,
            reranker_score=score_by_id.get(candidate.chunk_id),
        ))
    return sources, method

"""NDJSON answer streaming protocol and commit-on-completion orchestration."""
import asyncio
import json
import logging
from contextlib import aclosing
from typing import AsyncGenerator, Awaitable, Callable

from schemas import AskResponse

logger = logging.getLogger("knowvia.streaming")
MAX_ANSWER_CHARS = 60_000


def event_line(kind: str, **fields) -> str:
    """Each event occupies exactly one UTF-8 JSON line, including text newlines."""
    return json.dumps({"type": kind, **fields}, ensure_ascii=False) + "\n"


async def stream_answer_events(
    base: AskResponse,
    token_stream: Callable[[], AsyncGenerator[str, None]] | None,
    persist: Callable[[AskResponse], Awaitable[AskResponse]],
) -> AsyncGenerator[str, None]:
    """Yield metadata, answer text, then a committed response or explicit error.

    A provider error before text permits extractive fallback. Once any model text
    has been emitted, a failure must not mix that text with fallback excerpts or
    persist it as a completed answer. Cancellation is deliberately not swallowed.
    """
    yield event_line(
        "meta",
        sources=[source.model_dump(mode="json") for source in base.sources],
        document_ids=base.document_ids,
        retrieval_query=base.retrieval_query,
        query_rewrite_method=base.query_rewrite_method,
        retrieval_method=base.retrieval_method,
    )
    parts: list[str] = []
    count = 0
    used_llm = False
    if token_stream is not None:
        try:
            async with aclosing(token_stream()) as tokens:
                async for text in tokens:
                    if not text:
                        continue
                    count += len(text)
                    if count > MAX_ANSWER_CHARS:
                        raise ValueError("Answer exceeds stream length limit")
                    parts.append(text)
                    yield event_line("delta", text=text)
            if not "".join(parts).strip():
                raise ValueError("Model returned no answer text")
            used_llm = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Answer stream interrupted: %s", type(exc).__name__)
            if parts:
                yield event_line("error", message="Generation was interrupted. The partial answer was not saved.")
                return

    if not used_llm:
        # Emit the real retrieved text, not simulated typing, when no model is available.
        fallback = "\n\n".join(source.excerpt for source in base.sources[:2]).strip()
        if not fallback:
            yield event_line("error", message="No answer could be generated from the retrieved documents.")
            return
        parts = [fallback]
        yield event_line("delta", text=fallback)

    answer = "".join(parts).strip()
    final = base.model_copy(update={"answer": answer, "used_llm": used_llm})
    try:
        # Give cancellation a scheduling checkpoint before the database commit.
        await asyncio.sleep(0)
        saved = await persist(final)
        if not saved.conversation_id or not saved.turn_id:
            raise ValueError("Missing persisted conversation identifiers")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Stream persistence failed: %s", type(exc).__name__)
        yield event_line("error", message="Could not confirm the answer was saved. Refresh your conversation history before retrying.")
        return

    # The browser must not treat an answer as saved until this terminal event.
    yield event_line("done", response=saved.model_dump(mode="json"))

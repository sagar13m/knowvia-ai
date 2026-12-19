/** Authenticated POST streaming transport. Handles arbitrary HTTP/UTF-8 splits. */
export type SourceOut = {
  document: string;
  document_id?: number | null;
  chunk_index: number;
  excerpt: string;
  similarity?: number;
  page_number?: number | null;
  extraction_method?: "pdf_text" | "ocr" | "text" | null;
  match_type?: "semantic" | "keyword" | "both" | null;
  semantic_rank?: number | null;
  keyword_rank?: number | null;
  fusion_score?: number | null;
  reranker_score?: number | null;
};
export type RetrievalMethod = "semantic" | "hybrid_rrf" | "semantic_cross_encoder" | "hybrid_rrf_cross_encoder";
export type AskResponse = {
  answer: string;
  sources: SourceOut[];
  used_llm: boolean;
  document_ids?: number[] | null;
  retrieval_query?: string | null;
  query_rewrite_method?: "direct" | "llm" | "heuristic";
  retrieval_method?: RetrievalMethod;
  conversation_id?: number | null;
  turn_id?: number | null;
};
export type StreamMeta = Pick<AskResponse, "sources" | "document_ids" | "retrieval_query" | "query_rewrite_method" | "retrieval_method">;
export type StreamDraft = StreamMeta & { answer: string };
type Callbacks = { onMeta: (meta: StreamMeta) => void; onDelta: (text: string) => void };
const MAX_LINE_CHARS = 1_000_000;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function isSources(value: unknown): value is SourceOut[] {
  return Array.isArray(value) && value.every(source => isRecord(source) &&
    typeof source.document === "string" && typeof source.chunk_index === "number" && typeof source.excerpt === "string" &&
    (source.page_number == null || isPositiveId(source.page_number)) &&
    (source.extraction_method == null || source.extraction_method === "pdf_text" || source.extraction_method === "ocr" || source.extraction_method === "text"));
}
function isPositiveId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}
function parseMeta(data: Record<string, unknown>): StreamMeta {
  if (!isSources(data.sources)) throw new Error("Invalid source metadata in the answer stream.");
  const document_ids = data.document_ids;
  if (document_ids !== undefined && document_ids !== null && (!Array.isArray(document_ids) || !document_ids.every(isPositiveId))) {
    throw new Error("Invalid document scope in the answer stream.");
  }
  const method = data.query_rewrite_method;
  const retrieval = data.retrieval_method;
  return {
    sources: data.sources,
    document_ids: document_ids as number[] | null | undefined,
    retrieval_query: typeof data.retrieval_query === "string" ? data.retrieval_query : null,
    query_rewrite_method: method === "llm" || method === "heuristic" ? method : "direct",
    retrieval_method: retrieval === "hybrid_rrf" || retrieval === "semantic_cross_encoder" || retrieval === "hybrid_rrf_cross_encoder" ? retrieval : "semantic",
  };
}
function parseDone(value: unknown): AskResponse {
  if (!isRecord(value) || typeof value.answer !== "string" || !value.answer.trim() ||
    typeof value.used_llm !== "boolean" || !isPositiveId(value.conversation_id) || !isPositiveId(value.turn_id)) {
    throw new Error("The server did not confirm a saved answer.");
  }
  return { ...parseMeta(value), answer: value.answer, used_llm: value.used_llm, conversation_id: value.conversation_id, turn_id: value.turn_id };
}

export async function readAskStream(response: Response, callbacks: Callbacks): Promise<AskResponse> {
  if (!response.ok || !response.body || !response.headers.get("content-type")?.includes("application/x-ndjson")) {
    throw new Error("The streaming API is unavailable. Verify the backend update.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "";
  let sawMeta = false;
  let ended = false;

  function consumeLine(raw: string): AskResponse | null {
    if (!raw.trim()) return null;
    if (raw.length > MAX_LINE_CHARS) throw new Error("An answer stream event was too large.");
    const event: unknown = JSON.parse(raw);
    if (!isRecord(event) || typeof event.type !== "string") throw new Error("Invalid answer stream event.");
    if (event.type === "error") throw new Error(typeof event.message === "string" ? event.message : "Generation failed.");
    if (event.type === "meta" && !sawMeta) {
      sawMeta = true;
      callbacks.onMeta(parseMeta(event));
      return null;
    }
    if (!sawMeta) throw new Error("Missing answer stream metadata.");
    if (event.type === "delta" && typeof event.text === "string") {
      callbacks.onDelta(event.text);
      return null;
    }
    if (event.type === "done") return parseDone(event.response);
    throw new Error("Unexpected answer stream event.");
  }

  try {
    while (true) {
      const next = await reader.read();
      if (next.done) {
        ended = true;
        buffer += decoder.decode();
      } else {
        buffer += decoder.decode(next.value, { stream: true });
      }
      let newline: number;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        const final = consumeLine(line);
        if (final) return final;
      }
      if (buffer.length > MAX_LINE_CHARS) throw new Error("An answer stream event was too large.");
      if (ended) {
        if (buffer.trim()) {
          const final = consumeLine(buffer);
          if (final) return final;
        }
        throw new Error("The connection closed before saving was confirmed. Refresh conversation history before retrying.");
      }
    }
  } finally {
    if (!ended) {
      // Release the network stream when a terminal event, cancellation, or error occurs.
      try { await reader.cancel(); } catch { /* Already closed or aborted. */ }
    }
    reader.releaseLock();
  }
}

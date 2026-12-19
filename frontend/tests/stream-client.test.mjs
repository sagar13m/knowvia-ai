import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

// Node 24 runs the source directly. On the project's Node 20, transpile the
// small TypeScript transport in memory using the already-installed TypeScript.
let readAskStream;
try {
  ({ readAskStream } = await import('../app/stream-client.ts'));
} catch (err) {
  if (err.code !== 'ERR_UNKNOWN_FILE_EXTENSION' && err.code !== 'ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX') throw err;
  const ts = (await import('typescript')).default;
  const source = await readFile(new URL('../app/stream-client.ts', import.meta.url), 'utf8');
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  ({ readAskStream } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`));
}
const meta = { type: 'meta', sources: [], document_ids: [1], query_rewrite_method: 'direct' };
const done = { type: 'done', response: { answer: 'Mumbai 🌊\n₹450', sources: [], used_llm: true, conversation_id: 2, turn_id: 3 } };
function response(events, split = 999999) {
  const encoded = new TextEncoder().encode(events.map(e => JSON.stringify(e) + '\n').join(''));
  let offset = 0;
  return new Response(new ReadableStream({ pull(controller) {
    if (offset >= encoded.length) controller.close();
    else { controller.enqueue(encoded.slice(offset, offset + split)); offset += split; }
  } }), { headers: { 'Content-Type': 'application/x-ndjson' } });
}
function callbacks() {
  const seen = { meta: [], text: '' };
  return { seen, handlers: { onMeta: m => seen.meta.push(m), onDelta: t => { seen.text += t; } } };
}
test('single-byte chunks correctly decode emoji, unicode, and split JSON', async () => {
  const { seen, handlers } = callbacks();
  const result = await readAskStream(response([meta, { type: 'delta', text: 'Mumbai 🌊\n' }, { type: 'delta', text: '₹450' }, done], 1), handlers);
  assert.equal(seen.text, done.response.answer);
  assert.deepEqual(seen.meta[0].document_ids, [1]);
  assert.equal(result.turn_id, 3);
});
test('coalesced chunks work', async () => {
  const { seen, handlers } = callbacks();
  await readAskStream(response([meta, { type: 'delta', text: 'A' }, { type: 'delta', text: 'B' }, done]), handlers);
  assert.equal(seen.text, 'AB');
});
test('error terminates without a saved result', async () => {
  const { handlers } = callbacks();
  await assert.rejects(readAskStream(response([meta, { type: 'delta', text: 'partial' }, { type: 'error', message: 'interrupted' }]), handlers), /interrupted/);
});
test('missing done or committed IDs is rejected', async () => {
  const { handlers } = callbacks();
  await assert.rejects(readAskStream(response([meta, { type: 'delta', text: 'partial' }]), handlers), /closed before saving/);
  await assert.rejects(readAskStream(response([meta, { type: 'done', response: { ...done.response, turn_id: null } }]), handlers), /confirm a saved answer/);
});
test('wrong content type or out of order stream is rejected', async () => {
  const { handlers } = callbacks();
  await assert.rejects(readAskStream(new Response('{}'), handlers), /streaming API/);
  await assert.rejects(readAskStream(response([{ type: 'delta', text: 'A' }, done]), handlers), /Missing answer stream metadata/);
});
test('hybrid and reranker metadata survive streaming and saved response parsing', async () => {
  const { seen, handlers } = callbacks();
  const source = { document: 'policy.txt', document_id: 1, chunk_index: 0, excerpt: 'ZXQ914', match_type: 'keyword', keyword_rank: 1, semantic_rank: null };
  const method = 'hybrid_rrf_cross_encoder';
  const result = await readAskStream(response([
    { ...meta, sources: [source], retrieval_method: method },
    { type: 'delta', text: 'answer' },
    { ...done, response: { ...done.response, sources: [source], retrieval_method: method } },
  ]), handlers);
  assert.equal(seen.meta[0].retrieval_method, method);
  assert.equal(result.retrieval_method, method);
  assert.equal(result.sources[0].match_type, 'keyword');
});
test('page and extraction metadata survive meta and done', async () => {
  const { seen, handlers } = callbacks();
  const source = { document: 'scan.pdf', document_id: 1, chunk_index: 3, excerpt: 'ORANGE 928', page_number: 2, extraction_method: 'ocr' };
  const result = await readAskStream(response([
    { ...meta, sources: [source] },
    { type: 'delta', text: 'answer' },
    { ...done, response: { ...done.response, sources: [source] } },
  ], 1), handlers);
  assert.equal(seen.meta[0].sources[0].page_number, 2);
  assert.equal(result.sources[0].extraction_method, 'ocr');
});
test('legacy metadata stays optional; invalid page numbers are rejected', async () => {
  const { handlers } = callbacks();
  const source = { document: 'legacy.pdf', chunk_index: 0, excerpt: 'old', page_number: null, extraction_method: null };
  const result = await readAskStream(response([meta, { ...done, response: { ...done.response, sources: [source] } }]), handlers);
  assert.equal(result.sources[0].page_number, null);
  await assert.rejects(readAskStream(response([{ ...meta, sources: [{ ...source, page_number: -1 }] }, done]), handlers), /Invalid source metadata/);
});

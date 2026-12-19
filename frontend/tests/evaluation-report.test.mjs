import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
let parseReport, percent, milliseconds;
try {
  ({parseReport, percent, milliseconds} = await import('../app/evaluation/report.ts'));
} catch (err) {
  if (err.code !== 'ERR_UNKNOWN_FILE_EXTENSION' && err.code !== 'ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX') throw err;
  const ts = (await import('typescript')).default;
  const source = await readFile(new URL('../app/evaluation/report.ts', import.meta.url), 'utf8');
  const js = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText;
  ({parseReport, percent, milliseconds} = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`));
}
const metrics = {recall: 1, precision: .25, mrr: .5, ndcg: .63, hit: 1};
const latency = {samples: 1, p50_ms: 50, p95_ms: 50};
function makeReport() {
  return {schema_version:1,dataset_version:'synthetic-test',dataset_sha256:'hash',created_at:'2026-12-19T10:00:00Z',
    config:{top_k:4,repeats:1,embedding_model:'all-MiniLM-L6-v2',reranker_model:null,passage_count:2,case_count:1,answerable_count:1},
    modes:[{mode:'semantic',scored_cases:1,metrics,actual_method_counts:{semantic:1},reranker_applied_runs:0,latency,
      cases:[{id:'a',question:'Question',expected_answer:'Expected',relevant_ids:['x'],ranking:[{passage_id:'x',document:'file.pdf',page:1,match_type:'semantic'}],actual_method:'semantic',metrics:{...metrics,first_relevant_rank:1},median_latency_ms:50,ranking_stable:true}]}],generation:null};
}
test('valid report imports', () => assert.equal(parseReport(JSON.stringify(makeReport())).config.top_k, 4));
test('BOM imports', () => assert.equal(parseReport('\uFEFF'+JSON.stringify(makeReport())).schema_version,1));
test('reject unsupported schema or malformed JSON', () => {
  assert.throws(()=>parseReport('{bad'),/Invalid JSON/);
  assert.throws(()=>parseReport(JSON.stringify({...makeReport(),schema_version:2})),/Unsupported/);
});
test('reject invalid metric and malformed nested ranking', () => {
  const bad = makeReport(); bad.modes[0].metrics = {...metrics, recall:1.5};
  assert.throws(()=>parseReport(JSON.stringify(bad)),/Unsupported/);
  const broken = makeReport(); broken.modes[0].cases[0].ranking[0].page = -1;
  assert.throws(()=>parseReport(JSON.stringify(broken)),/Unsupported/);
});
test('missing metrics display unavailable, not zero', () => {
  assert.equal(percent(null),'—'); assert.equal(milliseconds(undefined),'—');
  assert.equal(percent(.625),'62.5%'); assert.equal(milliseconds(12.6),'13 ms');
});
test('optional generation report can be imported', () => {
  const value = makeReport();
  value.generation = {model:'gpt-test',mode:'hybrid_rrf',attempted:1,successful:1,failed:0,
    metrics:{phrase_coverage:1,citation_validity:1,citation_relevance_precision:1,answerable_with_relevant_citation:1,unanswerable_abstention_signal:null},
    denominators:{answerable_successful:1,unanswerable_successful:0,with_citations:1,answerable_with_citations:1},latency,
    cases:[{id:'a',question:'Question',expected_answer:'Expected',relevant_ids:['x'],ranking:[],status:'ok',answer:'Test',latency_ms:40,
      checks:{phrase_coverage:1,citation_validity:1,citation_relevance_precision:1,abstention_signal:false}}]};
  assert.equal(parseReport(JSON.stringify(value)).generation.successful,1);
});

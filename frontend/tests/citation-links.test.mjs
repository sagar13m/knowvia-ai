import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
let citationParts;
try {
  ({ citationParts } = await import('../app/citation-links.ts'));
} catch (err) {
  if (err.code !== 'ERR_UNKNOWN_FILE_EXTENSION' && err.code !== 'ERR_UNSUPPORTED_TYPESCRIPT_SYNTAX') throw err;
  const ts = (await import('typescript')).default;
  const source = await readFile(new URL('../app/citation-links.ts', import.meta.url), 'utf8');
  const js = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  ({ citationParts } = await import(`data:text/javascript;base64,${Buffer.from(js).toString('base64')}`));
}
test('valid citation links preserve source ordering and answer text', () => {
  const answer = 'First [Source 2], second [Source 1].';
  const parts = citationParts(answer, 2);
  assert.deepEqual(parts.filter(p => p.sourceIndex !== undefined).map(p => p.sourceIndex), [1, 0]);
  assert.equal(parts.map(p => p.text).join(''), answer);
});
test('invalid citations remain plain text', () => {
  const answer = '[Source 0] [Source 3] [Source 999999999999999999999] [Source 1]';
  const parts = citationParts(answer, 2);
  assert.deepEqual(parts.filter(p => p.sourceIndex !== undefined).map(p => p.sourceIndex), [0]);
  assert.equal(parts.map(p => p.text).join(''), answer);
});
test('incomplete or HTML-looking text remains literal', () => {
  const answer = '<script>x</script> [Source';
  assert.deepEqual(citationParts(answer, 2), [{ text: answer }]);
});

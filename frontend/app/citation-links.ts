/** Turn only valid single numbered citations into links. Never render raw HTML. */
export type CitationPart = { text: string; sourceIndex?: number };

export function citationParts(answer: string, sourceCount: number): CitationPart[] {
  const result: CitationPart[] = [];
  const pattern = /\[Source\s+([1-9]\d*)\]/g;
  let cursor = 0;
  for (const match of answer.matchAll(pattern)) {
    const at = match.index!;
    if (at > cursor) result.push({ text: answer.slice(cursor, at) });
    const number = Number(match[1]);
    if (Number.isSafeInteger(number) && number >= 1 && number <= sourceCount) {
      result.push({ text: match[0], sourceIndex: number - 1 });
    } else {
      result.push({ text: match[0] });
    }
    cursor = at + match[0].length;
  }
  if (cursor < answer.length) result.push({ text: answer.slice(cursor) });
  return result;
}

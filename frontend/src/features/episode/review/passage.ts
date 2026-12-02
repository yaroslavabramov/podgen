import type { Finding, Media } from '../../../lib/types';

/** Prefer saved text alignment; acoustic ranges are recognizer hypotheses. */
export function spotPassage(finding: Finding, media: Media) {
  const span = finding.script_spans?.[0];
  if (span) {
    const utterance = media.utterances.find((u) => u.utterance_id === span.utterance_id);
    if (utterance) {
      // Stored offsets count Unicode code points; JS string offsets count UTF-16 units.
      const points = Array.from(utterance.text);
      const start = points.slice(0, span.char_start).join('').length;
      const end = points.slice(0, span.char_end).join('').length;
      return { speaker: utterance.speaker, text: utterance.text, start, end };
    }
  }
  let utterance: Media['utterances'][number] | undefined;
  for (const row of media.utterances) {
    if (row.start_seconds === null) continue;
    if (row.start_seconds > finding.start_seconds) break;
    utterance = row;
  }
  const text = utterance?.text || finding.expected || '';
  if (!finding.expected && !span) return { speaker: undefined, text: '', start: 0, end: 0 };
  const start = finding.expected
    ? text.toLocaleLowerCase().indexOf(finding.expected.toLocaleLowerCase())
    : -1;
  return { speaker: utterance?.speaker, text, start, end: start + finding.expected.length };
}

/** Show a compact excerpt without changing the persisted script. */
export function passageExcerpt(passage: ReturnType<typeof spotPassage>) {
  if (passage.start < 0) return { ...passage, before: passage.text, marked: '', after: '' };
  const { text, start, end } = passage;
  const left = Math.max(0, start - 100);
  const right = Math.min(text.length, end + 140);
  const from = left ? Math.min(start, text.indexOf(' ', left) + 1) : 0;
  const lastSpace = text.lastIndexOf(' ', right);
  const to = right < text.length && lastSpace > end ? lastSpace : right;
  return {
    ...passage,
    before: (from ? '…' : '') + text.slice(from, start),
    marked: text.slice(start, end),
    after: text.slice(end, to) + (to < text.length ? '…' : ''),
  };
}

import { expect, it } from 'vitest';
import { passageExcerpt, spotPassage } from './passage';
import type { Finding, Media } from '../../../lib/types';
it('uses exact saved selectors for untimed speech, repeated words and Unicode offsets', () => {
  const media: Media = {
    audio_sha256: 'master',
    duration: 90,
    peaks: [],
    utterances: [
      { utterance_id: 'a', speaker: 'Maya', text: 'Other context.', start_seconds: null },
      { utterance_id: 'b', speaker: 'Daniel', text: '😀 hello hello.', start_seconds: null },
    ],
  };
  const f: Finding = {
    id: 'f',
    route: 'user_confirmation',
    expected: 'hello',
    recognized: 'hollow',
    start_seconds: 10,
    end_seconds: 11,
    script_spans: [{ utterance_id: 'b', char_start: 8, char_end: 13 }],
  };
  expect(passageExcerpt(spotPassage(f, media))).toMatchObject({
    speaker: 'Daniel',
    before: '😀 hello ',
    marked: 'hello',
    after: '.',
  });
});

it('locates extra speech between saved words even when transcript timestamps are absent', () => {
  const media: Media = {
    audio_sha256: 'm',
    duration: 90,
    peaks: [],
    utterances: [
      { utterance_id: 'a', speaker: 'Anna', text: 'Before after.', start_seconds: null },
    ],
  };
  const f: Finding = {
    id: 'f',
    route: 'user_confirmation',
    expected: '',
    recognized: 'and',
    start_seconds: 10,
    end_seconds: 11,
    script_spans: [{ utterance_id: 'a', char_start: 7, char_end: 7 }],
  };
  expect(passageExcerpt(spotPassage(f, media))).toMatchObject({
    speaker: 'Anna',
    before: 'Before ',
    marked: '',
    after: 'after.',
  });
  expect(passageExcerpt(spotPassage({ ...f, script_spans: [] }, media))).toMatchObject({
    before: '',
    marked: '',
    after: '',
  });
});

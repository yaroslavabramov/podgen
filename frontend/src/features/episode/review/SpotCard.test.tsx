import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { SpotCard } from './SpotCard';

it('shows inserted recognized words prominently at their script boundary rather than a placeholder', () => {
  render(
    <SpotCard
      finding={{
        id: 'f',
        route: 'user_confirmation',
        expected: '',
        recognized: 'and',
        start_seconds: 10,
        end_seconds: 11,
        script_spans: [{ utterance_id: 'a', char_start: 7, char_end: 7 }],
      }}
      index={0}
      total={1}
      media={{
        audio_sha256: 'm',
        duration: 30,
        peaks: [],
        utterances: [
          { utterance_id: 'a', speaker: 'Anna', text: 'Before after.', start_seconds: null },
        ],
      }}
      playback={{ seconds: 0, playing: false }}
      onPlayback={vi.fn()}
      onAnswer={vi.fn()}
      editable
    />,
  );
  expect(screen.getByLabelText('Extra words').textContent).toBe('and');
  expect(document.querySelector('.said')?.textContent).toBe('Before and after.');
  expect(screen.queryByText('Extra speech')).toBeNull();
  expect(screen.getByText('Should these words be here?')).toBeTruthy();
});

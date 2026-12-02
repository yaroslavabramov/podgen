import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { Episode } from '../../../lib/types';
import { AudioReview } from '../AudioReview';
import { needsYou, statusOf } from '../../../lib/format';

it('shows durable repair queue and running states instead of the completed review summary', () => {
  const episode = {
    run_id: 'episode',
    status: 'assembled',
    operation: 'repair',
    command_status: 'queued',
    verified_audio: true,
  } as Episode;
  const props = {
    episode,
    findings: {} as Parameters<typeof AudioReview>[0]['findings'],
    identity: 'account:episode',
    setSelected: vi.fn(),
    playback: { seconds: 0, playing: false },
    onPlayback: vi.fn(),
    onRepair: vi.fn(),
    repairEnabled: true,
  };
  const { rerender } = render(<AudioReview {...props} />);
  expect(screen.getByRole('heading', { name: 'Re-recording queued' })).toBeTruthy();
  expect(screen.queryByText(/spots to re-record/)).toBeNull();
  expect(statusOf(episode)[1]).toBe('Re-recording queued');
  expect(needsYou(episode)).toBe(false);
  rerender(<AudioReview {...props} episode={{ ...episode, command_status: 'running' }} />);
  expect(screen.getByRole('heading', { name: 'Re-recording selected spots' })).toBeTruthy();
  expect(statusOf({ ...episode, command_status: 'running' })[1]).toBe('Re-recording');
});

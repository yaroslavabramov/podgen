import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AudioReview } from '../AudioReview';
import type { Episode, Findings } from '../../../lib/types';

const data: Findings = {
  matches_current_master: false,
  can_repair: false,
  can_repair_new_takes: true,
  repair_master_sha256: 'new-master',
  candidates: [
    {
      id: 'obsolete',
      route: 'user_confirmation',
      expected: 'old',
      recognized: 'odd',
      start_seconds: 4,
      end_seconds: 5,
    },
  ],
  repairs: [
    {
      candidate_id: 'fixed',
      text: 'The new take.',
      start_seconds: 100,
      end_seconds: 103,
      context_seconds: 4,
      target_check: { heard_as_written: true },
    },
    {
      candidate_id: 'other',
      text: 'Another new take.',
      start_seconds: 200,
      end_seconds: 203,
      context_seconds: 4,
      target_check: { heard_as_written: true },
    },
  ],
};
function props() {
  return {
    episode: {
      run_id: 'e',
      revision: 2,
      status: 'assembled',
      operation: 'repair',
      command_status: 'succeeded',
      verified_audio: true,
    } as Episode,
    findings: { data, isPending: false, error: null } as Parameters<
      typeof AudioReview
    >[0]['findings'],
    media: { audio_sha256: 'new-master', duration: 300, peaks: [], utterances: [] },
    identity: 'actor:episode',
    setSelected: vi.fn(),
    playback: { seconds: 0, playing: false },
    onPlayback: vi.fn(),
    onRepair: vi.fn(),
    repairEnabled: true,
  };
}
it('reviews only new takes on the exact replacement master and allows a human to reject an ASR-checked take', async () => {
  const p = props();
  const user = userEvent.setup();
  render(<AudioReview {...p} />);
  expect(screen.getByRole('heading', { name: 'Check the new takes' })).toBeTruthy();
  expect(screen.queryByText('✓ Checked')).toBeNull();
  expect(screen.queryByText('Another new take.')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Play fragment' }));
  expect(p.onPlayback).toHaveBeenLastCalledWith({ seconds: 96, endSeconds: 107, play: true });
  await user.click(screen.getByRole('button', { name: /No, re-record it/ }));
  expect(screen.getByText('Another new take.')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /Yes, sounds fine/ }));
  expect(p.setSelected).toHaveBeenLastCalledWith(['fixed']);
  await user.click(screen.getByRole('button', { name: 'Re-record 1 spot' }));
  expect(p.onRepair).toHaveBeenCalledOnce();
});
it('never seeks new take positions on an earlier master', () => {
  const p = props();
  render(<AudioReview {...p} media={{ ...p.media, audio_sha256: 'old-master' }} />);
  expect(screen.queryByRole('button', { name: 'Play fragment' })).toBeNull();
});

it('starts a fresh review for a new repair version even if deterministic audio bytes are identical', async () => {
  const p = props(),
    user = userEvent.setup();
  const first = {
    ...p.findings,
    data: { ...data, repair_master_id: 'version-1' },
  } as typeof p.findings;
  const { rerender } = render(<AudioReview {...p} findings={first} />);
  await user.click(screen.getByRole('button', { name: /Yes, sounds fine/ }));
  await user.click(screen.getByRole('button', { name: /Yes, sounds fine/ }));
  expect(screen.getByText('Everything sounds right')).toBeTruthy();
  rerender(
    <AudioReview
      {...p}
      findings={
        { ...p.findings, data: { ...data, repair_master_id: 'version-2' } } as typeof p.findings
      }
    />,
  );
  expect(screen.getByRole('button', { name: 'Play fragment' })).toBeTruthy();
  expect(screen.queryByText('Everything sounds right')).toBeNull();
});

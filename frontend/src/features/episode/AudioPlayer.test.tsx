import { afterEach, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AudioPlayer } from './AudioPlayer';

afterEach(() => vi.restoreAllMocks());
it('does not report a playback failure when the listener pauses while audio is loading', async () => {
  let paused = true;
  let rejectPlay!: (reason: unknown) => void;
  vi.spyOn(HTMLMediaElement.prototype, 'paused', 'get').mockImplementation(() => paused);
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockImplementation(function (
    this: HTMLMediaElement,
  ) {
    paused = false;
    fireEvent.play(this);
    return new Promise<void>((_, reject) => {
      rejectPlay = reject;
    });
  });
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(function (
    this: HTMLMediaElement,
  ) {
    paused = true;
    fireEvent.pause(this);
  });
  render(
    <AudioPlayer
      episode={{ run_id: 'recording', revision: 1, topic: 'A discovery', status: 'assembled' }}
      jump={null}
      onTime={() => {}}
    />,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole('button', { name: 'Play audio' }));
  await user.click(screen.getByRole('button', { name: 'Pause audio' }));
  await act(async () =>
    rejectPlay(new DOMException('The play request was interrupted', 'AbortError')),
  );
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getByRole('button', { name: 'Play audio' })).toBeTruthy();
});

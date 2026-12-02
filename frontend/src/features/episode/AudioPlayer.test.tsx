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

it('stops preview at its boundary and clears the boundary when seeking in the full episode', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  const pause = vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  const onTime = vi.fn();
  const props = {
    episode: { run_id: 'recording', revision: 1, topic: 'A discovery', status: 'assembled' },
    onTime,
  };
  const { container, rerender } = render(<AudioPlayer {...props} jump={null} />);
  const audio = container.querySelector('audio')!;
  Object.defineProperty(audio, 'duration', { configurable: true, value: 100 });
  fireEvent.loadedMetadata(audio);
  rerender(<AudioPlayer {...props} jump={{ seconds: 7, endSeconds: 15, play: true }} />);
  expect(audio.currentTime).toBe(7);
  expect(HTMLMediaElement.prototype.play).toHaveBeenCalledOnce();
  audio.currentTime = 15.2;
  fireEvent.timeUpdate(audio);
  expect(pause).toHaveBeenCalledOnce();
  expect(audio.currentTime).toBe(15);
  expect(onTime).toHaveBeenLastCalledWith(15);
  rerender(<AudioPlayer {...props} jump={{ seconds: 7, endSeconds: 15, play: true }} />);
  fireEvent.click(screen.getByRole('button', { name: 'Forward 15 seconds' }));
  audio.currentTime = 25;
  fireEvent.timeUpdate(audio);
  expect(pause).toHaveBeenCalledOnce();
});

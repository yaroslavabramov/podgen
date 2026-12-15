import { expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SpotReview } from './SpotReview';
import type { Finding, Media } from '../../../lib/types';

const candidates: Finding[] = [
  {
    id: 'first',
    route: 'user_confirmation',
    expected: 'a discovery',
    recognized: 'discovery',
    start_seconds: 10,
    end_seconds: 12,
  },
  {
    id: 'second',
    route: 'user_confirmation',
    expected: 'changed',
    recognized: '',
    start_seconds: 20,
    end_seconds: 21,
  },
];
const media: Media = {
  audio_sha256: 'master',
  duration: 30,
  peaks: [],
  utterances: [
    { speaker: 'Maya', text: 'It was a discovery.', start_seconds: 8 },
    { speaker: 'Daniel', text: 'Everything changed.', start_seconds: 18 },
  ],
};
function setup(identity = 'account:episode', master = 'master') {
  const onSelection = vi.fn(),
    onPlayback = vi.fn(),
    onRepair = vi.fn();
  const view = render(
    <SpotReview
      identity={identity}
      candidates={candidates}
      media={{ ...media, audio_sha256: master }}
      editable
      busy={false}
      repairEnabled
      playback={{ seconds: 0, playing: false }}
      onPlayback={onPlayback}
      onSelection={onSelection}
      onRepair={onRepair}
    />,
  );
  return { ...view, onSelection, onPlayback, onRepair, user: userEvent.setup() };
}
it('plays bounded real audio and reviews one spot at a time before submitting only defects', async () => {
  const { user, onPlayback, onSelection, onRepair } = setup();
  expect(screen.getByText('Maya')).toBeTruthy();
  expect(screen.queryByText('Daniel')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Play fragment' }));
  expect(onPlayback).toHaveBeenLastCalledWith({ seconds: 7, endSeconds: 15, play: true });
  await user.click(screen.getByRole('button', { name: /No, re-record it/ }));
  expect(screen.getByText('Daniel')).toBeTruthy();
  expect(onPlayback).toHaveBeenLastCalledWith({ seconds: 17, play: false });
  expect(onSelection).toHaveBeenLastCalledWith(['first']);
  await user.keyboard('y');
  expect(screen.getByText('1 spot to re-record')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Re-record 1 spot' }));
  expect(onRepair).toHaveBeenCalledOnce();
  await user.click(screen.getByRole('button', { name: /Spot 1 at/ }));
  expect(
    screen.getByRole('button', { name: /No, re-record it/ }).getAttribute('aria-pressed'),
  ).toBe('true');
  await user.click(screen.getByRole('button', { name: /Yes, sounds fine/ }));
  expect(screen.getByText('Everything sounds right')).toBeTruthy();
  expect(onSelection).toHaveBeenLastCalledWith([]);
});
it('retains answers on reload for the same master and separates other masters and accounts', async () => {
  const first = setup();
  await first.user.keyboard('n');
  first.unmount();
  const reload = setup();
  expect(screen.getByText('Daniel')).toBeTruthy();
  expect(reload.onSelection).toHaveBeenLastCalledWith(['first']);
  reload.unmount();
  const replacement = setup('account:episode', 'replacement');
  expect(screen.getByText('Maya')).toBeTruthy();
  expect(replacement.onSelection).toHaveBeenLastCalledWith([]);
  replacement.unmount();
  const other = setup('other:episode');
  expect(screen.getByText('Maya')).toBeTruthy();
  expect(other.onSelection).toHaveBeenLastCalledWith([]);
});
it('skipping does not mark a spot as reviewed and hotkeys leave inputs alone', async () => {
  const { user, onSelection } = setup();
  await user.click(screen.getByRole('button', { name: 'Skip →' }));
  await user.click(screen.getByRole('button', { name: 'Summary →' }));
  expect(screen.getByText('2 spots left to check')).toBeTruthy();
  expect(onSelection).toHaveBeenLastCalledWith([]);
  await user.click(screen.getByRole('button', { name: 'Continue checking' }));
  const input = document.createElement('textarea');
  document.body.append(input);
  input.focus();
  await user.keyboard('n');
  expect(screen.getByText('Maya')).toBeTruthy();
  input.remove();
});

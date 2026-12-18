import { useState } from 'react';
import { ErrorNotice } from '../../components/Feedback';
import { Dialog } from '../../components/Primitives';
import type { Episode } from '../../lib/types';
import { useCommand } from './useCommand';

export function ShortScript({
  episode,
  shortfall,
  onRead,
  canRecord,
}: {
  episode: Episode;
  shortfall: NonNullable<Episode['shortfall']>;
  onRead: () => void;
  canRecord: boolean;
}) {
  const [open, setOpen] = useState(false);
  const command = useCommand(episode, () => setOpen(false));
  const close = () => {
    if (!command.isPending) setOpen(false);
  };
  return (
    <>
      <p>
        The reviewed script has {shortfall.current_words.toLocaleString()} words. The estimated
        minimum is {shortfall.minimum_words.toLocaleString()} words. Recording is on hold.
      </p>
      <button className="btn" onClick={onRead}>
        Read saved script
      </button>
      {canRecord && (
        <button className="btn grad" onClick={() => setOpen(true)}>
          Record this shorter script
        </button>
      )}
      {open && canRecord && (
        <Dialog title="Record the shorter version?" onClose={close}>
          <p>Recording will use this saved script as it is. Additional charges may apply.</p>
          <ErrorNotice error={command.error} />
          <div className="foot">
            <button className="btn" disabled={command.isPending} onClick={close}>
              Not yet
            </button>
            <button
              className="btn grad"
              disabled={command.isPending}
              onClick={() =>
                command.mutate({
                  operation: 'resume',
                  reason: 'The user approved recording the shorter script.',
                  acceptShortScript: true,
                })
              }
            >
              Confirm paid recording
            </button>
          </div>
        </Dialog>
      )}
    </>
  );
}

import { useId, useState } from 'react';
import { ErrorNotice } from '../../components/Feedback';
import { Dialog } from '../../components/Primitives';
import type { Episode, WritingBudgetStop } from '../../lib/types';
import { useCommand } from './useCommand';

const stages: Record<string, string> = {
  plan: 'Planning',
  'plan-review': 'Plan review',
  'plan-revise': 'Plan revision',
  'plan-review-revised': 'Revised plan review',
  draft: 'Script draft',
  'reader-review': 'Editorial reading',
  'fact-review': 'Fact-check',
};

function stageName(stage: string) {
  if (stages[stage]) return stages[stage];
  if (stage.startsWith('reader-review-')) return 'Editorial recheck';
  if (stage.startsWith('fact-review-')) return 'Fact recheck';
  if (stage.startsWith('revise-')) return 'Script revision';
  return stage.replaceAll('-', ' ');
}

const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 6,
});
const money = (microusd: number) => dollars.format(microusd / 1_000_000);

export function WritingBudget({
  episode,
  stop,
  canContinue,
}: {
  episode: Episode;
  stop: WritingBudgetStop;
  canContinue: boolean;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [limit, setLimit] = useState('');
  const command = useCommand(episode, () => setOpen(false));
  const value = limit.trim();
  const valid =
    /^[0-9]{1,9}(\.[0-9]{1,6})?$/.test(value) &&
    Math.round(Number(value) * 1_000_000) > stop.limit_microusd;

  function close() {
    if (!command.isPending) setOpen(false);
  }

  return (
    <>
      <div className="kv">
        <span>Stopped at</span>
        <strong>{stageName(stop.stage)}</strong>
      </div>
      <div className="kv">
        <span>Recorded writing cost</span>
        <span>{money(stop.recorded_microusd)}</span>
      </div>
      <div className="kv">
        <span>Stage limit</span>
        <span>{money(stop.stage_limit_microusd)}</span>
      </div>
      <div className="kv">
        <span>Writing budget</span>
        <span>{money(stop.limit_microusd)}</span>
      </div>
      {canContinue && (
        <button
          className="btn grad lg"
          onClick={() => {
            command.reset();
            setLimit('');
            setOpen(true);
          }}
        >
          Raise budget and continue
        </button>
      )}
      {open && (
        <Dialog title="Raise writing budget?" onClose={close}>
          <p id={`${id}-help`}>
            Enter a new total above {money(stop.limit_microusd)}. Podgen will continue this episode
            from the saved writing stage. Additional writing charges may apply.
          </p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (valid && canContinue && !command.isPending) {
                command.mutate({
                  operation: 'continue_budget',
                  reason: 'The user authorized a higher writing budget and continued production.',
                  budget: { stopId: stop.stop_id, maxTotalUsd: value },
                });
              }
            }}
          >
            <div className="field">
              <label className="label" htmlFor={id}>
                New total writing budget (USD)
              </label>
              <input
                id={id}
                type="text"
                inputMode="decimal"
                aria-describedby={`${id}-help`}
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
                disabled={command.isPending}
                autoFocus
              />
            </div>
            <ErrorNotice error={command.error} />
            <div className="foot">
              <button type="button" className="btn" disabled={command.isPending} onClick={close}>
                Cancel
              </button>
              <button
                type="submit"
                className="btn grad"
                disabled={!valid || !canContinue || command.isPending}
              >
                {command.isPending ? 'Submitting…' : 'Authorize and continue'}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  );
}

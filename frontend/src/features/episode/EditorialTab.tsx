import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import type { Episode } from '../../lib/types';
import { Empty, ErrorNotice, Loading } from '../../components/Feedback';
import { PlanView } from './PlanView';
export function EditorialTab({ episode: e, tab }: { episode: Episode; tab: string }) {
  return tab === 'script' ? <ScriptTab episode={e} /> : <PlanTab episode={e} />;
}
function ScriptTab({ episode: e }: { episode: Episode }) {
  const data = useQuery({
    queryKey: ['script', e.run_id, e.revision],
    queryFn: () => api.script(e.run_id),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} retry={() => void data.refetch()} />;
  return data.data ? (
    <div className="card pad">
      <div className="row spread">
        <h2>Script</h2>
        <span className="small muted">
          {data.data.checked ? 'Checked script' : 'Draft'} · {data.data.utterances.length} passages
        </span>
      </div>
      {data.data.utterances.map((u, i) => (
        <div className="script-line" key={u.utterance_id || i}>
          <div className="speaker">{u.speaker}</div>
          <p>{u.text}</p>
        </div>
      ))}
    </div>
  ) : (
    <Empty title="No script saved yet" />
  );
}
function PlanTab({ episode: e }: { episode: Episode }) {
  const data = useQuery({
    queryKey: ['plan', e.run_id, e.revision],
    queryFn: () => api.plan(e.run_id),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} retry={() => void data.refetch()} />;
  return data.data ? (
    <PlanView plan={data.data} />
  ) : (
    <Empty title="The plan is not available yet" />
  );
}

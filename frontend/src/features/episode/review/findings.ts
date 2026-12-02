import type { Finding, Findings } from '../../../lib/types';

/** Old recognition ranges never address the replacement master. */
export function reviewFindings(data?: Findings) {
  const newTakes = !!data?.repairs.length && !data.matches_current_master;
  if (!newTakes)
    return {
      newTakes,
      available: true,
      master: null,
      version: null,
      canRepair: !!data?.can_repair,
      candidates: data?.matches_current_master
        ? data.candidates.filter((f) => f.route !== 'recognition_variant')
        : [],
    };
  const available =
    !!data!.repair_master_sha256 &&
    data!.repairs.every(
      (r) =>
        typeof r.start_seconds === 'number' &&
        Number.isFinite(r.start_seconds) &&
        r.start_seconds >= 0 &&
        typeof r.end_seconds === 'number' &&
        Number.isFinite(r.end_seconds) &&
        r.end_seconds > r.start_seconds,
    );
  const candidates: Finding[] = available
    ? data!.repairs.map((r) => ({
        id: r.candidate_id,
        route: 'new_take',
        expected: r.text,
        recognized: r.text,
        start_seconds: r.start_seconds!,
        end_seconds: r.end_seconds!,
        context_seconds: r.context_seconds,
        script_spans: r.script_spans,
      }))
    : [];
  return {
    newTakes,
    available,
    candidates,
    master: data!.repair_master_sha256,
    version: data!.repair_master_id || data!.repair_master_sha256,
    canRepair: !!data!.can_repair_new_takes,
  };
}

import { useEffect, useId, useRef } from 'react';
import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';
const palettes = [
  ['#ff8a3d', '#c2185b', '#2a1033'],
  ['#ffd166', '#ef476f', '#2b0f22'],
  ['#7c5cff', '#22d3ee', '#0d1030'],
  ['#3ddc97', '#1e6bff', '#071a24'],
  ['#c6ff6b', '#00a389', '#0a1f16'],
  ['#ff9f68', '#6a4cff', '#160f2e'],
];
export function coverStyle(color: number) {
  const [a, b, c] = palettes[color % palettes.length];
  return {
    background: `radial-gradient(circle at 22% 18%, ${a}, transparent 58%),radial-gradient(circle at 85% 88%, ${b}, transparent 60%),${c}`,
  };
}
export function Cover({
  name,
  color = 0,
  className = '',
}: {
  name: string;
  color?: number;
  className?: string;
}) {
  return (
    <div aria-hidden="true" className={`cover ${className}`} style={coverStyle(color)}>
      <span>{Array.from(name)[0]?.toUpperCase() || 'P'}</span>
    </div>
  );
}
export function Chip({ value }: { value: [string, string] }) {
  return (
    <span className={`chip ${value[0]}`}>
      <span className="dot" />
      {value[1]}
    </span>
  );
}
export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  const id = useId();
  return (
    <div className="field">
      <label className="label" id={id}>
        {label}
      </label>
      <div aria-labelledby={id}>{children}</div>
      {hint && <div className="small muted">{hint}</div>}
    </div>
  );
}
export function Section({
  title,
  lead,
  children,
}: {
  title: string;
  lead?: string;
  children: ReactNode;
}) {
  return (
    <section className="card form-card">
      <h2>{title}</h2>
      {lead && <p className="lead">{lead}</p>}
      {children}
    </section>
  );
}
export function Dialog({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return createPortal(
    <dialog
      ref={ref}
      className="modal"
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
    >
      <h2 id={id}>{title}</h2>
      {children}
    </dialog>,
    document.body,
  );
}

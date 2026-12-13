import React, { useEffect, useRef } from 'react';

export const labels: Record<string, string> = { repository: 'Repository', paper: 'Paper', hf_model: 'Model', hf_dataset: 'Dataset', note: 'Note', package: 'Package', tool: 'Tool', collection: 'Collection', topic: 'Topic', decision: 'Decision', project: 'Project', experiment: 'Experiment', web_page: 'Web page' };
export const glyphs: Record<string, string> = {
  library:'M4 4h5v16H4zM11 4h5v16h-5zM18 5l3-1 3 15-3 1z',
  graph:'M12 9v6M9 7L5 5m10 2 4-2M9 17l-4 2m10-2 4 2M9 12a3 3 0 1 0 6 0 3 3 0 0 0-6 0M2 3h4v4H2zM18 3h4v4h-4zM2 17h4v4H2zM18 17h4v4h-4z',
  clock:'M12 8v5l3 2M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0',
  plus:'M12 5v14M5 12h14', search:'M21 21l-5-5M3 10a7 7 0 1 0 14 0 7 7 0 0 0-14 0',
  close:'M6 6l12 12M6 18L18 6', arrow:'M5 12h14M13 6l6 6-6 6', external:'M14 3h7v7M21 3L10 14M10 3H3v18h18v-7',
  repository:'M5 3h13v18H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M3 17h15M8 7h6',
  paper:'M6 3h9l4 4v14H6zM14 3v5h5M9 12h7M9 16h7',
  hf_model:'M12 3l9 5v9l-9 5-9-5V8zM3 8l9 5 9-5M12 13v9',
  hf_dataset:'M4 6c0-4 16-4 16 0s-16 4-16 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0',
  note:'M5 3h14v18H5zM8 8h8M8 12h8M8 16h5', package:'M3 4h18v4H3zM5 8h14v12H5zM10 12h4', topic:'M5 9h14M5 15h14M10 4L8 20M16 4l-2 16', tool:'M14.5 5.5a4 4 0 0 0 4 4l-9 9-2.5-2.5 9-9a4 4 0 0 1-1.5-1.5z', collection:'M3 6h7l2 2h9v12H3zM3 6V4h7l2 2h9v2',
  project:'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18',
  experiment:'M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3M7.5 14h9',
  chevron:'M8 10l4 4 4-4',
  web_page:'M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0M3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18',
  decision:'M12 3v18M6 5h10l3 3-3 3H6zM18 13H8l-3 3 3 3h10z',
  check:'M5 12l4 4L19 6', more:'M5 12h.01M12 12h.01M19 12h.01', undo:'M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3', pin:'M12 16v6M7 16h10l-2-5V4h1V2H8v2h1v7z', inbox:'M3 13h5l2 3h4l2-3h5M5 4h14l2 9v7H3v-7z', bookmark:'M6 3h12v18l-6-4-6 4z', upload:'M12 15V3M7 8l5-5 5 5M4 17v4h16v-4', merge:'M6 3v6a6 6 0 0 0 6 6h6M6 21v-6M15 12l3 3-3 3', download:'M12 3v12M7 10l5 5 5-5M4 17v4h16v-4', back:'M19 12H5m6-6-6 6 6 6', refresh:'M20 7v5h-5M4 17v-5h5M5 7a8 8 0 0 1 13-2l2 3M4 16l2 3a8 8 0 0 0 13-2', info:'M12 11v6m0-10v1M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0', link:'M10 13a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-3 3M14 11a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 6 6l3-3',
};
export function Icon({ name, size = 19 }: { name: string; size?: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={glyphs[name] || glyphs.note}/></svg>; }
export const typeName = (type: string) => labels[type] || type;
export const human = (value: string) => value.replaceAll('_', ' ');
export function relationNote(value: string | null | undefined): string {
  if (!value) return '';
  try {
    const details = JSON.parse(value) as Record<string, unknown>;
    return [details.ecosystem, details.scope, details.specifier].filter(item => typeof item === 'string' && item).join(' · ');
  } catch { return ''; }
}
export const safeHref = (value: unknown) => typeof value === 'string' && /^https?:\/\//.test(value) ? value : undefined;
export const message = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong.';
export const active = (state: string) => ['pending', 'running', 'retry_wait'].includes(state);
export function Badge({ type }: { type: string }) { return <span className={`badge type-${type}`}><Icon name={type} size={13}/>{typeName(type)}</span>; }
export function ErrorBox({ error }: { error: string }) { return error ? <div className="error" role="alert"><Icon name="info"/>{error}</div> : null; }
export function Modal({ title, children, close, drawer = false }: { title: string; children: React.ReactNode; close: () => void; drawer?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); return () => ref.current?.close(); }, []);
  return <dialog ref={ref} className={drawer ? 'dialog drawer' : 'dialog'} onCancel={close} onClick={e => { if (e.target === e.currentTarget) close(); }} aria-label={title}><header className="dialog-head"><span>{title}</span><button className="icon-button" onClick={close} aria-label="Close dialog"><Icon name="close"/></button></header>{children}</dialog>;
}

/** Bottom sheet for phones: a modal dialog anchored to the bottom edge, dismissed by tapping outside or Escape. */
export function Sheet({ title, children, close }: { title: string; children: React.ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); return () => ref.current?.close(); }, []);
  return <dialog ref={ref} className="dialog sheet" onCancel={close} onClick={e => { if (e.target === e.currentTarget) close(); }} aria-label={title}><span className="sheet-grip" aria-hidden="true"/>{children}</dialog>;
}

export function shortDate(value: string | number | Date) { const d = new Date(value); return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' }); }
/** Relative for the last week ("today, 09:43", "3 days ago"), then an absolute date (ui-cheatsheet). */
export function when(value: string | number | Date | null | undefined) {
  if (value == null || value === '') return '';
  const d = new Date(value); if (Number.isNaN(d.getTime())) return String(value);
  const seconds = (Date.now() - d.getTime()) / 1000; const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  if (seconds >= 0 && seconds < 60) return 'just now';
  if (seconds >= 0 && seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return `today, ${time}`;
  if (days === -1) return `yesterday, ${time}`;
  if (days > -7 && days < 0) return `${-days} days ago`;
  return shortDate(d);
}
export function since(value: string) {
  const days = Math.floor((Date.now() - new Date(value).getTime()) / 86400000);
  return days <= 0 ? 'today' : days === 1 ? 'yesterday' : days < 7 ? `${days} days ago` : shortDate(value);
}


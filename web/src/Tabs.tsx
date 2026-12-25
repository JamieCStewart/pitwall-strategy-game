import type { KeyboardEvent } from "react";

interface Props<T extends string> {
  label: string;
  tabs: [T, string][];
  chosen: T;
  onChoose: (tab: T) => void;
  hint?: string;
}

/** Tabs that share one panel. The arrow keys move between them. */
export function Tabs<T extends string>({ label, tabs, chosen, onChoose, hint }: Props<T>) {
  const press = (e: KeyboardEvent<HTMLDivElement>) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!move) return;
    e.preventDefault();
    const next = (tabs.findIndex(([id]) => id === chosen) + move + tabs.length) % tabs.length;
    onChoose(tabs[next]![0]);
    (e.currentTarget.querySelectorAll("[role=tab]")[next] as HTMLElement).focus();
  };
  return (
    <div className="tabs" role="tablist" aria-label={label} onKeyDown={press}>
      {tabs.map(([id, text]) => (
        <button key={id} role="tab" aria-selected={id === chosen} tabIndex={id === chosen ? 0 : -1} onClick={() => onChoose(id)}>
          {text}
        </button>
      ))}
      {hint && <kbd title={`Press ${hint} to switch`}>{hint}</kbd>}
    </div>
  );
}

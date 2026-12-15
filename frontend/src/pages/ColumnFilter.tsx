import { useEffect, useMemo, useRef, useState } from "react";

/* Excel-style column filters: each column heading gets a ▾ button that opens the list of the values in that column, with
   tick boxes, a search box, Select all, and sort A→Z / Z→A. A filtered column shows a filled funnel; Clear filters undoes all. */

export type FilterColumn<T> = { key: string; get: (row: T) => string };
type SortState = { key: string; dir: 1 | -1 } | null;
const BLANK = "(Blanks)";

export function useColumnFilters<T>(rows: T[], columns: FilterColumn<T>[]) {
  const [filters, setFilters] = useState<Record<string, Set<string>>>({});
  const [sort, setSort] = useState<SortState>(null);
  const byKey = useMemo(() => Object.fromEntries(columns.map((c) => [c.key, c])), [columns]);
  const shown = useMemo(() => {
    const keep = rows.map((r, i) => ({ r, i })).filter(({ r }) =>
      Object.entries(filters).every(([k, set]) => !byKey[k] || set.has(byKey[k].get(r) || BLANK)));
    if (sort && byKey[sort.key]) {
      const g = byKey[sort.key].get;
      keep.sort((a, b) => sort.dir * g(a.r).localeCompare(g(b.r), undefined, { numeric: true }) || a.i - b.i);
    }
    return keep;
  }, [rows, filters, sort, byKey]);
  const active = Object.keys(filters).length > 0 || sort !== null;
  const head = (key: string, label: React.ReactNode, className?: string) => (
    <ColumnHead key={key} label={label} className={className}
      values={rows.map((r) => byKey[key].get(r) || BLANK)} selected={filters[key] ?? null} sorted={sort?.key === key ? sort.dir : 0}
      onApply={(set) => setFilters((f) => { const n = { ...f }; if (set) n[key] = set; else delete n[key]; return n; })}
      onSort={(dir) => setSort(dir ? { key, dir } : null)} />
  );
  return { shown, head, active, clear: () => { setFilters({}); setSort(null); } };
}

function ColumnHead({ label, className, values, selected, sorted, onApply, onSort }: {
  label: React.ReactNode; className?: string; values: string[]; selected: Set<string> | null; sorted: 0 | 1 | -1;
  onApply: (set: Set<string> | null) => void; onSort: (dir: 0 | 1 | -1) => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const box = useRef<HTMLDivElement>(null);
  const distinct = useMemo(() => [...new Set(values)].sort((a, b) => a === BLANK ? 1 : b === BLANK ? -1 : a.localeCompare(b, undefined, { numeric: true })), [values]);
  const counts = useMemo(() => values.reduce<Record<string, number>>((m, v) => { m[v] = (m[v] ?? 0) + 1; return m; }, {}), [values]);
  useEffect(() => {
    if (!open) return;
    setTicked(new Set(selected ?? distinct));
    setSearch("");
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const visible = distinct.filter((v) => v.toLowerCase().includes(search.trim().toLowerCase()));
  const allTicked = visible.every((v) => ticked.has(v));
  const toggleAll = () => setTicked((t) => { const n = new Set(t); visible.forEach((v) => allTicked ? n.delete(v) : n.add(v)); return n; });
  const apply = () => {
    const set = search.trim() ? new Set(visible.filter((v) => ticked.has(v))) : ticked;
    onApply(set.size === distinct.length && !search.trim() ? null : set);
    setOpen(false);
  };
  const filtered = selected !== null;
  return (
    <th className={`colf ${className ?? ""}`}>
      <div className="colf-head">
        <span>{label}</span>
        <button type="button" className={`colf-btn ${filtered || sorted ? "on" : ""}`} aria-haspopup="dialog" aria-expanded={open}
                aria-label={`Filter ${typeof label === "string" ? label : "column"}${filtered ? " (filtered)" : ""}`} onClick={() => setOpen((o) => !o)}>
          {sorted === 1 ? "↑" : sorted === -1 ? "↓" : ""}{filtered ? "⧩" : "▾"}
        </button>
      </div>
      {open && (
        <div className="colf-pop" ref={box} role="dialog" aria-label="Filter">
          <button type="button" className="colf-sort" onClick={() => { onSort(1); setOpen(false); }}>Sort A → Z</button>
          <button type="button" className="colf-sort" onClick={() => { onSort(-1); setOpen(false); }}>Sort Z → A</button>
          {sorted !== 0 && <button type="button" className="colf-sort" onClick={() => { onSort(0); setOpen(false); }}>No sort</button>}
          <input className="colf-search" placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} autoFocus aria-label="Search values" />
          <div className="colf-list">
            <label className="colf-item"><input type="checkbox" checked={allTicked} onChange={toggleAll} /> <strong>(Select all)</strong></label>
            {visible.map((v) => (
              <label key={v} className="colf-item">
                <input type="checkbox" checked={ticked.has(v)} onChange={() => setTicked((t) => { const n = new Set(t); if (n.has(v)) n.delete(v); else n.add(v); return n; })} />
                {" "}{v} <span className="muted">({counts[v]})</span>
              </label>))}
          </div>
          <div className="colf-actions">
            {filtered && <button type="button" className="btn-link" onClick={() => { onApply(null); setOpen(false); }}>Clear filter</button>}
            <button type="button" className="btn" onClick={() => setOpen(false)}>Cancel</button>
            <button type="button" className="btn btn-primary" onClick={apply} disabled={ticked.size === 0}>OK</button>
          </div>
        </div>
      )}
    </th>
  );
}

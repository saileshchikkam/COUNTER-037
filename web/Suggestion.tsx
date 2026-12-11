import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { ComponentProps } from 'react';
import { api } from './billing';
import type { Item, Party } from './billing';
import { Field } from './material';

export type CatalogProduct = Item & { id: string; last_price?: string; last_used?: string; usage?: number;
  category?: string; aliases?: string; archived?: boolean };
export type CatalogCustomer = Party & { id: string; archived?: boolean; customer_type?: string; total?: string;
  possible_duplicate?: boolean; history_ambiguous?: boolean;
  last_purchase?: string; history?: { id: string; number: string; issue_date: string; gross: string }[] };

export function Suggestion<T extends CatalogProduct | CatalogCustomer>({ kind, field, choose, describe, ...props }:
  ComponentProps<typeof Field> & { kind: string; field: string; choose: (value: T) => void;
    describe: (value: T) => [string, string] }) {
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<{ query?: string; rows: T[] }>();
  const [index, setIndex] = useState(-1);
  const label = useId();
  const host = useRef<HTMLDivElement>(null);
  const rows = open && result?.query === props.value ? result?.rows ?? [] : [];
  useLayoutEffect(() => {
    const root = host.current;
    if (!rows.length || !root) return;
    const bounds = root.getBoundingClientRect();
    const editor = root.closest('.editor-pane')?.getBoundingClientRect();
    const above = bounds.top - Math.max(0, editor?.top ?? 0) - 5;
    const below = Math.min(window.innerHeight, editor?.bottom ?? window.innerHeight) - bounds.bottom - 5;
    const side = below < 176 && above > below ? 'top' : 'bottom';
    root.dataset.popupSide = side;
    root.style.setProperty('--suggestion-height', Math.max(30, Math.min(176, side === 'top' ? above : below)) + 'px');
  }, [rows.length]);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: PointerEvent) => { if (!event.composedPath().includes(host.current!)) { setOpen(false); setIndex(-1); } };
    document.addEventListener('pointerdown', dismiss);
    return () => document.removeEventListener('pointerdown', dismiss);
  }, [open]);
  useEffect(() => {
    if (index >= 0) document.getElementById(label + index)?.scrollIntoView({ block: 'nearest' });
  }, [index, label]);
  useEffect(() => {
    if (!open || props.readOnly || props.disabled) return;
    const controller = new AbortController();
    const id = window.setTimeout(() => {
      void api<T[]>('suggest', { kind, field, query: props.value ?? '' }, { signal: controller.signal })
        .then(rows => setResult({ query: props.value, rows })).catch(() => {});
    }, 90);
    return () => { controller.abort(); window.clearTimeout(id); };
  }, [field, kind, open, props.value, props.readOnly, props.disabled]);
  const pick = (value: T) => { choose(value); setOpen(false); setIndex(-1); };
  return <div ref={host} className={['suggestion', props.className].filter(Boolean).join(' ')}
    onFocus={() => { if (!props.readOnly && !props.disabled) setOpen(true); }}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) { setOpen(false); setIndex(-1); } }}
    onKeyDown={event => {
      if (event.key === 'Escape' && open) { setOpen(false); setIndex(-1); event.stopPropagation(); return; }
      if (event.ctrlKey || event.metaKey || !rows.length) return;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        setIndex(value => event.key === 'ArrowDown' ? (value + 1) % rows.length
          : (value <= 0 ? rows.length - 1 : value - 1));
      }
      if (event.key === 'Enter' && index >= 0 && rows[index]) {
        event.preventDefault(); event.stopPropagation(); pick(rows[index]);
      }
    }}>
    <Field {...props} className={undefined} controls={rows.length ? label : undefined}
      activeOption={index >= 0 && rows[index] ? label + index : undefined}
      onValue={value => { setOpen(true); setIndex(-1); props.onValue?.(value); }} />
    {rows.length > 0 && <div className="suggestion-list" id={label} role="listbox" aria-label={props.label + ' suggestions'}>
      {rows.map((row, position) => {
        const [title, detail] = describe(row);
        return <div key={row.id} id={label + position} role="option" aria-selected={position === index}
          onMouseDown={event => event.preventDefault()} onClick={() => pick(row)}>
          <strong>{title}</strong>{detail && <small>{detail}</small>}
        </div>;
      })}
    </div>}
  </div>;
}

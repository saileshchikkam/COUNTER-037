import { ReactNode, useLayoutEffect, useRef } from 'react';
import type { HTMLAttributes, RefAttributes } from 'react';
import '@material/web/button/filled-button.js';
import '@material/web/button/filled-tonal-button.js';
import '@material/web/button/outlined-button.js';
import '@material/web/button/text-button.js';
import '@material/web/iconbutton/icon-button.js';
import '@material/web/textfield/outlined-text-field.js';
import '@material/web/select/outlined-select.js';
import '@material/web/select/select-option.js';
import '@material/web/radio/radio.js';
import '@material/web/menu/menu.js';
import '@material/web/menu/menu-item.js';
import '@material/web/dialog/dialog.js';
import '@material/web/switch/switch.js';
import '@material/web/progress/linear-progress.js';
import '@material/web/progress/circular-progress.js';

type Tag = React.DetailedHTMLProps<HTMLAttributes<HTMLElement>, HTMLElement> & {
  [key: string]: unknown;
};

declare global {
  namespace JSX {
    interface IntrinsicElements {
      'md-filled-button': Tag;
      'md-filled-tonal-button': Tag;
      'md-outlined-button': Tag;
      'md-text-button': Tag;
      'md-icon-button': Tag;
      'md-outlined-text-field': Tag;
      'md-outlined-select': Tag;
      'md-select-option': Tag;
      'md-radio': Tag;
      'md-menu': Tag & RefAttributes<HTMLElementTagNameMap['md-menu']>;
      'md-menu-item': Tag;
      'md-dialog': Tag & RefAttributes<HTMLElementTagNameMap['md-dialog']>;
      'md-linear-progress': Tag;
      'md-circular-progress': Tag;
      'md-switch': Tag;
    }
  }
}

const paths = {
  mark: 'M6 3h12v18l-3-2-3 2-3-2-3 2V3Zm3 5h6m-6 4h6m-6 4h3',
  plus: 'M12 5v14M5 12h14',
  minus: 'M5 12h14',
  moon: 'M20.4 15.2A8.5 8.5 0 0 1 8.8 3.6 8.5 8.5 0 1 0 20.4 15.2Z',
  sun: 'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M19 5l-1.5 1.5m-11 11L5 19m12-7a5 5 0 1 1-10 0 5 5 0 0 1 10 0Z',
  down: 'm6 9 6 6 6-6',
  left: 'm15 6-6 6 6 6',
  right: 'm9 6 6 6-6 6',
  expand: 'M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6',
  collapse: 'M10 4v6H4m16 0h-6V4m0 16v-6h6M4 14h6v6',
  edit: 'm4 16-1 5 5-1L21 7l-4-4L4 16Zm11-11 4 4',
  trash: 'M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m4 4v5m4-5v5',
  save: 'M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h12l4 4v12a2 2 0 0 1-2 2ZM7 3v5h9V3m2 18v-8H6v8',
  download: 'M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4',
  print: 'M7 8V3h10v5m-10 9H4V8h16v9h-3M7 14h10v7H7zm9-3h1',
  records: 'M3 7h18v13H3zM3 4h18v3H3m6 5h6',
  search: 'M15.5 15.5 21 21m-3-10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z',
  check: 'm5 12 4 4L19 6',
  reset: 'M4 11a8 8 0 1 1 1.8 6M4 4v7h7',
  close: 'm6 6 12 12M18 6 6 18',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm0-10v4m0-8h.01',
  link: 'M10 13a5 5 0 0 0 7.07 0l2.83-2.83a5 5 0 0 0-7.07-7.07L11 4.93M14 11a5 5 0 0 0-7.07 0L4.1 13.83a5 5 0 0 0 7.07 7.07L13 19.07',
  hash: 'M4 9h16M4 15h16M10 3 8 21M16 3l-2 18',
  building: 'M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M2 21h20M16 9h2a2 2 0 0 1 2 2v10M8 7h4M8 11h4M8 15h4',
  keyboard: 'M3 6h18a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Zm4 4h.01M11 10h.01M15 10h.01M18 10h.01M7 14h10',
  folder: 'M3 6h6l2 2h10v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6Z',
} as const;

export type IconName = keyof typeof paths;

export function Icon({ name }: { name: IconName }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}

type ButtonKind = 'filled' | 'tonal' | 'outlined' | 'text';
const buttonTag = { filled: 'md-filled-button', tonal: 'md-filled-tonal-button',
  outlined: 'md-outlined-button', text: 'md-text-button' } as const;

export function Button({ children, kind = 'text', icon, id, disabled, onClick, className, expanded, popup }: {
  children: ReactNode; kind?: ButtonKind; icon?: IconName; id?: string; disabled?: boolean;
  className?: string; onClick: () => void; expanded?: boolean; popup?: 'menu' | 'dialog';
}) {
  const Tag = buttonTag[kind];
  return <Tag id={id} type="button" class={className} disabled={disabled || undefined}
    aria-expanded={expanded} aria-haspopup={popup} onClick={onClick}>
    {icon && <span slot="icon" className="button-icon"><Icon name={icon} /></span>}
    {children}
  </Tag>;
}

export function IconButton({ label, icon, disabled, onClick, id, popup }: {
  label: string; icon: IconName; disabled?: boolean; onClick: () => void; id?: string; popup?: 'menu';
}) {
  return <md-icon-button id={id} title={label} aria-label={label} aria-haspopup={popup}
    disabled={disabled || undefined} onClick={onClick}>
    <Icon name={icon} />
  </md-icon-button>;
}

function useValue<T extends HTMLElement & { value: string }>(
  value: string, event: string, onValue?: (value: string) => void,
) {
  const ref = useRef<T>(null);
  useLayoutEffect(() => {
    const control = ref.current!;
    const update = () => onValue?.(control.value);
    control.addEventListener(event, update);
    return () => control.removeEventListener(event, update);
  }, [event, onValue]);
  useLayoutEffect(() => {
    const control = ref.current!;
    if (control.value !== value) control.value = value;
  }, [value]);
  return ref;
}

export function Field({ label, value, onValue, id, type = 'text', disabled, readOnly, error, max, mode, rows, className, controls, activeOption }: {
  label: string; value: string; onValue?: (value: string) => void; id?: string;
  type?: 'text' | 'textarea' | 'date' | 'search' | 'password'; disabled?: boolean; readOnly?: boolean;
  error?: string; max?: number; mode?: 'decimal' | 'numeric' | 'tel'; className?: string;
  controls?: string; activeOption?: string;
  rows?: number;
}) {
  const ref = useValue<HTMLElementTagNameMap['md-outlined-text-field']>(value, 'input', next => {
    const characters = Array.from(next);
    if (max !== undefined && characters.length > max) {
      next = characters.slice(0, max).join('');
      if (ref.current) ref.current.value = next;
    }
    onValue?.(next);
  });
  useLayoutEffect(() => {
    const control = ref.current!;
    if (disabled || readOnly || type === 'date') return;
    const paste = (event: ClipboardEvent) => {
      const input = event.composedPath()[0];
      if (!(input instanceof HTMLInputElement || input instanceof HTMLTextAreaElement) ||
          input.selectionStart === null || input.selectionEnd === null || !event.clipboardData) return;
      const original = event.clipboardData.getData('text/plain');
      const start = input.selectionStart;
      const end = input.selectionEnd;
      let text = original;
      if (start === 0) text = text.trimStart();
      if (end === input.value.length) text = text.trimEnd();
      if (type !== 'textarea') text = text.replace(/[\r\n]+/g, ' ');
      if (text === original) return;
      event.preventDefault();
      input.setRangeText(text, start, end, 'end');
      input.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, inputType: 'insertFromPaste', data: text }));
    };
    control.addEventListener('paste', paste);
    return () => control.removeEventListener('paste', paste);
  }, [ref, disabled, readOnly, type]);
  return <md-outlined-text-field ref={ref} class={className} id={id} label={label} type={type}
    rows={type === 'textarea' ? rows ?? 1 : undefined} disabled={disabled || undefined}
    readonly={readOnly || undefined} inputmode={mode}
    aria-controls={controls} aria-activedescendant={activeOption}
    error={!!error || undefined} error-text={error} autocomplete="off" />;
}

export type SelectOption = [key: string, label: string, display?: string];
export function Select({ label, value, onValue, options, disabled, id, className }: {
  label: string; value: string; onValue: (value: string) => void; options: SelectOption[];
  disabled?: boolean; id?: string; className?: string;
}) {
  const ref = useValue<HTMLElementTagNameMap['md-outlined-select']>(value, 'change', onValue);
  return <md-outlined-select ref={ref} class={className} label={label} id={id} disabled={disabled || undefined}>
    {options.map(([key, name, display]) => <md-select-option key={key} value={key}
      display-text={display} selected={key === value || undefined}>
      <span slot="headline">{name}</span>
    </md-select-option>)}
  </md-outlined-select>;
}

export function Rate({ value, onValue, disabled }: {
  value?: 5 | 18 | null; onValue: (rate: 5 | 18) => void; disabled?: boolean;
}) {
  return <fieldset className="rate-options" disabled={disabled}>
    <legend>GST %</legend>
    <div>
      {([5, 18] as const).map(rate => <label key={rate} className={value === rate ? 'selected' : ''}>
        <md-radio id={'gst-' + rate} aria-label={rate + '% GST'} name="rate" value={rate}
          checked={value === rate || undefined} disabled={disabled || undefined}
          onInput={() => onValue(rate)} />
        <span>{rate}%</span>
      </label>)}
    </div>
  </fieldset>;
}

export function Dialog({ title, close, children, actions, size }: {
  title: string; close: () => void; children: ReactNode; actions?: ReactNode; size?: 'product' | 'customer' | 'document' | 'profile';
}) {
  const ref = useRef<HTMLElementTagNameMap['md-dialog']>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    const trigger = document.activeElement;
    // Material Web exposes no part for the dialog's internal scroll container.
    const sheet = new CSSStyleSheet();
    sheet.replaceSync('.scroller{scrollbar-width:none}@media(forced-colors:active){.scroller{scrollbar-width:auto}}');
    const root = dialog.shadowRoot;
    if (root) root.adoptedStyleSheets = [...root.adoptedStyleSheets, sheet];
    dialog.show();
    return () => {
      if (root) root.adoptedStyleSheets = root.adoptedStyleSheets.filter(style => style !== sheet);
      if (trigger instanceof HTMLElement && trigger !== document.body) {
        requestAnimationFrame(() => {
          if (trigger.isConnected && document.activeElement === document.body) trigger.focus();
        });
      }
    };
  }, []);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.addEventListener('closed', close);
    return () => dialog.removeEventListener('closed', close);
  }, [close]);
  return <md-dialog ref={ref} class={size ? 'dialog-' + size : undefined} aria-label={title}>
    <div slot="headline">{title}</div>
    <div slot="content" className="dialog-content">{children}</div>
    <div slot="actions">{actions ?? <Button onClick={() => ref.current?.close()}>Close</Button>}</div>
  </md-dialog>;
}

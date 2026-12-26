import { createContext, useCallback, useEffect, useRef, useState } from 'react';
import type { Appearance } from './appearance';

export const FinancialRevision = createContext('');
export type Notification = { text: string; error?: boolean; downloadToken?: string; update?: boolean };
export function notify(text: string, error = false, update = false) {
  document.dispatchEvent(new CustomEvent<Notification>('counter:notification', { detail: { text, error, update } }));
}

export type Party = { name: string; mobile: string; gstin: string; address: string };
export type Profile = { name: string; gstin: string; address: string; phone: string;
  state: string; series: string; bank: string; terms: string };
export type RateValue = 5 | 18;
export type TaxType = 'intrastate' | 'interstate';
export const taxLabels: Record<TaxType, string> = { intrastate: 'CGST + SGST', interstate: 'IGST' };
export type Entry = { description: string; hsn: string; rate: RateValue | null;
  quantity: string; unit: string; list_price: string; price: string };
export type Item = Entry & { rate: RateValue };
type Tax = { gross: string; taxable: string; tax: string; cgst: string | null; sgst: string | null; igst: string | null };
export type Result = { totals: Tax; lines: string[]; groups: (Tax & { rate: RateValue })[] };
type RecordBase = { id: string; date: string; supply: string; reverse: boolean; party: Party; items: Item[];
  tax_type?: TaxType; correction_of?: string; transaction?: '' | 'ordinary-domestic-goods' };
export type Draft = RecordBase & { revision: number; edit_index: number; entry: Partial<Entry> };
export type Issued = RecordBase & { number: string; result: Result; profile: Profile; document: { status: string } };
export type Invoice = Draft | Issued;
export type Preview = { page: number; pages: number; image: string; result: Result; address_warning?: string | null };
export type Theme = 'light' | 'dark' | 'system';
export type ProductionStatus = 'setup' | 'approval-required' | 'approved' | 'active';
export type LinkedNumberingConfig = {
  year: number; initial: number; padding: number; pad: boolean;
  use_prefix: boolean; prefix: string; use_year: boolean; separator: string; head: string;
};
export type LinkedNumbering = {
  next: string[]; currentNext?: string | null; lastKnown?: string | null;
  lastIssued?: string | null; lastIssuedOrdinal?: number; businessDate: string; dateMismatch: boolean;
  year: number; cursor: number; authority: string; authorityHolder?: 'desktop' | 'phone';
  authorityRevision?: number; localAuthorized?: boolean; minimumWidth: number; reason?: string;
  revision?: number; config?: LinkedNumberingConfig; locked?: boolean; preview?: string[];
  pendingChange?: (LinkedNumberingConfig & { baseRevision: number; reason: string; updated: string }) | null;
};
export type EditionInfo = {
  id: 'public' | 'private';
  name: string;
  label: string;
  version: string;
  subtitle: string;
  markStyle: 'receipt' | 'monochrome';
  isPrivate: boolean;
};
export type Initial = { desktop?: boolean; mobileLink?: boolean; edition?: EditionInfo; editionName?: string; productionStatus?: ProductionStatus; profile: Profile; states: Record<string, string>; record: Invoice; theme: Theme; preview: Preview; saved: boolean;
  preferences: { supply: string; auto_pdf: boolean; start_number: number }; appearance?: Appearance };
export const mode = () => document.querySelector<HTMLMetaElement>('meta[name="counter-mode"]')?.content;
export const isProduction = () => mode() === 'production';
export const isDesktop = () => mode() === 'candidate' || isProduction();
export const emptyEntry: Entry = { description: '', hsn: '', rate: null, quantity: '', unit: '', list_price: '', price: '' };
export const isIssued = (record: Invoice): record is Issued => 'number' in record;
export const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'The operation could not be completed.';

const rupees = new Intl.NumberFormat('en-IN');
export function money(paise?: string | null) {
  if (paise == null) return '—';
  const value = BigInt(paise);
  return '₹' + rupees.format(value / 100n) + '.' + String(value % 100n).padStart(2, '0');
}

async function request(action: string, data: object, options?: RequestInit) {
  const body = JSON.stringify(data);
  // Browsers limit the bytes available to requests that outlive the page.
  const keepalive = options?.keepalive && new Blob([body]).size <= 60 * 1024;
  const response = await fetch('/api/' + action, {
    ...options, keepalive, method: 'POST', body,
    headers: { 'X-Counter-037': 'billing', 'Content-Type': 'application/json' },
  }).catch((error: unknown) => {
    if (options?.signal?.aborted) throw error;
    throw Error('Billing Studio could not reach its local data service. Check the preview and retry.');
  });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw Error(result.error || 'Billing Studio could not reach the local data service.');
  }
  return response;
}

export async function api<T>(action: string, data: object = {}, options?: RequestInit): Promise<T> {
  return (await request(action, data, options)).json();
}

export async function download(record: Invoice) {
  await downloadFile('export', record, isProduction() ? 'COUNTER-037.pdf' : 'COUNTER-037-TEST.pdf');
}

export async function downloadFile(action: string, data: object, fallback: string) {
  const response = await request(action, data);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  const disposition = response.headers.get('Content-Disposition') || '';
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const asciiMatch = disposition.match(/filename="([^"]+)"/)?.[1];
  let chosen = fallback;
  if (utf8Match) {
    try { chosen = decodeURIComponent(utf8Match); } catch { chosen = asciiMatch || fallback; }
  } else if (asciiMatch) {
    chosen = asciiMatch;
  }
  link.download = chosen;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
  if (!isDesktop()) notify('Download requested · ' + chosen);
}

export async function openPrintable(record: Promise<Invoice>) {
  if (isDesktop()) {
    const invoice = await record;
    if (!isIssued(invoice)) throw Error('Select an issued invoice before printing.');
    window.location.assign('/desktop-command/print/' + encodeURIComponent(invoice.id));
    return;
  }
  const tab = window.open('about:blank', '_blank');
  if (!tab) {
    await download(await record);
    return;
  }
  tab.opener = null;
  try {
    const response = await request('export', await record);
    const url = URL.createObjectURL(await response.blob());
    tab.location.replace(url);
    window.setTimeout(() => URL.revokeObjectURL(url), 120_000);
  } catch (error) {
    tab.close();
    throw error;
  }
}

type SaveState = 'new' | 'unsaved' | 'saving' | 'saved' | 'failed' | 'issued';

export function useDraft(initial: Invoice, saved: boolean, report: (error: unknown) => void) {
  const [record, setRecord] = useState(initial);
  const [status, setStatus] = useState<SaveState>(isIssued(initial) ? 'issued' : saved ? 'saved' : 'new');
  const current = useRef(initial);
  const lastSaved = useRef(!isIssued(initial) && saved ? initial.revision : -1);
  const scheduled = useRef<number>();
  const queue = useRef<Promise<boolean>>(Promise.resolve(true));

  const save = useCallback((force = false, keepalive = false) => {
    window.clearTimeout(scheduled.current);
    scheduled.current = undefined;
    const snapshot = current.current;
    if (isIssued(snapshot)) return Promise.resolve(true);
    const operation = async () => {
      if (current.current.id !== snapshot.id) return true;
      if (lastSaved.current >= snapshot.revision || (!force && snapshot.revision === 0)) return true;
      setStatus('saving');
      try {
        await api('save', { ...snapshot, base_revision: lastSaved.current }, keepalive ? { keepalive: true } : undefined);
        if (current.current.id === snapshot.id && !isIssued(current.current)) {
          lastSaved.current = snapshot.revision;
          setStatus(current.current.revision === snapshot.revision ? 'saved' : 'unsaved');
        }
        return true;
      } catch (error) {
        if (current.current.id === snapshot.id) {
          setStatus('failed');
          report(error);
        }
        return false;
      }
    };
    queue.current = queue.current.then(operation);
    return queue.current;
  }, [report]);

  const update = useCallback((patch: Partial<Omit<Draft, 'id' | 'revision'>>) => {
    if (isIssued(current.current)) return;
    const next = { ...current.current, ...patch, revision: current.current.revision + 1 };
    current.current = next;
    setRecord(next);
    setStatus('unsaved');
    if (scheduled.current === undefined) scheduled.current = window.setTimeout(() => { void save(); }, 600);
  }, [save]);

  const load = useCallback((invoice: Invoice, saved: boolean) => {
    window.clearTimeout(scheduled.current);
    scheduled.current = undefined;
    current.current = invoice;
    lastSaved.current = !isIssued(invoice) && saved ? invoice.revision : -1;
    setStatus(isIssued(invoice) ? 'issued' : saved ? 'saved' : 'new');
    setRecord(invoice);
  }, []);

  const dirty = () => !isIssued(current.current) && current.current.revision > Math.max(0, lastSaved.current);

  useEffect(() => {
    const unload = (event: BeforeUnloadEvent) => {
      if (dirty()) {
        event.preventDefault();
        event.returnValue = true;
      }
    };
    const hidden = () => { if (document.hidden && dirty()) void save(false, true); };
    const flush = async (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      if (!/^[0-9a-f]{24}$/.test(id)) return;
      const state = document.documentElement.dataset;
      let saved: boolean;
      do { saved = await save(); } while (saved && dirty());
      if (state.closeState === `pending:${id}`) state.closeState = `${saved ? 'ready' : 'failed'}:${id}`;
    };
    window.addEventListener('beforeunload', unload);
    document.addEventListener('visibilitychange', hidden);
    document.addEventListener('counter:flush', flush);
    return () => {
      window.removeEventListener('beforeunload', unload);
      document.removeEventListener('visibilitychange', hidden);
      document.removeEventListener('counter:flush', flush);
      window.clearTimeout(scheduled.current);
    };
  }, [save]);
  return { record, current, status, update, load, save, dirty,
    settled: () => queue.current, savedRevision: () => lastSaved.current };
}

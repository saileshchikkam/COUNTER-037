import { useContext, useDeferredValue, useEffect, useRef, useState } from 'react';
import type { FormEvent, MouseEvent, ReactNode } from 'react';
import { FinancialRevision, api, download, downloadFile, errorMessage, isDesktop, isProduction, money, openPrintable, taxLabels } from './billing';
import type { Invoice, Party, Preview as Page, TaxType } from './billing';
import { Button, Dialog, Field, IconButton, Select } from './material';
import type { SelectOption } from './material';
import { Preview } from './Preview';
import './invoice-book.css';

const now = new Date();
const currentYear = now.getFullYear();
const currentMonth = now.getMonth() + 1;
const monthLabels = Array.from({ length: 12 }, (_, index) =>
  new Intl.DateTimeFormat('en-IN', { month: 'long' }).format(new Date(2020, index, 1)));
const dateFormat = new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
const taxOptions: SelectOption[] = [['', 'All'], ...Object.entries(taxLabels) as SelectOption[]];
const classifications = { b2c: 'Retail / B2C', b2b: 'Business / B2B', uin: 'UIN holder', invalid: 'Invalid GSTIN / UIN' };
const statuses = { issued: 'Issued', draft: 'Draft', voided: 'Voided (test)' };
const baseFilters = { tax_type: '', customer: '', rate: '', status: 'issued', from: '', to: '', query: '' };
type Filters = typeof baseFilters;
type Row = { id: string; revision?: number; number?: string; date: string; party: Party; gross: string;
  tax_type: TaxType; rates: number[]; customer: keyof typeof classifications; status: keyof typeof statuses;
  void_reason?: string; void_at?: string; original_number?: string };
type Year = { years: number[]; months: { month: number; count: number; gross: string }[] };
type Totals = { count: number; gross: string; taxable: string; tax: string };
type GstRow = Omit<Totals, 'count'> & { rate: number | null; lines: number; cgst: string; sgst: string; igst: string };
type Month = { monthly: Totals; filtered: Totals; count: number; gst: GstRow[]; page: number; page_count: number;
  days: { date: string; count: number; issued_count: number; gross: string; records: Row[] }[] };
type Confirm = { kind: 'delete' | 'void'; row: Row };
export type BookRoute = { year: number; month?: number };
type Navigate = (path: string) => void;
const years: SelectOption[] = Array.from({length: 100}, (_, index) => {
  const label = String(2099 - index);
  return [label, label];
});

export function bookRoute(path: string): BookRoute | undefined {
  const match = /^\/invoice-book(?:\/(\d{4})(?:\/(\d{2}))?)?\/?$/.exec(path);
  if (!match) return;
  const year = Number(match[1] ?? currentYear);
  const month = Number(match[2] ?? 0);
  if (year < 2000 || year > 2099 || (match[2] && (month < 1 || month > 12))) return;
  return { year, month: month || undefined };
}

function bookPath(year: number, month?: number) {
  return '/invoice-book/' + year + (month ? '/' + String(month).padStart(2, '0') : '');
}

function formatDate(date: string) {
  return dateFormat.format(new Date(date + 'T00:00:00'));
}

function useData<T>(action: string, request: string) {
  const synchronized = useContext(FinancialRevision);
  const [result, setResult] = useState<{ request: string; data?: T; error?: string }>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void api<T>(action, JSON.parse(request), { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ request, data }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ request, error: errorMessage(error) }); });
    return () => controller.abort();
  }, [action, request, revision, synchronized]);
  const reload = () => { setResult(undefined); setRevision(value => value + 1); };
  return { data: result?.request === request ? result.data : undefined, latest: result?.data,
    error: result?.request === request ? result.error : undefined, reload };
}

function ResultState({ error, reload }: { error?: string; reload: () => void }) {
  return error ? <div className="book-message" role="alert">
    <p>{error}</p><Button onClick={reload}>Retry</Button>
  </div> : <md-linear-progress indeterminate aria-label="Loading Invoice Book" />;
}

function YearView({ year, navigate }: { year: number; navigate: Navigate }) {
  const { data, error, reload } = useData<Year>('book-year', JSON.stringify({ year }));
  const changeYear = (value: number) => navigate(bookPath(value));
  const follow = (event: MouseEvent<HTMLAnchorElement>) => {
    if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    navigate(event.currentTarget.pathname);
  };
  return <>
    <div className="book-heading">
      <h1>Invoice Book</h1>
      <div className="book-navigation">
        <IconButton icon="left" label="Previous year" disabled={year === 2000} onClick={() => changeYear(year - 1)} />
        <Select label="Year" value={String(year)} options={years}
          onValue={value => changeYear(Number(value))} />
        <IconButton icon="right" label="Next year" disabled={year === 2099} onClick={() => changeYear(year + 1)} />
      </div>
    </div>
    {data ? <div className="book-months">
      {data.months.map(({ month, count, gross }) => <a key={month} href={bookPath(year, month)} onClick={follow}
        aria-current={year === currentYear && month === currentMonth ? 'date' : undefined}>
        <h2>{monthLabels[month - 1]}</h2>
        <span>{count} issued {count === 1 ? 'invoice' : 'invoices'}</span>
        <strong>{money(gross)}</strong>
      </a>)}
    </div> : <ResultState error={error} reload={reload} />}
  </>;
}

function Metrics({ title, values, children, compact }: { title: string; values: Totals; children?: ReactNode; compact?: boolean }) {
  return <section className="book-metrics" aria-label={title}>
    <h2 className={compact ? 'sr-only' : undefined}>{title}</h2>
    {children}
    <dl>
      <div><dt>Issued invoices</dt><dd>{values.count}</dd></div>
      <div><dt>Total sales</dt><dd>{money(values.gross)}</dd></div>
      <div><dt>Taxable value</dt><dd>{money(values.taxable)}</dd></div>
      <div><dt>Included GST</dt><dd>{money(values.tax)}</dd></div>
    </dl>
  </section>;
}

function Breakdown({ rows }: { rows: GstRow[] }) {
  const labels = ['GST rate', 'Product lines', 'Gross sales', 'Taxable value', 'CGST', 'SGST', 'IGST', 'Included GST'];
  const cells = (row: GstRow) => <>
    <th scope="row">{row.rate ? row.rate + '%' : 'Total'}</th><td>{row.lines}</td>
    {[row.gross, row.taxable, row.cgst, row.sgst, row.igst, row.tax].map((value, index) =>
      <td key={index}>{money(value)}</td>)}
  </>;
  return <section className="book-breakdown" aria-label="Monthly GST breakdown">
    <h2>Monthly GST breakdown</h2>
    <div className="table-scroll"><table>
      <thead><tr>{labels.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{rows.filter(row => row.rate != null).map(row => <tr key={row.rate}>{cells(row)}</tr>)}</tbody>
      <tfoot><tr>{cells(rows[rows.length - 1])}</tr></tfoot>
    </table></div>
  </section>;
}

type Action = 'view' | 'edit' | 'delete' | 'duplicate' | 'correction' | 'void' | 'download' | 'print';
function RowActions({ row, busy, onAction }: { row: Row; busy: boolean; onAction: (action: Action, row: Row) => void }) {
  const menu = useRef<HTMLElementTagNameMap['md-menu']>(null);
  const anchor = 'record-actions-' + row.id;
  const actions: [Action, string][] = row.status === 'draft'
    ? [['edit', 'Open draft for editing'], ['duplicate', 'Duplicate into new draft'], ['download', 'Download draft PDF'], ['delete', 'Delete draft']]
    : [['view', 'View complete invoice'], ['download', 'Download PDF'], ['print', isDesktop() ? 'Print invoice' : 'Open printable PDF'],
      ['duplicate', 'Duplicate into new draft'], ...(!isProduction() && row.number?.startsWith('TST/')
        ? [['correction', 'Create linked correction draft'], ...(row.status === 'issued' ? [['void', 'Void test invoice']] : [])] as [Action, string][]
        : [])];
  return <>
    <IconButton id={anchor} label={'Actions for ' + (row.number ?? (row.party.name || 'unnamed draft'))} icon="more"
      popup="menu" disabled={busy} onClick={() => menu.current?.show()} />
    <md-menu ref={menu} anchor={anchor} positioning="fixed" aria-label="Invoice actions">
      {actions.map(([action, label]) => <md-menu-item key={action} type="button" aria-label={label} onClick={() => onAction(action, row)}>
        <span slot="headline">{label}</span>
      </md-menu-item>)}
    </md-menu>
  </>;
}

function DocumentDialog({ row, invoice, close }: { row: Row; invoice: Invoice; close: () => void }) {
  const [number, setNumber] = useState(0);
  const [recover, setRecover] = useState(false);
  const [issue, setIssue] = useState('');
  const [working, setWorking] = useState(false);
  const { data, error, reload } = useData<Page & { missing?: boolean }>('book-document',
    JSON.stringify({ id: invoice.id, page: number, recover }));
  const run = async (operation: () => Promise<void>) => {
    setIssue('');
    setWorking(true);
    try { await operation(); } catch (problem) { setIssue(errorMessage(problem)); }
    finally { setWorking(false); }
  };
  const ready = !!data && !data.missing && !working;
  return <Dialog title={row.number ?? 'Invoice preview'} size="document" close={close} actions={<>
    <Button onClick={close}>Close invoice</Button>
    <Button kind="outlined" disabled={!ready} onClick={() => void run(() => download(invoice))}>Download PDF</Button>
    <Button kind="outlined" disabled={!ready} onClick={() => void run(() => openPrintable(Promise.resolve(invoice)))}>{isDesktop() ? 'Print invoice' : 'Open printable PDF'}</Button>
    <Button disabled={working} onClick={() => void run(() => downloadFile('book-xlsx', { scope: 'invoice', id: invoice.id }, 'Invoice.xlsx'))}>
      Export invoice XLSX
    </Button>
  </>}>
    {row.status === 'voided' && <p>Voided locally for testing. {row.void_reason}</p>}
    {row.original_number && <p>Linked correction for {row.original_number}</p>}
    {issue && <p role="alert" className="field-error">{issue}</p>}
    {error ? <ResultState error={error} reload={reload} /> : data?.missing
      ? <div className="book-message"><p>The archived PDF is missing. Recover it using the saved invoice if its original template is available.</p>
        <Button kind="outlined" onClick={() => setRecover(true)}>Recover saved PDF</Button></div>
      : <div className="book-preview">
        <Preview idPrefix="book-" page={data} loading={!data} changePage={setNumber} directFit />
      </div>}
  </Dialog>;
}

function MonthView({ year, month, navigate, openDraft, deleteDraft }: {
  year: number; month: number; navigate: Navigate;
  openDraft: (row: Row, action: 'edit' | 'duplicate' | 'correction') => Promise<void>;
  deleteDraft: (id: string, revision: number) => Promise<void>;
}) {
  const [filters, setFilters] = useState(() => {
    const number = new URLSearchParams(window.location.hash.slice(1)).get('invoice');
    return number ? { ...baseFilters, query: number, status: '' } : baseFilters;
  });
  const query = useDeferredValue(filters.query);
  const [page, setPage] = useState(1);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<{ text: string; error?: boolean }>();
  const [confirm, setConfirm] = useState<Confirm>();
  const [reason, setReason] = useState('');
  const [view, setView] = useState<{ row: Row; invoice: Invoice }>();
  const [exportMode, setExportMode] = useState('month');
  const [exportOpen, setExportOpen] = useState(false);
  const [exportFrom, setExportFrom] = useState('');
  const [exportTo, setExportTo] = useState('');
  const { data, latest, error, reload } = useData<Month>('book-month', JSON.stringify({ year, month, filters: { ...filters, query }, page }));
  const hasFilters = Object.entries(filters).some(([key, value]) => value !== baseFilters[key as keyof Filters]);
  const update = (key: keyof Filters, value: string) => {
    setFilters(current => ({ ...current, [key]: value }));
    setPage(1);
  };
  const shiftMonth = (amount: number) => {
    const next = new Date(year, month - 1 + amount, 1);
    navigate(bookPath(next.getFullYear(), next.getMonth() + 1));
  };
  const run = async (operation: () => Promise<void>) => {
    setPending(true);
    setMessage(undefined);
    try { await operation(); }
    catch (problem) { setMessage({ text: errorMessage(problem), error: true }); }
    finally { setPending(false); }
  };
  const onAction = (action: Action, row: Row) => {
    if (action === 'delete' || action === 'void') {
      setMessage(undefined);
      setReason('');
      setConfirm({ kind: action, row });
      return;
    }
    if (action === 'edit' || action === 'duplicate' || action === 'correction') {
      void run(() => openDraft(row, action));
      return;
    }
    const record = api<Invoice>('record', { id: row.id, issued: row.status !== 'draft', activate: false });
    void run(async () => {
      if (action === 'print') await openPrintable(record);
      else {
        const invoice = await record;
        if (action === 'download') await download(invoice);
        else setView({ row, invoice });
      }
    });
  };
  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    if (!confirm || pending) return;
    void run(async () => {
      if (confirm.kind === 'delete') await deleteDraft(confirm.row.id, confirm.row.revision!);
      else await api('book-void', { id: confirm.row.id, reason });
      setMessage({ text: confirm.kind === 'delete' ? 'Draft deleted.' : 'Test invoice voided locally.' });
      setConfirm(undefined);
      reload();
    });
  };
  const stateFilters: { key: keyof Filters; label: string; options: SelectOption[] }[] = [
    { key: 'status', label: 'Status', options: isProduction() ? [['', 'All'], ['issued', 'Issued'], ['draft', 'Draft']]
      : [['', 'All'], ['issued', 'Issued'], ['draft', 'Draft'], ['voided', 'Voided (test)']] },
    { key: 'tax_type', label: 'Tax Type', options: taxOptions },
    { key: 'customer', label: 'Customer type', options: [['', 'All'], ['b2c', classifications.b2c], ['b2b', classifications.b2b]] },
    { key: 'rate', label: 'GST rate', options: [['', 'All'], ['5', 'Contains 5% products'], ['18', 'Contains 18% products']] },
  ];
  return <>
    <div className="book-heading">
      <div>
        <Button className="book-back" icon="left" onClick={() => navigate(bookPath(year))}>Year overview</Button>
        <h1>{monthLabels[month - 1]} {year}</h1>
      </div>
      <div className="book-navigation">
        <IconButton label="Previous month" icon="left" disabled={year === 2000 && month === 1} onClick={() => shiftMonth(-1)} />
        <IconButton label="Next month" icon="right" disabled={year === 2099 && month === 12} onClick={() => shiftMonth(1)} />
      </div>
    </div>
    {latest && <Metrics title="Monthly issued totals" values={latest.monthly} compact />}
    <section className="book-filters" aria-label="Filter invoice records">
      <div className="book-filter-toolbar">
        <Field label="Search invoices and parties" value={filters.query} type="search" max={120} onValue={value => update('query', value)} />
        <Select label="Status" value={filters.status} options={stateFilters[0].options} onValue={value => update('status', value)} />
        <Button onClick={() => { setFilters(baseFilters); setPage(1); }} disabled={!hasFilters}>Clear filters</Button>
        <Button kind="outlined" icon="download" onClick={() => setExportOpen(true)}>Export Excel</Button>
      </div>
      <div className="book-filter-fields">
        {stateFilters.slice(1).map(({ key, label, options }) => <Select key={key} label={label} options={options} value={filters[key]}
          onValue={value => update(key, value)} />)}
        <Field label="From date" type="date" value={filters.from} onValue={value => update('from', value)} />
        <Field label="To date" type="date" value={filters.to} onValue={value => update('to', value)} />
      </div>
    </section>
    {message && !confirm && !exportOpen && <p className="book-message" role={message.error ? 'alert' : 'status'}>{message.text}</p>}
    {data ? <>
      {hasFilters && <p className="book-filtered" role="status">
        {data.count} matching {data.count === 1 ? 'record' : 'records'} · {data.filtered.count} issued ·
        {' '}{money(data.filtered.gross)} sales · {money(data.filtered.tax)} included GST
      </p>}
      {data.days.length ? <div className="book-records-wrap">
        <table className="book-records" aria-label="Invoices grouped by date">
          <thead><tr>{['Invoice number', 'Party', 'Classification / GSTIN', 'Tax type', 'GST rates', 'Grand total', 'Status', 'Actions']
            .map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          {data.days.map(day => <tbody key={day.date}>
            <tr className="book-day"><th colSpan={8} scope="rowgroup">
              <div className="book-day-summary"><strong>{formatDate(day.date)}</strong>
                <span>{day.issued_count} issued · {money(day.gross)} issued sales</span>
                {day.issued_count > 0 && <Button icon="download" disabled={pending}
                  onClick={() => void run(() => downloadFile('book-xlsx',
                    { year, month, scope: 'daily', filters: { from: day.date, to: day.date } }, 'Daily Sales.xlsx'))}>
                  Export day
                </Button>}
              </div>
            </th></tr>
            {day.records.map(row => <tr key={row.id} onClick={event => {
              if (!pending && !event.defaultPrevented && !(event.target as HTMLElement).closest('md-icon-button, md-menu, md-text-button')) {
                onAction(row.status === 'draft' ? 'edit' : 'view', row);
              }
            }}>
              <td data-label="Invoice">{row.number ?? 'Draft'}
                {row.original_number && <small>Correction for {row.original_number}</small>}</td>
              <td data-label="Party">{row.party.name || 'Customer'}</td>
              <td data-label="Classification">{classifications[row.customer]}{row.party.gstin && <small>{row.party.gstin}</small>}</td>
              <td data-label="Tax type">{taxLabels[row.tax_type]}</td>
              <td data-label="GST rates">{[...new Set(row.rates ?? [])].sort((a,b)=>a-b).map(rate=>rate + "%").join(", ") || "—"}</td>
              <td data-label="Grand total">{money(row.gross)}</td>
              <td data-label="Status">{statuses[row.status]}{row.void_reason && <small>{row.void_reason}</small>}</td>
              <td><div className="book-row-actions">
                <Button disabled={pending} onClick={() => onAction(row.status === 'draft' ? 'edit' : 'view', row)}>
                  {row.status === 'draft' ? 'Edit draft' : 'View invoice'}
                </Button>
                <RowActions row={row} busy={pending} onAction={onAction} />
              </div></td>
            </tr>)}
          </tbody>)}
        </table>
      </div> : <p className="book-message">No records match this selection.</p>}
      {data.page_count > 1 && <div className="book-navigation book-pagination">
        <IconButton icon="left" label="Previous results page" disabled={data.page <= 1} onClick={() => setPage(data.page - 1)} />
        <span>Page {data.page} of {data.page_count}</span>
        <IconButton icon="right" label="Next results page" disabled={data.page >= data.page_count} onClick={() => setPage(data.page + 1)} />
      </div>}
      <details className="book-breakdown"><summary>Monthly GST breakdown</summary><Breakdown rows={data.gst} /></details>
    </> : <ResultState error={error} reload={reload} />}
    {exportOpen && <Dialog title="Export Excel" close={() => setExportOpen(false)} actions={<>
      <Button onClick={() => setExportOpen(false)}>Cancel</Button>
      <Button kind="filled" disabled={pending || (['daily','range'].includes(exportMode) && (!exportFrom || (exportMode === 'range' && !exportTo)))}
        onClick={() => void run(async () => {
          const selection = exportMode === 'filtered' ? filters : exportMode === 'daily' || exportMode === 'range'
            ? { from: exportFrom, to: exportMode === 'daily' ? exportFrom : exportTo } : {};
          await downloadFile('book-xlsx', { year, month, scope: exportMode, filters: selection }, 'Invoice Book.xlsx');
          setExportOpen(false);
        })}>Download XLSX</Button>
    </>}>
      <p>Excel exports are saved to Data Vault by reporting date and downloaded by your browser.</p>
      <Select label="Excel export scope" value={exportMode} onValue={setExportMode}
        options={[[ 'month', 'Entire month' ], [ 'daily', 'One day' ], [ 'range', 'Date range' ], [ 'filtered', 'Filtered records' ]]} />
      {(exportMode === 'daily' || exportMode === 'range') && <Field label={exportMode === 'daily' ? 'Sales date' : 'Export from'}
        type="date" value={exportFrom} onValue={setExportFrom} />}
      {exportMode === 'range' && <Field label="Export to" type="date" value={exportTo} onValue={setExportTo} />}
      {message?.error && <p role="alert" className="field-error">{message.text}</p>}
    </Dialog>}
    {view && <DocumentDialog row={view.row} invoice={view.invoice} close={() => setView(undefined)} />}
    {confirm && <Dialog title={confirm.kind === 'delete' ? 'Delete draft?' : 'Void test invoice?'} close={() => setConfirm(undefined)} actions={<>
      <Button onClick={() => setConfirm(undefined)} disabled={pending}>Cancel</Button>
      <Button kind="filled" onClick={submit} disabled={pending || (confirm.kind === 'void' && !reason.trim())}>
        {confirm.kind === 'delete' ? 'Delete draft' : 'Void test invoice'}
      </Button>
    </>}>
      {confirm.kind === 'delete' ? <p>Delete the saved draft for {confirm.row.party.name || 'this invoice'}?</p> : <>
        <p>This changes the local test status and records an audit entry. The original invoice and PDF are retained.</p>
        <p>Statutory GST cancellation is handled separately.</p>
        <Field label="Reason for test void" type="textarea" value={reason} max={500} onValue={setReason} disabled={pending} />
      </>}
      {message?.error && <p role="alert" className="field-error">{message.text}</p>}
    </Dialog>}
  </>;
}

export function InvoiceBook({ route, navigate, openDraft, deleteDraft }: {
  route: BookRoute; navigate: Navigate;
  openDraft: (row: Row, action: 'edit' | 'duplicate' | 'correction') => Promise<void>;
  deleteDraft: (id: string, revision: number) => Promise<void>;
}) {
  return <main id="invoice-book-content" className="invoice-book">
    {route.month ? <MonthView key={bookPath(route.year, route.month)} year={route.year} month={route.month}
      navigate={navigate} openDraft={openDraft} deleteDraft={deleteDraft} />
      : <YearView year={route.year} navigate={navigate} />}
  </main>;
}

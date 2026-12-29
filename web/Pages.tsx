import { DesktopLinkSettings } from './DesktopLink';
import { useContext, useEffect, useRef, useState } from 'react';
import { api, FinancialRevision, downloadFile, errorMessage, isDesktop, isProduction, mode, money, notify, openPrintable } from './billing';
import type { Invoice, Profile, Theme } from './billing';
import type { Appearance } from './appearance';
import { Button, Dialog, Field, Icon, Select } from './material';
import type { SelectOption } from './material';
import type { CatalogCustomer, CatalogProduct } from './Suggestion';
import './pages.css';

type CatalogRow = CatalogCustomer | CatalogProduct;
type CatalogKind = 'products' | 'customers';
type CatalogForm = Record<string, string>;
type Totals = { count: number; gross: string; taxable: string; tax: string };
type Gst = Totals & { rate: number | null; cgst: string; sgst: string; igst: string };
type Trend = Totals & { date: string };
type Report = { from: string; to: string; totals: Totals; retail: Totals; business: Totals; uin: Totals;
  gst: Gst[]; daily: Trend[]; monthly: Trend[]; products: [string, number][];
  recent_invoices: { number: string; date: string; gross: string }[] };
type VaultData = { database: string; healthy: boolean; primary: string; secondary: string;
  history: { name: string; type: string }[]; last: { name?: string; copies?: number }; error: string;
  pdf_path: string; excel_path: string; pdf_count: number; excel_count: number; periods: string[];
  last_pdf: string; last_excel: string; last_primary: string; last_secondary: string; secondary_path: string;
  archive_error: string; archive_pending: number; customer_names: boolean };
export type Preferences = { supply: string; auto_pdf: boolean; start_number: number };
export type Numbering = { year: string; series: string; initial: number; prefix: string; padding: number;
  revision: number; locked: boolean; last: string | null; next: string[]; mode: 'legacy' | 'custom';
  style_revision: number; use_prefix?: boolean; use_year?: boolean; pad?: boolean; separator?: string };

export function useResource<T>(action: string, parameters = '{}', enabled = true) {
  const synchronized = useContext(FinancialRevision);
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ parameters: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    void api<T>(action, JSON.parse(parameters), { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ parameters, data }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ parameters, error: errorMessage(error) }); });
    return () => controller.abort();
  }, [action, parameters, revision, enabled, synchronized]);
  return { data: result?.parameters === parameters ? result.data : undefined,
    error: result?.parameters === parameters ? result.error : undefined,
    refresh: () => setRevision(value => value + 1) };
}

function ResourceStatus({ error }: { error?: string }) {
  return error ? <p role="alert" className="field-error">{error}</p>
    : <md-linear-progress indeterminate aria-label="Loading local data" />;
}

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = async (action: () => Promise<void>) => {
    if (busy) return;
    setBusy(true); setError('');
    try { await action(); } catch (error) { setError(errorMessage(error)); }
    finally { setBusy(false); }
  };
  return { busy, error, run, clear: () => setError('') };
}

const productFields: [string, string][] = [['description', 'Product name'], ['hsn', 'HSN / SAC'], ['rate', 'GST rate'], ['unit', 'Unit'],
  ['list_price', 'List price'], ['price', 'Default selling price (incl. GST)'], ['category', 'Category'], ['aliases', 'Alternate names']];
const customerFields: [string, string][] = [['name', 'Customer name'], ['mobile', 'Mobile'], ['gstin', 'GSTIN / UIN'], ['address', 'Address']];
const rateOptions: SelectOption[] = [['', 'All rates'], ['5', '5%'], ['18', '18%']];
const displayType: Record<string, string> = { b2b: 'Business / B2B', b2c: 'Retail / B2C', uin: 'UIN holder', invalid: 'Invalid GSTIN' };

export function CatalogPage({ kind, navigate }: { kind: CatalogKind; navigate: (path: string) => void }) {
  const products = kind === 'products';
  const title = products ? 'Product Library' : 'Customer Directory';
  const noun = products ? 'product' : 'customer';
  const fields = products ? productFields : customerFields;
  const resource = useResource<CatalogRow[]>('catalog', JSON.stringify({ kind }));
  const operation = useAction();
  const [query, setQuery] = useState('');
  const [rate, setRate] = useState('');
  const [hsn, setHsn] = useState('');
  const [archived, setArchived] = useState('active');
  const [classification, setClassification] = useState('');
  const [sort, setSort] = useState('name');
  const [edit, setEdit] = useState<{ id?: string; form: CatalogForm }>();
  const [history, setHistory] = useState<CatalogCustomer>();
  const open = (row?: CatalogRow) => {
    operation.clear();
    setEdit({ id: row?.id, form: Object.fromEntries(fields.map(([key]) =>
      [key, String((row as unknown as CatalogForm)?.[key] ?? (key === 'rate' ? '5' : ''))])) });
  };
  const visible = (resource.data ?? []).filter(row => {
    const text = 'description' in row
      ? [row.description, row.hsn, row.category, row.aliases].join(' ')
      : [row.name, row.mobile, row.gstin].join(' ');
    const needle = query.trim().toLowerCase();
    const phone = /^[+\d ()-]+$/.test(needle) ? needle.replace(/\D/g, '').replace(/^(?:91|0)(?=[6-9]\d{9}$)/, '') : '';
    const match = text.toLowerCase().includes(needle) || (phone && 'mobile' in row && row.mobile.replace(/\D/g, '').includes(phone));
    return match && (archived === 'all' || !!row.archived === (archived === 'archived'))
      && ('description' in row ? ((!rate || String(row.rate) === rate) && row.hsn.includes(hsn.trim()))
        : (!classification || row.customer_type === classification));
  }).sort((a, b) => {
    if (!('description' in a && 'description' in b)) return 0;
    if (sort === 'recent') return (b.last_used ?? '').localeCompare(a.last_used ?? '');
    if (sort === 'frequent') return (b.usage ?? 0) - (a.usage ?? 0);
    return a.description.localeCompare(b.description);
  });
  const archive = (row: CatalogRow) => void operation.run(async () => {
    await api('catalog-archive', { kind, id: row.id, archived: !row.archived });
    resource.refresh();
  });
  return <main className="utility-page" id="page-content">
    <div className="utility-heading"><h1>{title}</h1><Button kind="filled" icon="plus" onClick={() => open()}>Add {noun}</Button></div>
    <div className="utility-fields">
      <Field label={products ? 'Search product or HSN' : 'Search name, mobile or GSTIN'} type="search" value={query} onValue={setQuery} />
      {products && <>
        <Select label="GST rate" value={rate} options={rateOptions} onValue={setRate} />
        <Field label="HSN / SAC" value={hsn} mode="numeric" onValue={setHsn} />
        <Select label="Sort" value={sort} onValue={setSort} options={[['name','Product name'],['recent','Recently used'],['frequent','Frequently sold']]} />
      </>}
      {!products && <Select label="Classification" value={classification} onValue={setClassification}
        options={[[ '', 'All' ], [ 'b2c', 'Retail / B2C' ], [ 'b2b', 'Business / B2B' ], [ 'uin', 'UIN holder' ]]} />}
      <Select label="Status" value={archived} onValue={setArchived} options={[['active','Active'],['archived','Archived'],['all','All']]} />
    </div>
    {!edit && operation.error && <p className="field-error" role="alert">{operation.error}</p>}
    {!resource.data ? <ResourceStatus error={resource.error} /> : visible.length ? <div className="table-scroll">
      <table><thead><tr>{(products
        ? ['Product', 'HSN / SAC', 'GST', 'Unit', 'List price', 'Default price', 'Last used price', 'Used', 'Actions']
        : ['Customer', 'Mobile', 'GSTIN / UIN', 'Classification', 'Issued purchases', 'Last purchase', 'Actions'])
        .map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{visible.map(row => <tr key={row.id}>
          {'description' in row ? <>
            <th scope="row">{row.description}{row.category && <small>{row.category}</small>}</th>
            <td>{row.hsn}</td><td>{row.rate}%</td><td>{row.unit}</td><td>{row.list_price ? '₹' + row.list_price : '—'}</td>
            <td>₹{row.price}</td><td>{row.last_price ? '₹' + row.last_price : '—'}</td><td>{row.usage ?? 0}<small>{row.last_used}</small></td>
          </> : <>
            <th scope="row">{row.name}<small>{row.address}</small></th><td>{row.mobile || '—'}
              {row.possible_duplicate && <small>Shared mobile number</small>}</td><td>{row.gstin || '—'}</td>
            <td>{displayType[row.customer_type ?? '']}</td><td>{row.history_ambiguous ? 'Review duplicate' : money(row.total)}</td>
            <td>{row.last_purchase || '—'}</td>
          </>}
          <td><div className="utility-actions">
            <Button onClick={() => open(row)}>Edit</Button>
            <Button disabled={operation.busy} onClick={() => archive(row)}>{row.archived ? 'Reactivate' : 'Archive'}</Button>
            {'name' in row && <Button onClick={() => setHistory(row)}>Purchases</Button>}
          </div></td>
        </tr>)}</tbody>
      </table></div> : <p>No {products ? 'products' : 'customers'} match this view.</p>}
    {edit && <Dialog size={products ? 'product' : 'customer'} title={edit.id ? 'Edit ' + noun : 'Add ' + noun} close={() => setEdit(undefined)} actions={<>
      <Button onClick={() => setEdit(undefined)} disabled={operation.busy}>Cancel</Button>
      <Button kind="filled" disabled={operation.busy} onClick={() => void operation.run(async () => {
        const value = products ? { ...edit.form, rate: Number(edit.form.rate) } : edit.form;
        await api('catalog-save', { kind, id: edit.id, value });
        setEdit(undefined); resource.refresh();
      })}>Save {noun}</Button>
    </>}>
      <div className={'utility-form ' + (products ? 'product-form' : 'customer-form')}>
        {fields.map(([key, label]) => <div key={key} className={'field-' + key}>
          {key === 'rate' ? <Select label={label} value={edit.form.rate} options={rateOptions.slice(1)}
            onValue={rate => setEdit({ ...edit, form: { ...edit.form, rate } })} />
            : <Field label={label} value={edit.form[key]} rows={key === 'address' ? 3 : undefined}
              type={key === 'address' ? 'textarea' : 'text'}
              onValue={value => setEdit({ ...edit, form: { ...edit.form, [key]: value } })} />}
        </div>)}
      </div>
      {operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    </Dialog>}
    {history && <Dialog title={history.name + ' · Purchase history'} close={() => setHistory(undefined)}>
      {history.history_ambiguous
        ? <p>More than one active profile matches this purchase history. Edit the identity or archive the duplicate to resolve it.</p>
        : <p>Total issued purchases {money(history.total)}</p>}
      {(history.history ?? []).map(invoice => <div key={invoice.id} className="utility-heading">
        <span>{invoice.issue_date} · {invoice.number} · {money(invoice.gross)}</span>
        <Button onClick={() => navigate('/invoice-book/' + invoice.issue_date.slice(0, 7).replace('-', '/'))}>Open month</Button>
      </div>)}
      {!history.history_ambiguous && !history.history?.length && <p>No issued purchases linked to this customer.</p>}
    </Dialog>}
  </main>;
}

export function ReportsPage() {
  const [period, setPeriod] = useState('monthly');
  const [date, setDate] = useState(() => {
    const local = new Date();
    return [local.getFullYear(), String(local.getMonth() + 1).padStart(2, '0'), String(local.getDate()).padStart(2, '0')].join('-');
  });
  const [to, setTo] = useState(date);
  const valid = period !== 'range' || to >= date;
  const { data, error } = useResource<Report>('reports', JSON.stringify({ date, period, to }), valid);
  const action = useAction();
  const trends = data && data.monthly.length > 1 ? data.monthly : data?.daily;
  return <main className="utility-page" id="page-content">
    <div className="utility-heading"><h1>Business Reports</h1>
      <Button kind="filled" disabled={!data || action.busy} onClick={() => void action.run(async () => {
        if (!data) return;
        await downloadFile('book-xlsx', { scope: period === 'daily' ? 'daily' : period === 'monthly' ? 'month' : 'range',
          report_period: period, year: Number(data.from.slice(0, 4)),
          month: Number(data.from.slice(5, 7)), filters: { from: data.from, to: data.to } }, 'Sales report.xlsx');
      })}>Export report</Button></div>
    <div className="report-controls">
      <Select label="Period" value={period} onValue={value => {
        setPeriod(value);
        if (value === 'daily' || value === 'monthly') {
          const local = new Date();
          setDate([local.getFullYear(), String(local.getMonth() + 1).padStart(2, '0'), String(local.getDate()).padStart(2, '0')].join('-'));
        }
      }} options={[
        ['daily','Today'],['monthly','This month'],['calendar','Calendar year'],['financial','Financial year'],['range','Custom date range']]} />
      {period !== 'daily' && period !== 'monthly' && <Field label={period === 'range' ? 'From' : 'Date in year'} type="date"
        value={date} onValue={value => { if (value) setDate(value); }} />}
      {period === 'range' && <Field label="To" type="date" value={to} onValue={value => { if (value) setTo(value); }} />}
    </div>
    {action.error && <p role="alert" className="field-error">{action.error}</p>}
    {!valid ? <p role="alert">End date must be on or after the start date.</p> : !data ? <ResourceStatus error={error} /> : <>
      <p>{data.from} to {data.to}</p>
      <dl className="report-overview">{([['Total sales', money(data.totals.gross)], ['Issued invoices', data.totals.count],
        ['Taxable value', money(data.totals.taxable)], ['Included GST', money(data.totals.tax)]] as const).map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <section><h2>Sales by customer type</h2><dl className="report-classifications">
        <div><dt>Retail</dt><dd>{money(data.retail.gross)}</dd></div>
        <div><dt>Registered business</dt><dd>{money(data.business.gross)}</dd></div>
        {data.uin.count > 0 && <div><dt>UIN holders</dt><dd>{money(data.uin.gross)}</dd></div>}
      </dl></section>
      <section><h2>GST by rate</h2><div className="table-scroll"><table><thead><tr>
        {['Rate','Gross sales','Taxable value','Included GST'].map(label => <th key={label} scope="col">{label}</th>)}
      </tr></thead><tbody>{data.gst.map(row => <tr key={row.rate ?? 'total'}><th scope="row">{row.rate ? row.rate + '%' : 'Total'}</th>
        {[row.gross,row.taxable,row.tax].map((value,index) => <td key={index}>{money(value)}</td>)}</tr>)}</tbody>
      </table></div><details><summary>Detailed tax breakdown</summary><div className="table-scroll"><table>
        <thead><tr>{['Rate','CGST','SGST','IGST'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{data.gst.map(row => <tr key={row.rate ?? 'total'}><th scope="row">{row.rate ? row.rate + '%' : 'Total'}</th>
          {[row.cgst,row.sgst,row.igst].map((value,index) => <td key={index}>{money(value)}</td>)}</tr>)}</tbody>
      </table></div></details></section>
      {trends && trends.length > 1 && <TrendSection label={data.monthly.length > 1 ? 'Monthly sales trend' : 'Daily sales trend'} rows={trends} />}
      <section><h2>Frequently sold products</h2>{data.products.length
        ? <table><thead><tr><th scope="col">Product</th><th scope="col">Invoice lines</th></tr></thead>
          <tbody>{data.products.map(([name,count]) => <tr key={name}><td>{name}</td><td>{count}</td></tr>)}</tbody></table>
        : <p>No products sold in this period.</p>}</section>
      {data.recent_invoices.length > 0 && <section><h2>Recent invoices in this period</h2>
        <div className="table-scroll"><table><thead><tr><th>Invoice number</th><th>Date</th><th>Gross sales</th></tr></thead>
          <tbody>{data.recent_invoices.map(row => <tr key={row.number}><th scope="row">{row.number}</th>
            <td>{row.date}</td><td>{money(row.gross)}</td></tr>)}</tbody></table></div></section>}
    </>}
  </main>;
}

function TrendSection({ label, rows }: { label: string; rows: Trend[] }) {
  const peak = rows.reduce((top, row) => BigInt(row.gross) > top ? BigInt(row.gross) : top, 1n);
  return <section><h2>{label}</h2>{rows.length ? <ul className="trend">
    {rows.map(row => <li key={row.date}><span>{row.date}</span>
      <meter min={0} max={100} value={Number(BigInt(row.gross) * 100n / peak)} aria-hidden="true" />
      <strong>{money(row.gross)}</strong></li>)}
  </ul> : <p>No issued sales in this period.</p>}</section>;
}

function backupTime(name?: string) {
  if (!name) return 'No backup recorded';
  const match = /^COUNTER-037-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})-/.exec(name);
  if (!match) return name;
  const [, year, month, day, hour, minute, second] = match;
  return new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
    .format(new Date(`${year}-${month}-${day}T${hour}:${minute}:${second}`));
}

export function VaultPage({ restore, navigate }: { restore: (name: string) => Promise<void>; navigate: (path: string) => void }) {
  const resource = useResource<VaultData>('vault');
  const operation = useAction();
  const [destination, setDestination] = useState<string>();
  const [confirm, setConfirm] = useState<string>();
  const [status, setStatus] = useState('');
  const [period, setPeriod] = useState('');
  const [query, setQuery] = useState('');
  const search = useResource<{ id: string; number: string; date: string; customer: string }[]>(
    'vault-search', JSON.stringify({ query: query.trim() }), !!query.trim());
  const execute = (action: () => Promise<void>) => void operation.run(async () => { setStatus(''); await action(); resource.refresh(); });
  const data = resource.data;
  const open = (kind: string) => execute(async () => { await api('vault-open', { kind, period }); });
  const timestamp = (iso: string) => iso ? new Date(iso).toLocaleString() : 'None yet';
  useEffect(() => {
    const onRefresh = () => resource.refresh();
    document.addEventListener('counter:vault-refresh', onRefresh);
    return () => document.removeEventListener('counter:vault-refresh', onRefresh);
  }, [resource]);
  useEffect(() => {
    if (!data?.archive_pending) return;
    const timer = window.setTimeout(resource.refresh, 1200);
    return () => window.clearTimeout(timer);
  }, [data]);
  return <section className="sp-page">
    <header className="sp-page-header">
      <h2>Data Vault</h2>
      <Button kind="filled" disabled={operation.busy} onClick={() => execute(async () => {
        const result = await api<{ name: string }>('vault-backup');
        setStatus('Verified backup saved · ' + result.name);
        notify('Backup created · ' + result.name);
      })}>Create backup</Button>
    </header>
    {status && <p role="status" className="sp-notice">{status}</p>}
    {!confirm && operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    {!data ? <ResourceStatus error={resource.error} /> : <>
      {data.error && <p role="alert" className="field-error">{data.error}</p>}
      <div className="sp-grid-2">
        <div className="sp-card sp-vault-card">
          <div className="sp-card-header">
            <h3>Invoice Archive</h3>
            <span className="sp-stat-pill">{data.pdf_count} PDFs</span>
          </div>
          <p className="quiet-text">Last copy · {timestamp(data.last_pdf)}</p>
          {data.archive_pending > 0 && <p role="status" className="quiet-text">Checking {data.archive_pending} invoice archives…</p>}
          {data.archive_error && <p role="alert" className="field-error">{data.archive_error}</p>}
          <div className="sp-action-row">
            <Button kind="outlined" onClick={() => open('pdf')}>Open archive</Button>
            <Button disabled={operation.busy} onClick={() => execute(async () => { await api('vault-archive-retry'); })}>Retry</Button>
          </div>
          {data.periods.length > 0 && <div className="sp-action-row">
            <Select className="sp-compact-select" label="Period" value={period} onValue={setPeriod} options={[
              ['', 'Choose a period'], ...[...new Set(data.periods.map(value => value.slice(0, 4)))].map(value => [value, value] as SelectOption),
              ...data.periods.map(value => [value, value] as SelectOption)]} />
            <Button disabled={!period} onClick={() => open('period')}>Open folder</Button>
          </div>}
        </div>
        <div className="sp-card sp-vault-card">
          <div className="sp-card-header">
            <h3>Excel Reports</h3>
            <span className="sp-stat-pill">{data.excel_count} reports</span>
          </div>
          <p className="quiet-text">Last copy · {timestamp(data.last_excel)}</p>
          <div className="sp-action-row">
            <Button kind="outlined" onClick={() => open('excel')}>Open reports</Button>
          </div>
        </div>
        <div className="sp-card sp-vault-card">
          <div className="sp-card-header">
            <h3>Database Backups</h3>
            <span className={'sp-badge ' + (data.healthy ? 'sp-badge-connected' : 'sp-badge-revoked')}>
              {data.healthy ? 'Integrity ok' : 'Check failed'}
            </span>
          </div>
          <p className="quiet-text">Last backup · {backupTime(data.last_primary || data.last.name) || 'None yet'}</p>
          <div className="sp-action-row">
            <Button kind="outlined" onClick={() => open('primary')}>Open backups</Button>
          </div>
        </div>
        <div className="sp-card sp-vault-card">
          <div className="sp-card-header">
            <h3>Secondary Backup</h3>
            <span className="sp-stat-pill">{data.secondary_path ? 'Configured' : 'Optional'}</span>
          </div>
          <p className="quiet-text">Last verified · {backupTime(data.last_secondary) || 'None yet'}</p>
          <div className="sp-action-row">
            <Button kind="outlined" disabled={!data.secondary_path} onClick={() => open('secondary')}>Open folder</Button>
            {isDesktop() && <Button onClick={() => { window.location.assign('/desktop-command/pick-secondary'); }}>Browse…</Button>}
          </div>
        </div>
      </div>

      <div className="sp-card">
        <h3>Find archived invoices</h3>
        <Field label="Invoice number, customer or date" type="search" value={query} max={120} onValue={setQuery} />
        {query.trim() && (search.error ? <p role="alert" className="field-error">{search.error}</p> : search.data ? <>
          {search.data.length === 0 && <p className="quiet-text">No matching invoices.</p>}
          {search.data.map(row => <div className="preference-row" key={row.id}>
            <span><strong>{row.number}</strong> · {row.date}{row.customer && ` · ${row.customer}`}</span>
            <div className="sp-action-row">
              <Button onClick={() => execute(() => openPrintable(api<Invoice>('record', { id: row.id, issued: true, activate: false })))}>Open PDF</Button>
              <Button onClick={() => execute(async () => { await api('vault-open', { kind: 'document', id: row.id }); })}>Folder</Button>
              <Button onClick={() => navigate(`/invoice-book/${row.date.slice(0, 7).replace('-', '/')}#invoice=${encodeURIComponent(row.number)}`)}>Invoice Book</Button>
            </div>
          </div>)}
        </> : <ResourceStatus />)}
      </div>

      <div className="sp-card">
        <h3>Secondary backup destination</h3>
        <p className="quiet-text">Keep a separate removable drive or external folder. A folder on the same physical drive does not protect against drive failure.</p>
        <div className="sp-destination-row">
          <Field label="Existing local folder" value={destination ?? data.secondary} onValue={setDestination} />
          <div className="sp-action-row">
            {isDesktop() && <Button kind="outlined" onClick={() => { window.location.assign('/desktop-command/pick-secondary'); }}>Browse…</Button>}
            <Button kind="outlined" disabled={operation.busy || destination === undefined} onClick={() => execute(async () => {
              await api('vault-secondary', { folder: destination }); setDestination(undefined); setStatus('Secondary destination updated.');
            })}>Save destination</Button>
          </div>
        </div>
      </div>

      <div className="sp-card">
        <h3>Backup history</h3>
        {data.history.length ? <div className="table-scroll"><table>
          <thead><tr><th scope="col">Snapshot</th><th scope="col">Type</th><th scope="col">Actions</th></tr></thead>
          <tbody>{data.history.map(row => <tr key={row.name}><td title={row.name}>{backupTime(row.name)}</td><td>{row.type}</td><td><div className="sp-action-row">
            <Button disabled={operation.busy} onClick={() => execute(async () => {
              await api('verify-backup', { name: row.name }); setStatus('Checksum and database verified · ' + row.name);
            })}>Verify</Button>
            <Button disabled={operation.busy} onClick={() => { operation.clear(); setConfirm(row.name); }}>Restore</Button>
          </div></td></tr>)}</tbody></table></div> : <p className="quiet-text">No backups yet.</p>}
      </div>

      <details className="sp-card sp-details">
        <summary>Storage details</summary>
        <dl className="sp-kv-grid sp-kv-stack">
          <div><dt>Invoice Archive path</dt><dd className="sp-mono">{data.pdf_path}</dd></div>
          <div><dt>Excel Reports path</dt><dd className="sp-mono">{data.excel_path}</dd></div>
          <div><dt>Database Backups path</dt><dd className="sp-mono">{data.primary}</dd></div>
          <div><dt>Live database file</dt><dd className="sp-mono">{data.database}</dd></div>
          <div><dt>Secondary Backup path</dt><dd className="sp-mono">{data.secondary_path || 'Not configured'}</dd></div>
        </dl>
      </details>
    </>}
    {confirm && <Dialog title={isProduction() ? 'Restore this backup?' : 'Restore this test backup?'} close={() => setConfirm(undefined)} actions={<>
      <Button disabled={operation.busy} onClick={() => setConfirm(undefined)}>Cancel</Button>
      <Button kind="filled" disabled={operation.busy} onClick={() => execute(async () => {
        await restore(confirm); setConfirm(undefined); setStatus('Test backup restored. Recovery copy saved.');
      })}>Confirm and restore backup</Button>
    </>}>
      <p>Compare this snapshot with the latest invoices and numbering history, including other backups. Confirm only after checking for later invoices.</p>
      <p>The application verifies the backup and saves a recovery copy before restoring.</p><p>{backupTime(confirm)}</p>
      {operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    </Dialog>}
  </section>;
}

const settingsGroups = [
  ['Business', [['profile', 'Business Profile', 'building'], ['invoice', 'Invoice Settings', 'hash'], ['documents', 'Documents and Storage', 'save'], ['vault', 'Data Vault', 'save']]],
  ['Preferences', [['appearance', 'Appearance', 'sun'], ['shortcuts', 'Keyboard Shortcuts', 'keyboard']]],
  ['Support', [['about', 'About', 'info']]],
] as const;

type SoftwareUpdateState = {
  version: string; latest?: string; state: string; configured: boolean; checked?: string;
  notes?: string; bytes?: number; progress?: number; message?: string; signedPublisher?: boolean;
  edition?: string; channel?: string;
};
function SoftwareUpdatesPanel({ edition, mobileLink }: { edition?: import('./billing').EditionInfo; mobileLink?: boolean }) {
  const [updates, setUpdates] = useState<SoftwareUpdateState>();
  const previousUpdate = useRef('');
  const [access, setAccess] = useState('');
  const [report, setReport] = useState<object>();
  const [message, setMessage] = useState('');
  const operation = useAction();
  const busy = updates?.state === 'checking' || updates?.state === 'downloading';
  useEffect(() => {
    let active = true;
    const refresh = () => void api<SoftwareUpdateState>('private-update-status')
      .then(value => { if (active) setUpdates(value); }).catch(() => {});
    refresh();
    const interval = busy ? window.setInterval(refresh, 750) : undefined;
    return () => { active = false; window.clearInterval(interval); };
  }, [busy]);
  useEffect(() => {
    const key = updates?.state + ':' + (updates?.latest ?? '');
    if (key === previousUpdate.current) return;
    previousUpdate.current = key;
    if (updates?.state === 'available' && updates.latest) notify('Update available · ' + updates.latest, false, true);
    if (updates?.state === 'ready' && updates.latest) notify('Update downloaded · ' + updates.latest, false, true);
    if (updates?.state === 'error') notify(updates.message || 'Update verification failed', true);
  }, [updates]);
  const check = (action: 'check' | 'download') => void operation.run(async () =>
    setUpdates(await api<SoftwareUpdateState>('private-update-' + action, { access })));
  const saveReport = () => {
    if (!report) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url; link.download = 'COUNTER-diagnostic.json'; link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 30000);
  };
  const isPrivate = edition?.isPrivate ?? false;
  return <section className="sp-page">
    <header className="sp-page-header">
      <h2>Software Updates</h2>
      <span className="sp-stat-pill">{edition?.label ?? 'Public edition'}</span>
    </header>

    <div className="sp-card">
      <div className="sp-card-header">
        <h3>Application updates</h3>
        <span className={'sp-badge ' + (updates?.configured ? 'sp-badge-connected' : 'sp-badge-waiting')}>
          {updates?.configured ? ({ idle: 'Ready to check', checking: 'Checking', current: 'Up to date', available: 'Update available', manual: 'Manual update available', downloading: 'Downloading', ready: 'Ready to install', error: 'Unable to check' }[updates.state] ?? updates.state) : 'Service unavailable'}
        </span>
      </div>
      <dl className="sp-kv-grid">
        <div><dt>Installed version</dt><dd className="sp-mono">{updates?.version ?? edition?.version ?? '—'}</dd></div>
        <div><dt>Update channel</dt><dd>{isPrivate ? 'Restricted updates' : 'Public releases'}</dd></div>
        <div><dt>Availability</dt><dd>{updates?.latest ? `Version ${updates.latest} (${Math.ceil((updates.bytes ?? 0) / 1048576)} MB)` : updates?.configured ? (updates.state === 'current' ? 'Up to date' : 'Check to verify') : 'Service not configured'}</dd></div>
        <div><dt>Last successful check</dt><dd>{updates?.checked ? new Date(updates.checked).toLocaleString() : 'Not checked'}</dd></div>
      </dl>
      {!updates?.configured ? (
        <p className="quiet-text">Remote update delivery is not configured on this installation. Verified local installers remain supported.</p>
      ) : <div className="sp-action-row">
        {isPrivate&&<Field label="Temporary update access" type="password" value={access} onValue={setAccess} />}
        <Button kind="outlined" disabled={(isPrivate&&!access) || busy || operation.busy} onClick={() => check('check')}>Check for updates</Button>
        {!isPrivate&&<Button onClick={() => window.location.assign('/desktop-command/public-releases')}>Official releases</Button>}
      </div>}
      {updates?.notes && <p className="quiet-text">{updates.notes}</p>}
      {updates?.state === 'manual' && <p role="status" className="quiet-text">{updates.message}</p>}
      {updates?.state === 'available' && <div className="sp-action-row">
        <Button kind="filled" disabled={(isPrivate&&!access) || operation.busy} onClick={() => check('download')}>Download update</Button>
      </div>}
      {updates?.state === 'downloading' && <progress aria-label="Downloading update" value={updates.progress ?? 0} max={updates.bytes || 1} />}
      {updates?.state === 'ready' && <div className="sp-action-row">
        {!updates.signedPublisher && <p className="quiet-text">The installer has verified release information. Windows may ask you to review its publisher.</p>}
        <Button kind="filled" onClick={() => { window.location.href = '/desktop-command/update'; }}>Install update</Button>
      </div>}
      {updates?.message && <p role="status" className="sp-notice">{updates.message}</p>}
    </div>

    {mobileLink&&<><div className="sp-card">
      <h3>Recovery</h3>
      <p className="quiet-text">Create a verified recovery snapshot before replacing a paired phone. A backup alone cannot activate a replacement phone without reconciliation.</p>
      <div className="sp-action-row">
        <Button kind="outlined" disabled={operation.busy} onClick={() => void operation.run(async () => {
          const result = await api<{ message: string }>('private-recovery-review'); setMessage(result.message);
        })}>Prepare device replacement</Button>
      </div>
      {message && <p role="status" className="sp-notice">{message}</p>}
    </div>

    <div className="sp-card">
      <h3>Diagnostics</h3>
      <p className="quiet-text">Generate a privacy-safe report with versions, connection state, and sync counts. Customer data and keys are excluded.</p>
      <div className="sp-action-row">
        <Button kind="outlined" disabled={operation.busy} onClick={() => void operation.run(async () =>
          setReport(await api<object>('private-diagnostics')))}>Review diagnostic report</Button>
        {report && <Button kind="outlined" onClick={saveReport}>Save JSON report</Button>}
      </div>
      {report && <pre className="sp-pre">{JSON.stringify(report, null, 2)}</pre>}
    </div></>}

    {operation.error && <p role="alert" className="field-error">{operation.error}</p>}
  </section>;
}

function DocumentsStorage() {
  const [folder, setFolder] = useState<{folder: string; valid: boolean}>();
  const command = (action: string) => window.location.assign('/desktop-command/export-' + action);
  useEffect(() => {
    if (!isDesktop()) return;
    const listener = (event: Event) => setFolder((event as CustomEvent).detail);
    window.addEventListener('counter:export-folder', listener);
    command('folder');
    return () => window.removeEventListener('counter:export-folder', listener);
  }, []);
  return <section className="sp-page">
    <header className="sp-page-header"><h2>Documents and Storage</h2></header>
    <div className="sp-card">
      <h3>Export destination</h3>
      <p className="quiet-text">Original invoices remain in the verified archive. Downloads are separate copies.</p>
      {isDesktop() ? <>
        <p aria-live="polite" style={{overflowWrap:'anywhere'}}>{folder?.folder ?? 'Loading folder…'}</p>
        {folder?.valid === false && <p role="alert" className="field-error">This folder is unavailable. Choose another folder or restore Downloads.</p>}
        <div className="sp-action-row">
          <Button kind="filled" onClick={() => command('pick')}>Choose folder</Button>
          <Button disabled={!folder?.valid} onClick={() => command('open')}>Open folder</Button>
          <Button onClick={() => command('reset')}>Restore default</Button>
        </div>
        <p className="quiet-text">Each export opens a Save As dialog with the preferred destination.</p>
      </> : <p className="quiet-text">Use your browser's download location settings.</p>}
    </div>
  </section>;
}

export function SettingsPage({ section, restore, profile, editProfile, activateProduction, productionStatus, preferences, changePreferences, states, theme, changeTheme, appearance, changeAppearance, navigate, mobileLink, edition }: {
  section?: string; mobileLink?: boolean; edition?: import('./billing').EditionInfo; restore: (name: string) => Promise<void>;
  profile: Profile; editProfile: () => void; activateProduction: () => void; productionStatus?: import('./billing').ProductionStatus; preferences: Preferences; changePreferences: (values: Preferences) => void;
  states: SelectOption[]; theme: Theme; changeTheme: (theme: Theme) => void; navigate: (path: string) => void;
  appearance: Appearance; changeAppearance: (value: Appearance) => void;
}) {
  const [values, setValues] = useState(preferences);
  const previousPreferences=useRef(preferences);
  useEffect(()=>{
    const prior=previousPreferences.current;
    setValues(current=>JSON.stringify(current)===JSON.stringify(prior)?preferences:current);
    previousPreferences.current=preferences;
  },[preferences]);
  const [feedback, setFeedback] = useState('');
  const operation = useAction();
  const groups = mobileLink ? [
    ['Business', [['profile', 'Business Profile', 'building'], ['link', 'Desktop Link', 'link'],
      ['invoice', 'Invoice Settings', 'hash'], ['documents', 'Documents and Storage', 'save'], ['vault', 'Data Vault', 'save']]],
    settingsGroups[1],
    ['Support', [['updates', 'Software Updates', 'download'], ['about', 'About', 'info']]],
  ] as const : isDesktop()&&!edition?.isPrivate ? [
    settingsGroups[0], settingsGroups[1], ['Support', [['updates', 'Software Updates', 'download'], ['about', 'About', 'info']]] as const,
  ] : settingsGroups;
  const normalized = section === 'numbering' || section === 'printing' ? 'invoice' : section;
  const selected = groups.some(([, items]) => items.some(([id]) => id === normalized)) ? normalized : 'profile';
  const filenames = useResource<VaultData>('vault', '{}', selected === 'invoice');
  const invoicePrefsBlock = <div className="sp-card">
    <h3>Invoice &amp; printing preferences</h3>
    <div className="preference-row printing-row"><span>Default place of supply</span>
      <Select label="Default place of supply" value={values.supply} options={[['', 'Use supplier state'], ...states]}
        onValue={supply => setValues({ ...values, supply })} />
    </div>
    {!isDesktop() && <div className="preference-row printing-row"><span>PDF after finalization</span>
      <Select label="PDF after finalization" value={values.auto_pdf ? 'auto' : 'manual'}
        options={[['auto', 'Download printable PDF'], ['manual', 'Archive and download on demand']]}
        onValue={value => setValues({ ...values, auto_pdf: value === 'auto' })} />
    </div>}
    {filenames.data && <div className="preference-row">
      <span>Include customer name in PDF filenames</span>
      <md-switch aria-label="Include customer name in PDF filenames" disabled={operation.busy || undefined}
        selected={filenames.data.customer_names || undefined} onClick={() => void operation.run(async()=>{
          await api('vault-customer-names', {include:!filenames.data?.customer_names}); filenames.refresh();
        })} />
    </div>}
    <div className="preference-row"><span>Invoice template</span><span className="quiet-text">GST Invoice v1.2 · A4</span></div>
    <div className="preference-row"><span>Copy designation</span><span className="quiet-text">Original for recipient</span></div>
    <div className="sp-action-row">
      <Button kind="filled" disabled={operation.busy} onClick={() => void operation.run(async () => {
        setFeedback(''); changePreferences(await api('preferences-save', values));
        setFeedback('Invoice preferences saved.');
      })}>Save invoice preferences</Button>
    </div>
    {feedback && <p role="status" className="sp-notice">{feedback}</p>}
    {operation.error && <p role="alert" className="field-error">{operation.error}</p>}
  </div>;

  return <main className="utility-page settings-workspace" id="page-content"><h1>Settings</h1>
    <div className="settings-layout">
      <nav className="settings-sections" aria-label="Settings sections">{groups.map(([group, items]) =>
        <div key={group || 'about'} className="settings-group">
        {group && <p>{group}</p>}{items.map(([id, label, icon]) =>
        <a key={id} href={'/settings#' + id} aria-current={id === selected ? 'location' : undefined}
          onClick={event => { if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
            event.preventDefault(); navigate('/settings#' + id); } }}>
          <Icon name={icon} />{label}</a>)}</div>)}</nav>
      <div className="settings-panel" key={selected}>
    {selected === 'profile' && <section className="sp-page">
      <header className="sp-page-header"><h2>Business Profile</h2>
        <Button kind="outlined" onClick={editProfile}>Edit business</Button></header>
      <div className="sp-card">
        <h3>{profile.name || 'Business profile required'}</h3>
        {!isProduction() && <p className="quiet-text">To issue tax invoices, complete business verification and approval.</p>}
        <dl className="profile-summary">
          {([['GSTIN', profile.gstin], ['Address', profile.address], ['Phone', profile.phone], ['Bank details', profile.bank], ['Terms', profile.terms]] as const)
            .filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
        </dl>
        {productionStatus === 'setup' && <p className="quiet-text">Complete Business Setup before applying for billing approval.</p>}
        {productionStatus === 'approval-required' && <p className="quiet-text">Issuance is locked pending owner and accountant approval. You can save drafts and export draft PDFs.</p>}
        {productionStatus === 'approved' && <Button kind="outlined" onClick={activateProduction}>Activate approved billing</Button>}
        {productionStatus === 'active' && <p className="quiet-text">Billing is active for the approved scope.</p>}
      </div>
    </section>}
    {selected === 'link' && mobileLink && <DesktopLinkSettings edition={edition} />}
    {selected === 'documents' && <DocumentsStorage />}
    {selected === 'invoice' && <section className="sp-page">
      <header className="sp-page-header"><h2>Invoice Settings</h2></header>
      {mobileLink ? <LinkedInvoiceNumbering /> : <div className="sp-card"><InvoiceNumbering /></div>}
      {invoicePrefsBlock}
    </section>}
    {selected === 'updates' && <SoftwareUpdatesPanel edition={edition} mobileLink={mobileLink} />}
    {selected === 'vault' && <VaultPage restore={restore} navigate={navigate} />}
    {selected === 'appearance' && <section className="sp-page">
      <header className="sp-page-header"><h2>Appearance</h2></header>
      <div className="sp-card">
        <h3>Color theme</h3>
        <div className="theme-choices" role="group" aria-label="Color theme">
          {(['light', 'dark', 'system'] as const).map(choice => <button type="button" key={choice} aria-pressed={choice === theme}
            onClick={() => changeTheme(choice)}><span className={`theme-mini ${choice}`} aria-hidden="true"><i /><i /><i /></span>
            {choice[0].toUpperCase() + choice.slice(1)}</button>)}
        </div>
        <div className="preference-row"><span>Interface text size</span><Select label="Text size" value={appearance.text}
          onValue={value => changeAppearance({ ...appearance, text: value as Appearance['text'] })}
          options={[['small', 'Small'], ['default', 'Default'], ['large', 'Large']]} /></div>
        <div className="preference-row"><span>Workspace density</span><Select label="Density" value={appearance.density}
          onValue={value => changeAppearance({ ...appearance, density: value as Appearance['density'] })}
          options={[['compact', 'Compact'], ['comfortable', 'Comfortable']]} /></div>
        <div className="preference-row"><span>Reduce animations</span><md-switch aria-label="Reduce animations"
          selected={appearance.reduce || undefined} onClick={() => changeAppearance({ ...appearance, reduce: !appearance.reduce })} /></div>
      </div>
    </section>}
    {selected === 'shortcuts' && <section className="sp-page">
      <header className="sp-page-header"><h2>Keyboard Shortcuts</h2></header>
      <div className="sp-card">
        <h3>Product entry</h3><dl className="shortcuts"><dt>Add or update product</dt><dd><kbd>Ctrl</kbd> + <kbd>Enter</kbd></dd></dl>
        <h3>Saving and finalization</h3><dl className="shortcuts"><dt>Save draft</dt><dd><kbd>Ctrl</kbd> + <kbd>S</kbd></dd>
          <dt>Finalize and print</dt><dd><kbd>Ctrl</kbd> + <kbd>P</kbd></dd></dl>
        <h3>Document actions</h3><dl className="shortcuts"><dt>Exit full-screen preview</dt><dd><kbd>Esc</kbd></dd>
          {isDesktop() && <><dt>Toggle application fullscreen</dt><dd><kbd>F11</kbd></dd></>}</dl>
      </div>
    </section>}
    {selected === 'about' && <section className="sp-page">
      <header className="sp-page-header"><h2>About {edition?.name ?? 'COUNTER-037'}</h2></header>
      <div className="sp-card sp-about-card">
        <div className="sp-about-head">
          <span className="product-mark sp-about-mark" aria-hidden="true" />
          <div>
            <h3>{edition?.name ?? (mobileLink ? 'Billing Studio' : 'COUNTER-037')}</h3>
            <p className="quiet-text">{edition?.subtitle ?? 'GST Billing Studio'} · {edition?.label ?? (mobileLink ? 'Private edition' : 'Public edition')}</p>
          </div>
        </div>
        <p className="sp-about-tagline">Every bill. Every detail.</p>
        <p className="quiet-text">Complex engineering. Simple billing.</p>
        <dl className="sp-kv-grid">
          <div><dt>Version</dt><dd className="sp-mono">{edition?.version ?? '1.0.0-rc9'}</dd></div>
          <div><dt>Design system</dt><dd>Soft Precision</dd></div>
          <div><dt>Invoice template</dt><dd>GST Invoice v1.2 (A4)</dd></div>
          <div><dt>Architecture</dt><dd>Local-first</dd></div>
          <div><dt>Tax invoicing</dt><dd>{isProduction() && productionStatus==='active' ? 'Active' : 'Approval pending'}</dd></div>
        </dl>
        <div className="sp-action-row">
          <Button kind="outlined" onClick={() => navigate('/settings#vault')}>View storage and backups</Button>
        </div>
      </div>
    </section>}
      </div></div>
  </main>;
}

function LinkedInvoiceNumbering() {
  const [link, setLink] = useState<import('./billing').LinkedNumbering>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [initial, setInitial] = useState('');
  const [padding, setPadding] = useState('3');
  const [pad, setPad] = useState(true);
  const [usePrefix, setUsePrefix] = useState(false);
  const [prefix, setPrefix] = useState('');
  const [useYear, setUseYear] = useState(false);
  const [separator, setSeparator] = useState('-');
  const [reason, setReason] = useState('');
  const [initialized, setInitialized] = useState(false);
  const [baseNumbering, setBaseNumbering] = useState<{year:number;revision:number}>();
  const [confirmation, setConfirmation] = useState<{ next: string[]; year: string; revision: number; locked: boolean; values: object }>();
  const action = useAction();

  useEffect(() => {
    let active = true;
    const refresh = () => void api<{ numbering: import('./billing').LinkedNumbering }>('link-status')
      .then(value => {
        if (!active) return;
        const n = value.numbering;
        setLink(n);
        setError('');
        if (!initialized && n.config) {
          setInitial(String(Math.max(n.config.initial, (n.lastIssuedOrdinal ?? 0) + 1)));
          setPadding(String(n.config.padding));
          setPad(n.config.pad);
          setUsePrefix(n.config.use_prefix);
          setPrefix(n.config.prefix);
          setUseYear(n.config.use_year);
          setSeparator(n.config.separator);
          setBaseNumbering({year:n.year, revision:n.revision??1});
          setInitialized(true);
        }
      })
      .catch(failure => { if (active) setError(errorMessage(failure)); });
    refresh();
    const timer = window.setInterval(refresh, 1500);
    return () => { active = false; window.clearInterval(timer); };
  }, [initialized]);

  const fy = link ? `${link.year}–${String(link.year + 1).slice(-2)}` : '—';
  const fyShort = link ? `${String(link.year).slice(-2)}-${String(link.year + 1).slice(-2)}` : '';
  const locked = !!link?.locked;
  const parts = [usePrefix ? prefix.toUpperCase() : '', useYear ? fyShort : ''].filter(Boolean);
  const head = parts.length ? parts.join(separator) + separator : '';
  const validInitial = /^[0-9]{1,16}$/.test(initial) && BigInt(initial) > 0n;
  const floor = Math.max(1, (link?.lastIssuedOrdinal ?? 0) + 1);
  const previewStart = validInitial ? (BigInt(initial) > BigInt(floor) ? BigInt(initial) : BigInt(floor)) : BigInt(floor);
  const example = Array.from({ length: 5 }, (_, idx) =>
    head + (previewStart + BigInt(idx)).toString().padStart(pad ? Number(padding) : 1, '0')
  ).filter(val => /^[A-Z0-9/-]{1,16}$/.test(val));
  const payload = {
    year: baseNumbering?.year,
    revision: baseNumbering?.revision ?? 1,
    initial: validInitial ? initial : String(floor),
    padding: Number(padding),
    pad,
    use_prefix: usePrefix,
    prefix,
    use_year: useYear,
    separator,
    reason,
  };

  return <>
    <div className="sp-card">
      <div className="sp-next-banner">
        <div>
          <span className="quiet-text">
            {link?.currentNext ? 'Verified next invoice' : link?.lastKnown ? 'Last known next invoice (unverified)' : 'Next invoice number'}
          </span>
          <strong className="sp-next-value">
            {link?.currentNext ?? (link?.lastKnown ? link.lastKnown : 'Awaiting verification')}
          </strong>
        </div>
        <span className={'sp-badge ' + (link?.currentNext ? 'sp-badge-connected' : 'sp-badge-waiting')}>
          {link?.authority === 'Windows' && link?.currentNext ? 'Windows active' : link?.currentNext ? 'Verified by phone' : link?.lastKnown ? 'Unverified' : 'Offline'}
        </span>
      </div>
      <dl className="sp-kv-grid">
        <div><dt>Financial year</dt><dd>{fy}</dd></div>
        <div><dt>Last issued this year</dt><dd className="sp-mono">{link?.lastIssued ?? 'None'}</dd></div>
        <div><dt>Current format</dt><dd className="sp-mono">{link?.preview?.slice(0, 3).join(', ') ?? '001, 002, 003'}</dd></div>
        <div><dt>Authorized issuer</dt><dd>{link?.authority ?? 'Windows'}</dd></div>
      </dl>
      {link?.pendingChange && <p role="status" className="sp-notice">
        A numbering change is queued and will activate after the paired Android phone validates and commits it.
      </p>}
      {!link?.currentNext && link?.reason && <p className="quiet-text">{link.reason}</p>}
    </div>

    <div className="sp-card">
      <h3>Numbering preferences</h3>
      <div className="sp-form-grid">
        <Field label={locked ? 'Next eligible number' : 'Starting number'} value={initial} onValue={setInitial} mode="numeric" max={16} />
        <Select label="Number format" value={pad ? padding : 'none'} disabled={locked} onValue={value => {
          setPad(value !== 'none'); if (value !== 'none') setPadding(value);
        }} options={[[pad && padding === '1' ? '1' : 'none', '1, 2, 3'], ...[2, 3, 4, 5, 6].map(n =>
          [String(n), [1, 2, 3].map(i => String(i).padStart(n, '0')).join(', ')] as SelectOption)]} />
      </div>
      <p className="sp-preview-line" aria-live="polite">
        <span className="quiet-text">Upcoming sequence · </span>
        <strong className="sp-mono">{example.join(' · ') || 'Check number and format'}</strong>
      </p>
      {locked && <Field label="Reconciliation reason (required only when skipping forward)" type="textarea" value={reason} onValue={setReason} max={500} />}

      <details className="sp-details-inline">
        <summary>Advanced numbering settings</summary>
        {locked && <p className="quiet-text">Active financial year {fy} locks its prefix, year text, and digit width to protect continuity.</p>}
        <div className="sp-form-grid">
          <Select label="Business prefix" value={usePrefix ? 'yes' : 'no'} disabled={locked}
            onValue={value => setUsePrefix(value === 'yes')} options={[['no', 'Hide'], ['yes', 'Show']]} />
          {usePrefix && <Field label="Custom prefix" value={prefix} onValue={setPrefix} max={10} />}
          <Select label="Financial year text" value={useYear ? 'yes' : 'no'} disabled={locked}
            onValue={value => setUseYear(value === 'yes')} options={[['no', 'Hide'], ['yes', 'Show']]} />
          {(useYear || usePrefix) && <Select label="Separator" value={separator} disabled={locked}
            onValue={setSeparator} options={[['', 'None'], ['-', 'Hyphen'], ['/', 'Slash']]} />}
        </div>
      </details>

      <div className="sp-action-row">
        <Button kind="filled" disabled={action.busy || !link || !validInitial || !example.length} onClick={() => void action.run(async () => {
          setNotice('');
          const res = await api<{ next: string[]; year: string; revision: number; locked: boolean }>('numbering-preview', payload);
          setConfirmation({ ...res, values: payload });
        })}>Review and save</Button>
      </div>
      {notice && <p role="status" className="sp-notice">{notice}</p>}
      {(action.error || error) && <p role="alert" className="field-error">{action.error || error}</p>}
    </div>

    {confirmation && <Dialog title="Confirm invoice numbering" close={() => setConfirmation(undefined)} actions={<>
      <Button onClick={() => setConfirmation(undefined)} disabled={action.busy}>Cancel</Button>
      <Button kind="filled" disabled={action.busy} onClick={() => void action.run(async () => {
        const res = await api<{ queued?: boolean; saved?: boolean }>('numbering-save', { ...confirmation.values, confirmed: true });
        setConfirmation(undefined);
        setNotice(res.queued
          ? 'Numbering change queued. It becomes active once the paired phone verifies and commits it.'
          : 'Invoice numbering saved locally. Changes synchronize automatically with your companion.');
        setInitialized(false);
      })}>{link?.authorityHolder === 'phone' ? 'Confirm and queue sync' : 'Confirm and save'}</Button>
    </>}>
      <p>Financial year {confirmation.year}</p>
      <p>Next numbers · <strong className="sp-mono">{confirmation.next.join(' · ')}</strong></p>
      <p className="quiet-text">Existing issued invoices remain immutable. Numbers are assigned only when invoices are finalized.</p>
      {action.error && <p role="alert" className="field-error">{action.error}</p>}
    </Dialog>}
  </>;
}

function InvoiceNumbering() {
  const today = new Date();
  const [year, setYear] = useState(String(today.getFullYear() - (today.getMonth() < 3 ? 1 : 0)));
  const valid = /^\d{4}$/.test(year) && Number(year) >= 1999 && Number(year) <= 2099;
  const resource = useResource<Numbering>('numbering', JSON.stringify({ year: Number(year) }), valid);
  const data = resource.data;
  return <section><h2>Invoice Numbering</h2>
    <Field className="number-year" label="Financial year starts in April" value={year} mode="numeric" max={4} onValue={setYear} />
    {valid && (data ? <NumberingForm key={year + ':' + data.style_revision + ':' + data.locked} year={Number(year)} data={data} refresh={resource.refresh} />
      : <ResourceStatus error={resource.error} />)}
  </section>;
}

function NumberingForm({ year, data, refresh }: { year: number; data: Numbering; refresh: () => void }) {
  const existing = data.mode === 'custom';
  const [initial, setInitial] = useState(existing ? String(data.initial) : '1');
  const [prefix, setPrefix] = useState(existing ? data.prefix : '');
  const [padding, setPadding] = useState(existing ? String(data.padding) : '3');
  const [usePrefix, setUsePrefix] = useState(existing && data.use_prefix === true);
  const [useYear, setUseYear] = useState(existing && data.use_year === true);
  const [pad, setPad] = useState(!existing || data.pad === true);
  const [separator, setSeparator] = useState(data.separator ?? '-');
  const [legacyForward, setLegacyForward] = useState(false);
  const [reason, setReason] = useState('');
  const [confirmation, setConfirmation] = useState<{ proposed: Numbering; values: object }>();
  const action = useAction();
  const values = { year, initial, prefix, padding: Number(padding), use_prefix: usePrefix, use_year: useYear,
    pad, separator, reason, style: true, style_revision: data.style_revision, legacy_forward: legacyForward };
  const valid = /^[0-9]{1,16}$/.test(initial) && BigInt(initial) > 0n;
  const parts = [usePrefix ? prefix.toUpperCase() : '', useYear ? data.year : ''].filter(Boolean);
  const head = parts.length ? parts.join(separator) + separator : '';
  const example = valid && !legacyForward
    ? Array.from({ length: 5 }, (_, index) => head + (BigInt(initial) + BigInt(index)).toString().padStart(pad ? Number(padding) : 1, '0'))
      .filter(value => /^[A-Z0-9/-]{1,16}$/.test(value)) : [];
  return <>
    <dl className="next-number"><dt>Next invoice number</dt><dd>{data.next[0] ?? 'Series is full'}</dd></dl>
    {data.mode === 'legacy' && data.locked && <Select label="Change to make" value={legacyForward ? 'forward' : 'format'}
      onValue={value => { setLegacyForward(value === 'forward'); setInitial(value === 'forward' ? '' : '1'); }}
      options={[[ 'format', 'Set up an unused series' ], [ 'forward', 'Reconcile the active series' ]]} />}
    <div className="number-fields">
      <Field label={data.locked ? 'Next eligible number' : 'Starting number'} value={initial} onValue={setInitial} mode="numeric" max={16} />
      {!legacyForward && <Select label="Number format" value={pad ? padding : 'none'} onValue={value => {
        setPad(value !== 'none'); if (value !== 'none') setPadding(value);
      }} options={[[pad && padding === '1' ? '1' : 'none', '1, 2, 3'], ...[2, 3, 4, 5, 6].map(n =>
        [String(n), [1, 2, 3].map(i => String(i).padStart(n, '0')).join(', ')] as SelectOption)]} />}
    </div>
    <details className="number-advanced"><summary>Advanced Numbering Options</summary>
      <p className="quiet-text">Test series {data.series} · Last issued {data.last ?? 'None'}</p>
      {data.locked && <p className="quiet-text">An issued series keeps its format. A forward adjustment requires a reconciliation reason.</p>}
      {!legacyForward && <div className="number-fields">
        <Select label="Business prefix" value={usePrefix ? 'yes' : 'no'} onValue={value => setUsePrefix(value === 'yes')}
          options={[[ 'no', 'Hide' ], [ 'yes', 'Show' ]]} />
        {usePrefix && <Field label="Custom prefix" value={prefix} onValue={setPrefix} max={10} />}
        <Select label="Financial year text" value={useYear ? 'yes' : 'no'} onValue={value => setUseYear(value === 'yes')}
          options={[[ 'no', 'Hide' ], [ 'yes', 'Show' ]]} />
        {(useYear || usePrefix) && <Select label="Separator" value={separator} onValue={setSeparator}
          options={[[ '', 'None' ], [ '-', 'Hyphen' ], [ '/', 'Slash' ]]} />}
      </div>}
    </details>
    {data.locked && <Field label="Paper bill reconciliation reason" type="textarea" value={reason} onValue={setReason} max={500} />}
    {!legacyForward && <p className="number-options" aria-live="polite">Upcoming sequence · {example.join(' · ') || 'Enter a valid number and format'}</p>}
    <Button kind="filled" disabled={action.busy || !valid || !legacyForward && !example.length} onClick={() => void action.run(async () => {
      setConfirmation({ proposed: await api<Numbering>('numbering-preview', values), values });
    })}>Review and save</Button>
    {action.error && <p role="alert" className="field-error">{action.error}</p>}
    {confirmation && <Dialog title="Confirm invoice numbering" close={() => setConfirmation(undefined)} actions={<>
      <Button onClick={() => setConfirmation(undefined)} disabled={action.busy}>Cancel</Button>
      <Button kind="filled" disabled={action.busy} onClick={() => void action.run(async () => {
        await api('numbering-save', { ...confirmation.values, confirmed: true }); setConfirmation(undefined); refresh();
      })}>Confirm numbering</Button>
    </>}><p>Financial year {year}–{year + 1}{!isProduction() && ` · ${confirmation.proposed.series} test mode`}</p>
      <p>Next {confirmation.proposed.next.length} · {confirmation.proposed.next.join(' · ')}</p>
      <p>Numbers are assigned only when invoices are finalized.</p>
      {action.error && <p role="alert" className="field-error">{action.error}</p>}</Dialog>}
  </>;
}

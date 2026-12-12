import { useEffect, useState } from 'react';
import { api, downloadFile, errorMessage, isDesktop, isProduction, money, openPrintable } from './billing';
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
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ parameters: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    void api<T>(action, JSON.parse(parameters), { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ parameters, data }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ parameters, error: errorMessage(error) }); });
    return () => controller.abort();
  }, [action, parameters, revision, enabled]);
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
  const timestamp = (iso: string) => iso ? new Date(iso).toLocaleString() : 'No verified copy recorded';
  useEffect(() => {
    if (!data?.archive_pending) return;
    const timer = window.setTimeout(resource.refresh, 1200);
    return () => window.clearTimeout(timer);
  }, [data]);
  return <div className="vault-content"><div className="utility-heading">
    <h2>Data Vault</h2><div className="utility-actions">
      <Button kind="filled" disabled={operation.busy} onClick={() => execute(async () => {
        const result = await api<{name:string}>('vault-backup'); setStatus('Verified backup saved · ' + result.name);
      })}>Create backup</Button>
    </div></div>
    {status && <p role="status">{status}</p>}
    {!confirm && operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    {!data ? <ResourceStatus error={resource.error} /> : <>
      {data.error && <p role="alert" className="field-error">{data.error}</p>}
      <div className="vault-panels">
        <section><h2>Document Archive</h2><p>{data.pdf_path}</p>
          <p>{data.pdf_count} readable PDFs · Latest copy {timestamp(data.last_pdf)}</p>
          {data.archive_pending > 0 && <p role="status">Checking {data.archive_pending} invoice archives</p>}
          {data.archive_error && <p role="alert" className="field-error">{data.archive_error}</p>}
          <div className="utility-actions"><Button kind="outlined" onClick={() => open('pdf')}>Open document archive</Button>
            <Button disabled={operation.busy} onClick={() => execute(async () => { await api('vault-archive-retry'); })}>
              Retry invoice archives</Button></div>
          {data.periods.length > 0 && <div className="utility-actions">
            <Select label="Archive year or month" value={period} onValue={setPeriod} options={[
              ['', 'Choose a period'], ...[...new Set(data.periods.map(value => value.slice(0, 4)))].map(value => [value, value] as SelectOption),
              ...data.periods.map(value => [value, value] as SelectOption)]} />
            <Button disabled={!period} onClick={() => open('period')}>Open selected folder</Button></div>}
        </section>
        <section><h2>Excel Reports</h2><p>{data.excel_path}</p>
          <p>{data.excel_count} saved reports · Latest copy {timestamp(data.last_excel)}</p>
          <Button kind="outlined" onClick={() => open('excel')}>Open Excel Reports</Button></section>
        <section><h2>Database Backups</h2><p>{data.primary}</p>
          <p className="quiet-text">Live database · {data.database}</p>
          <p>Database integrity {data.healthy ? 'verified' : 'check failed'} · Last backup {backupTime(data.last_primary || data.last.name)}</p>
          <Button kind="outlined" onClick={() => open('primary')}>Open backup folder</Button></section>
        <section><h2>Secondary Backup</h2><p>{data.secondary_path || 'Choose a separate folder or removable device.'}</p>
          <p>Last verified copy {backupTime(data.last_secondary)}</p>
          <Button kind="outlined" disabled={!data.secondary_path} onClick={() => open('secondary')}>Open secondary folder</Button></section>
      </div>
      <section><h2>Find archived invoices</h2>
        <Field label="Invoice number, customer or date" type="search" value={query} max={120} onValue={setQuery} />
        <div className="utility-actions"><span>Include customer names in readable PDF filenames</span>
          <md-switch aria-label="Include customer names in filenames" selected={data.customer_names || undefined} onClick={() => execute(async () => {
            await api('vault-customer-names', { include: !data.customer_names });
          })} /></div>
        {query.trim() && (search.error ? <p role="alert">{search.error}</p> : search.data ? <>
          {search.data.length === 0 && <p>No matching invoices.</p>}
          {search.data.map(row => <div className="preference-row" key={row.id}>
            <span><strong>{row.number}</strong> · {row.date}{row.customer && ` · ${row.customer}`}</span>
            <div className="utility-actions"><Button onClick={() => execute(() => openPrintable(api<Invoice>('record', { id: row.id, issued: true, activate: false })))}>Open PDF</Button>
              <Button onClick={() => execute(async () => { await api('vault-open', { kind: 'document', id: row.id }); })}>Open containing folder</Button>
              <Button onClick={() => navigate(`/invoice-book/${row.date.slice(0, 7).replace('-', '/')}#invoice=${encodeURIComponent(row.number)}`)}>View in Invoice Book</Button></div>
          </div>)}
        </> : <ResourceStatus />)}
      </section>
      <section><h2>Secondary backup destination</h2><div className="utility-fields">
        <Field label="Existing local folder" value={destination ?? data.secondary} onValue={setDestination} />
        <Button kind="outlined" disabled={operation.busy || destination === undefined} onClick={() => execute(async () => {
          await api('vault-secondary', { folder: destination }); setDestination(undefined); setStatus('Secondary destination updated.');
        })}>Save destination</Button>
      </div></section>
      <section><h2>Backup history</h2>{data.history.length ? <div className="table-scroll"><table>
        <thead><tr><th scope="col">Snapshot</th><th scope="col">Type</th><th scope="col">Actions</th></tr></thead>
        <tbody>{data.history.map(row => <tr key={row.name}><td title={row.name}>{backupTime(row.name)}</td><td>{row.type}</td><td><div className="utility-actions">
          <Button disabled={operation.busy} onClick={() => execute(async () => {
            await api('verify-backup', {name:row.name}); setStatus('Checksum and database verified · ' + row.name);
          })}>Verify</Button>
          <Button disabled={operation.busy} onClick={() => { operation.clear(); setConfirm(row.name); }}>Restore</Button>
        </div></td></tr>)}</tbody></table></div> : <p>No backups yet.</p>}</section>
    </>}
    {confirm && <Dialog title={isProduction() ? 'Restore this backup?' : 'Restore this test backup?'} close={() => setConfirm(undefined)} actions={<>
      <Button disabled={operation.busy} onClick={() => setConfirm(undefined)}>Cancel</Button>
      <Button kind="filled" disabled={operation.busy} onClick={() => execute(async () => {
        await restore(confirm); setConfirm(undefined); setStatus('Test backup restored. Recovery copy saved.');
      })}>Confirm and restore backup</Button>
    </>}><p>Compare this snapshot with the latest invoices and numbering history, including other backups. Confirm only after checking for later invoices.</p>
      <p>The application verifies the backup and saves a recovery copy before restoring.</p><p>{backupTime(confirm)}</p>
      {operation.error && <p role="alert" className="field-error">{operation.error}</p>}</Dialog>}
  </div>;
}

const settingsGroups = [
  ['Business', [['profile', 'Business Profile', 'edit'], ['numbering', 'Invoice Numbering', 'edit'], ['printing', 'Invoice and Printing', 'print'], ['vault', 'Data Vault', 'save']]],
  ['Preferences', [['appearance', 'Appearance', 'sun'], ['shortcuts', 'Keyboard Shortcuts', 'plus']]],
  ['', [['about', 'About COUNTER-037', 'right']]],
] as const;

export function SettingsPage({ section, restore, profile, editProfile, activateProduction, productionStatus, preferences, changePreferences, states, theme, changeTheme, appearance, changeAppearance, navigate }: {
  section?: string; restore: (name: string) => Promise<void>;
  profile: Profile; editProfile: () => void; activateProduction: () => void; productionStatus?: import('./billing').ProductionStatus; preferences: Preferences; changePreferences: (values: Preferences) => void;
  states: SelectOption[]; theme: Theme; changeTheme: (theme: Theme) => void; navigate: (path: string) => void;
  appearance: Appearance; changeAppearance: (value: Appearance) => void;
}) {
  const [values, setValues] = useState(preferences);
  const [feedback, setFeedback] = useState('');
  const operation = useAction();
  const selected = settingsGroups.some(([, items]) => items.some(([id]) => id === section)) ? section : 'profile';
  return <main className="utility-page settings-workspace" id="page-content"><h1>Settings</h1>
    <div className="settings-layout">
      <nav className="settings-sections" aria-label="Settings sections">{settingsGroups.map(([group, items]) =>
        <div key={group || 'about'} className={group ? 'settings-group' : 'settings-group settings-about'}>
        {group && <p>{group}</p>}{items.map(([id, label, icon]) =>
        <a key={id} href={'/settings#' + id} aria-current={id === selected ? 'location' : undefined}
          onClick={event => { if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
            event.preventDefault(); navigate('/settings#' + id); } }}>
          <Icon name={icon} />{label}</a>)}{!group && <small>V1.0 RC4</small>}</div>)}</nav>
      <div className="settings-panel" key={selected}>
    {selected === 'profile' && <section><div className="utility-heading"><h2>Business Profile</h2>
      <Button kind="outlined" onClick={editProfile}>Edit business</Button></div>
      <h3>{profile.name || 'Business profile required'}</h3><dl className="profile-summary">
      {([['GSTIN', profile.gstin], ['Address', profile.address], ['Phone', profile.phone], ['Bank details', profile.bank], ['Terms', profile.terms]] as const)
        .filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>{productionStatus === 'setup' && <p>Complete Business Setup before applying for billing approval.</p>}
      {productionStatus === 'approval-required' && <p>Issuance is locked pending owner and accountant approval. You can save drafts and export draft PDFs.</p>}
      {productionStatus === 'approved' && <Button kind="outlined" onClick={activateProduction}>Activate approved billing</Button>}
      {productionStatus === 'active' && <p>Billing is active for the approved scope.</p>}</section>}
    {selected === 'printing' && <section><h2>Invoice and Printing</h2>
      <div className="preference-row printing-row"><span>Default place of supply</span>
        <Select label="Default place of supply" value={values.supply} options={[[ '', 'Use supplier state' ], ...states]}
          onValue={supply => setValues({ ...values, supply })} />
      </div>{!isDesktop() && <div className="preference-row printing-row"><span>PDF after finalization</span>
        <Select label="PDF after finalization" value={values.auto_pdf ? 'auto' : 'manual'}
          options={[[ 'auto', 'Download printable PDF' ], [ 'manual', 'Archive and download on demand' ]]}
          onValue={value => setValues({ ...values, auto_pdf: value === 'auto' })} />
      </div>}
        <Button kind="filled" disabled={operation.busy} onClick={() => void operation.run(async () => {
          setFeedback(''); changePreferences(await api('preferences-save', values));
          setFeedback('Invoice preferences saved.');
        })}>Save invoice preferences</Button>
      {feedback && <p role="status">{feedback}</p>}{operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    </section>}
    {selected === 'numbering' && <InvoiceNumbering />}
    {selected === 'vault' && <VaultPage restore={restore} navigate={navigate} />}
    {selected === 'appearance' && <section><h2>Appearance</h2><h3>Color theme</h3>
      <div className="theme-choices" role="group" aria-label="Color theme">
        {(['light', 'dark', 'system'] as const).map(choice => <button type="button" key={choice} aria-pressed={choice === theme}
          onClick={() => changeTheme(choice)}><span className={`theme-mini ${choice}`} aria-hidden="true"><i /><i /><i /></span>
          {choice[0].toUpperCase() + choice.slice(1)}</button>)}
      </div>
      <div className="preference-row"><span>Interface text size</span><Select label="Text size" value={appearance.text}
        onValue={value => changeAppearance({ ...appearance, text: value as Appearance['text'] })}
        options={[[ 'small', 'Small' ], [ 'default', 'Default' ], [ 'large', 'Large' ]]} /></div>
      <div className="preference-row"><span>Workspace density</span><Select label="Density" value={appearance.density}
        onValue={value => changeAppearance({ ...appearance, density: value as Appearance['density'] })}
        options={[[ 'compact', 'Compact' ], [ 'comfortable', 'Comfortable' ]]} /></div>
      <div className="preference-row"><span>Reduce animations</span><md-switch aria-label="Reduce animations"
        selected={appearance.reduce || undefined} onClick={() => changeAppearance({ ...appearance, reduce: !appearance.reduce })} /></div>
    </section>}
    {selected === 'shortcuts' && <section><h2>Keyboard Shortcuts</h2>
      <h3>Product entry</h3><dl className="shortcuts"><dt>Add or update product</dt><dd><kbd>Ctrl</kbd> + <kbd>Enter</kbd></dd></dl>
      <h3>Saving and finalization</h3><dl className="shortcuts"><dt>Save draft</dt><dd><kbd>Ctrl</kbd> + <kbd>S</kbd></dd>
        <dt>Finalize and print</dt><dd><kbd>Ctrl</kbd> + <kbd>P</kbd></dd></dl>
      <h3>Document actions</h3><dl className="shortcuts"><dt>Exit full-screen preview</dt><dd><kbd>Esc</kbd></dd>
        {isDesktop() && <><dt>Toggle application fullscreen</dt><dd><kbd>F11</kbd></dd></>}</dl></section>}
    {selected === 'about' && <section><h2>About COUNTER-037</h2><span className="product-mark" aria-hidden="true" />
      <p>GST Billing Studio</p><p>Every bill. Every detail.</p><p>Version 1.0 RC4 · Build 5 · Soft Precision · GST Invoice v1.2</p>
      <p>{isProduction() ? 'Production store.' : 'Local test environment.'} Records and documents are stored on this computer.</p>
      <Button kind="outlined" onClick={() => navigate('/settings#vault')}>View storage and backups</Button></section>}
      </div></div>
  </main>;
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

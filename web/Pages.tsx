import { useEffect, useState } from 'react';
import { api, errorMessage, money } from './billing';
import type { Theme } from './billing';
import { Button, Dialog, Field, Select } from './material';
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
  gst: Gst[]; daily: Trend[]; monthly: Trend[]; products: [string, number][] };
type VaultData = { database: string; healthy: boolean; primary: string; secondary: string;
  history: { name: string; type: string }[]; last: { name?: string; copies?: number }; error: string };
export type Preferences = { supply: string; auto_pdf: boolean; start_number: number };

export function useResource<T>(action: string, parameters = '{}') {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ parameters: string; data?: T; error?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    void api<T>(action, JSON.parse(parameters), { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setResult({ parameters, data }); })
      .catch(error => { if (!controller.signal.aborted) setResult({ parameters, error: errorMessage(error) }); });
    return () => controller.abort();
  }, [action, parameters, revision]);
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
  const { data, error } = useResource<Report>('reports', JSON.stringify({ date, period }));
  return <main className="utility-page" id="page-content">
    <h1>Business Reports</h1>
    <div className="utility-fields">
      <Select label="Period" value={period} onValue={setPeriod} options={[
        ['daily','Daily'],['monthly','Monthly'],['calendar','Calendar year'],['financial','Financial year']]} />
      <Field label="Date in period" type="date" value={date} onValue={value => { if (value) setDate(value); }} />
    </div>
    {!data ? <ResourceStatus error={error} /> : <>
      <p>{data.from} to {data.to}</p>
      <dl className="utility-totals">{([['Total sales', money(data.totals.gross)], ['Issued invoices', data.totals.count],
        ['Taxable value', money(data.totals.taxable)], ['Included GST', money(data.totals.tax)],
        ['Retail sales', money(data.retail.gross)], ['Business sales', money(data.business.gross)],
        ['UIN holder sales', money(data.uin.gross)]] as const).map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <section><h2>GST by rate</h2><div className="table-scroll"><table><thead><tr>
        {['Rate','Gross sales','Taxable value','CGST','SGST','IGST','Included GST'].map(label => <th key={label} scope="col">{label}</th>)}
      </tr></thead><tbody>{data.gst.map(row => <tr key={row.rate ?? 'total'}><th scope="row">{row.rate ? row.rate + '%' : 'Total'}</th>
        {[row.gross,row.taxable,row.cgst,row.sgst,row.igst,row.tax].map((value,index) => <td key={index}>{money(value)}</td>)}</tr>)}</tbody>
      </table></div></section>
      <div className="report-trends">{([['Daily sales', data.daily], ['Monthly sales', data.monthly]] as const).map(([label, rows]) =>
        <TrendSection key={label} label={label} rows={rows} />)}</div>
      <section><h2>Frequently sold products</h2>{data.products.length
        ? <table><thead><tr><th scope="col">Product</th><th scope="col">Invoice lines</th></tr></thead>
          <tbody>{data.products.map(([name,count]) => <tr key={name}><td>{name}</td><td>{count}</td></tr>)}</tbody></table>
        : <p>No products sold in this period.</p>}</section>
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

export function VaultPage({ restore }: { restore: (name: string) => Promise<void> }) {
  const resource = useResource<VaultData>('vault');
  const operation = useAction();
  const [destination, setDestination] = useState<string>();
  const [confirm, setConfirm] = useState<string>();
  const [status, setStatus] = useState('');
  const execute = (action: () => Promise<void>) => void operation.run(async () => { setStatus(''); await action(); resource.refresh(); });
  const data = resource.data;
  return <main className="utility-page" id="page-content"><div className="utility-heading">
    <h1>Data Vault</h1><div className="utility-actions">
      <Button kind="filled" disabled={operation.busy} onClick={() => execute(async () => {
        const result = await api<{name:string}>('vault-backup'); setStatus('Verified backup saved · ' + result.name);
      })}>Create backup</Button>
      <Button onClick={() => execute(async () => { await api('vault-open'); })}>Open backup folder</Button>
    </div></div>
    {status && <p role="status">{status}</p>}
    {!confirm && operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    {!data ? <ResourceStatus error={resource.error} /> : <>
      {data.error && <p role="alert" className="field-error">{data.error}</p>}
      <dl className="utility-details">
        <div><dt>Database integrity</dt><dd>{data.healthy ? 'Verified' : 'Check failed'}</dd></div>
        <div><dt>Database file</dt><dd>{data.database}</dd></div>
        <div><dt>Primary backup folder</dt><dd>{data.primary}</dd></div>
        <div><dt>Last successful backup</dt><dd>{backupTime(data.last.name)}
          {data.last.copies ? (data.last.copies === 2 ? ' · Primary and secondary verified' : ' · Primary verified') : ''}</dd></div>
        <div><dt>Secondary copy</dt><dd>{data.secondary || 'Secondary folder is not configured'}</dd></div>
      </dl>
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
    {confirm && <Dialog title="Restore this test backup?" close={() => setConfirm(undefined)} actions={<>
      <Button disabled={operation.busy} onClick={() => setConfirm(undefined)}>Cancel</Button>
      <Button kind="filled" disabled={operation.busy} onClick={() => execute(async () => {
        await restore(confirm); setConfirm(undefined); setStatus('Test backup restored. Recovery copy saved.');
      })}>Restore backup</Button>
    </>}><p>The application verifies the backup and saves a recovery copy before restoring.</p><p>{backupTime(confirm)}</p>
      {operation.error && <p role="alert" className="field-error">{operation.error}</p>}</Dialog>}
  </main>;
}

export function SettingsPage({ profileName, editProfile, preferences, changePreferences, states, theme, toggleTheme, navigate }: {
  profileName: string; editProfile: () => void; preferences: Preferences; changePreferences: (values: Preferences) => void;
  states: SelectOption[]; theme: Theme; toggleTheme: () => void; navigate: (path: string) => void;
}) {
  const [values, setValues] = useState(preferences);
  const [first, setFirst] = useState(String(preferences.start_number));
  const [feedback, setFeedback] = useState('');
  const operation = useAction();
  const { data } = useResource<VaultData>('vault');
  return <main className="utility-page" id="page-content"><h1>Settings</h1>
    <section><h2>Business profile</h2><p>{profileName || 'Business profile required'}</p>
      <Button kind="outlined" onClick={editProfile}>Edit business, GSTIN, contact, bank details and terms</Button></section>
    <section><h2>Invoice preferences</h2>
      <p>The TST starting number applies to financial years whose sequence has never been used.</p>
      <div className="utility-fields">
        <Select label="Default place of supply" value={values.supply} options={[[ '', 'Use supplier state' ], ...states]}
          onValue={supply => setValues({ ...values, supply })} />
        <Select label="PDF after finalization" value={values.auto_pdf ? 'auto' : 'manual'}
          options={[[ 'auto', 'Download printable PDF' ], [ 'manual', 'Archive and download on demand' ]]}
          onValue={value => setValues({ ...values, auto_pdf: value === 'auto' })} />
        <Field label="Starting test number" value={first} onValue={setFirst} mode="numeric" max={5} />
        <Button kind="filled" disabled={operation.busy} onClick={() => void operation.run(async () => {
          setFeedback(''); changePreferences(await api('preferences-save', { ...values, start_number: Number(first) }));
          setFeedback('Invoice preferences saved.');
        })}>Save invoice preferences</Button>
      </div>
      {feedback && <p role="status">{feedback}</p>}{operation.error && <p role="alert" className="field-error">{operation.error}</p>}
    </section>
    <section><h2>Appearance</h2><Button kind="outlined" onClick={toggleTheme}>Switch to {theme === 'light' ? 'dark' : 'light'} theme</Button></section>
    <section><h2>Database and backups</h2>{data && <p>{data.database}</p>}
      <Button kind="outlined" onClick={() => navigate('/data-vault')}>Manage paths and backups in Data Vault</Button></section>
    <section><h2>About COUNTER-037</h2><p>V0.6 · Local testing · GST Invoice v1.2</p></section>
  </main>;
}

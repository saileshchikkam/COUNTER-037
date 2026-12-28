import { useCallback, useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { createRoot } from 'react-dom/client';
import { api, FinancialRevision, download, emptyEntry, errorMessage, isDesktop, isIssued, isProduction, money, openPrintable, useDraft } from './billing';
import type { Notification, Draft, Initial, Invoice, Issued, Item, LinkedNumbering, Preview as Page, Profile, Result, Theme } from './billing';
import { Button, Dialog, Field, IconButton, Select } from './material';
import type { SelectOption } from './material';
import { Editor } from './Editor';
import { bookRoute, InvoiceBook } from './InvoiceBook';
import { Preview } from './Preview';
import { CatalogPage, ReportsPage, SettingsPage } from './Pages';
import { readAppearance, setResolvedTheme, useMedia } from './appearance';
import type { Appearance } from './appearance';
import type { Numbering } from './Pages';
import type { CatalogCustomer, CatalogProduct } from './Suggestion';
import './theme.css';
import './studio.css';
import './soft-precision.css';

type Choice = { id?: string | null; title: string; detail?: string; choose: () => void };
type Modal =
  | { type: 'choices'; title: string; choices: Choice[]; search: string; empty: string }
  | { type: 'profile' }
  | { type: 'activation' }
  | { type: 'new' }
  | { type: 'issue' };

const statusLabel = { new: 'New draft', unsaved: 'Unsaved changes', saving: 'Saving draft…', saved: 'Draft saved',
  failed: 'Draft save failed', issued: 'Invoice finalized' };

function Choices({ modal }: { modal: Extract<Modal, { type: 'choices' }> }) {
  const [query, setQuery] = useState('');
  const find = query.trim().toLocaleLowerCase();
  const matches = modal.choices.filter(choice => (choice.title + ' ' + (choice.detail ?? '')).toLocaleLowerCase().includes(find));
  return <>
    <Field label={modal.search} value={query} onValue={setQuery} type="search" />
    <div className="choice-list">
      {matches.map((item, index) => <Button className="choice" key={item.id ?? index} onClick={item.choose} kind="text">
        <span className="choice-text"><strong>{item.title}</strong>{item.detail && <small>{item.detail}</small>}</span>
      </Button>)}
      {!matches.length && <p>{find ? 'No matching records.' : modal.empty}</p>}
    </div>
  </>;
}

function ProfileDialog({ profile, states, busy, close, save, mobileLink, edition }: {
  profile: Profile; states: SelectOption[]; busy: boolean; mobileLink?: boolean; edition?: Initial['edition']; close: () => void; save: (profile: Profile) => Promise<boolean>;
}) {
  const brand = document.querySelector<HTMLMetaElement>('meta[name="counter-brand"]')?.content;
  const [draft, setDraft] = useState({ ...profile, name: profile.name ||
    (isProduction() && edition?.isPrivate && brand && brand !== 'COUNTER-037' ? brand : '') });
  const [error, setError] = useState('');
  const fields = [['name', 'Business name', 100], ['gstin', 'Supplier GSTIN', 15], ['phone', 'Cell number', 25],
    ['address', 'Complete address', 240], ['bank', 'Bank details', 200], ['terms', 'Terms & conditions', 440]] as const;
  return <Dialog title="Business setup" size="profile" close={close} actions={<>
    <Button onClick={close} disabled={busy}>Cancel</Button>
    <Button kind="filled" disabled={busy} onClick={() => { void save(draft).then(ok => {
      if (!ok) setError('Check the supplier name, GSTIN, address and state before saving.');
    }); }}>Save business</Button>
  </>}>
    <div className="profile-fields">
      {fields.map(([key, label, max]) => <Field key={key} label={label} max={max} value={draft[key]}
        type={['address', 'bank', 'terms'].includes(key) ? 'textarea' : 'text'}
        onValue={value => setDraft(previous => ({ ...previous, [key]: value }))} />)}
      <Select label="Supplier state" value={draft.state} options={states}
        onValue={state => setDraft(previous => ({ ...previous, state }))} />
      {!isProduction() && !mobileLink && <Field label="Test invoice series" value="TST" readOnly />}
    </div>
    {error && <p className="field-error" role="alert">{error}</p>}
  </Dialog>;
}

function BillingBar({ record, result, status, busy, save, exportPdf, issue, mobileLink }: {
  record: Invoice; result?: Result; status: string; busy: boolean; mobileLink?: boolean;
  save: () => void; exportPdf: () => void; issue: () => void;
}) {
  const totals = result?.totals;
  const issued = isIssued(record);
  const documentPending = mobileLink && issued && record.document.status !== 'ready';
  const footer = useRef<HTMLElement>(null);
  useEffect(() => {
    if(!footer.current)return;
    const updateHeight=()=>document.documentElement.style.setProperty('--counter-billing-bar-height', (footer.current?.offsetHeight??0)+'px');
    const observer=new ResizeObserver(updateHeight);
    observer.observe(footer.current);
    updateHeight();
    return ()=>{observer.disconnect();document.documentElement.style.removeProperty('--counter-billing-bar-height');};
  },[]);
  return <footer ref={footer} className="billing-bar chrome">
    <div className="bill-money">
      <span>Grand total</span>
      <strong data-testid="grand-total">{money(totals?.gross ?? '0')}</strong>
    </div>
    <dl className="bill-tax">
      <div><dt>Taxable value</dt><dd>{money(totals?.taxable ?? '0')}</dd></div>
      <div><dt>GST included</dt><dd>{money(totals?.tax ?? '0')}</dd></div>
      <div className="tax-split">
        {totals?.igst != null ? <><dt>IGST</dt><dd>{money(totals.igst)}</dd></> :
          <><dt>CGST / SGST</dt><dd>{money(totals?.cgst ?? '0')} / {money(totals?.sgst ?? '0')}</dd></>}
      </div>
    </dl>
    <div className="bill-controls">
      <span className="save-status" role="status">{status}</span>
      <div className="bill-actions">
        {!issued && <Button icon="save" disabled={busy} onClick={save}>Save draft</Button>}
        <Button kind="outlined" icon="download" disabled={busy || documentPending} onClick={exportPdf}>Export PDF</Button>
        <Button kind="filled" icon="print" disabled={busy || documentPending} onClick={issue}>{issued ? (isDesktop() ? 'Print invoice' : 'Open printable PDF') : isProduction() || mobileLink ? 'Finalize invoice' : 'Finalize and Print'}</Button>
      </div>
    </div>
  </footer>;
}

function Studio({ initial }: { initial: Initial }) {
  const readLocation = () => window.location.pathname === '/data-vault' ? '/settings#vault' : window.location.pathname + window.location.hash;
  const [location, setLocation] = useState(readLocation);
  const [path, section] = location.split('#');
  const route = bookRoute(path);
  const studioPage = path === '/';
  const navigate = (next: string) => {
    if (next === location) return;
    window.history.pushState(null, '', next);
    setLocation(next);
  };
  useEffect(() => {
    const followHistory = () => setLocation(readLocation());
    if (window.location.pathname === '/data-vault') window.history.replaceState(null, '', '/settings#vault');
    window.addEventListener('popstate', followHistory);
    return () => window.removeEventListener('popstate', followHistory);
  }, []);
  const [profile, setProfile] = useState(initial.profile);
  const [preferences, setPreferences] = useState(initial.preferences);
  const [recentSupply, setRecentSupply] = useState<string[]>([]);
  useEffect(() => {
    if (studioPage) void api<string[]>('recent-supply').then(setRecentSupply).catch(() => {});
  }, [studioPage]);
  const [theme, setTheme] = useState<Theme>(initial.theme);
  const [appearance, setAppearance] = useState(() => initial.appearance ?? readAppearance());
  const systemDark = useMedia('(prefers-color-scheme: dark)');
  const resolvedTheme = theme === 'system' ? systemDark ? 'dark' : 'light' : theme;
  const [modal, setModal] = useState<Modal | undefined>(() =>
    (initial.productionStatus === 'setup' || (initial.desktop && !initial.profile.name)) ? { type: 'profile' } : undefined);
  const [productionStatus, setProductionStatus] = useState(initial.productionStatus);
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);
  const [notices, setNotices] = useState<(Notification & {id: number; created: number})[]>([]);
  const nextNotice = useRef(0);
  const notifiedUpdates = useRef(new Set<string>());
  const addNotice = useCallback((notice: Notification) => {
    if (!notice?.text) return;
    if(notice.update){if(notifiedUpdates.current.has(notice.text))return;notifiedUpdates.current.add(notice.text);}
    setNotices(previous => [...previous.filter(item => item.text !== notice.text), {
      ...notice, id: ++nextNotice.current, created: Date.now(),
    }].slice(-4));
  }, []);
  const dismissNotice = (id: number) => setNotices(previous => previous.filter(item=>item.id!==id));
  const report = useCallback((error: unknown) => addNotice({ text: errorMessage(error), error: true }), [addNotice]);
  useEffect(() => {
    const receive = (event: Event) => addNotice((event as CustomEvent<Notification>).detail);
    document.addEventListener('counter:notification', receive);
    return () => document.removeEventListener('counter:notification', receive);
  }, [addNotice]);
  useEffect(() => {
    if (!initial.mobileLink) return;
    let active=true;
    const check=()=>void api<{configured:boolean;state:string;latest?:string}>('private-update-status')
      .then(state=>{
        if(!active||!state.configured||!state.latest)return;
        if(state.state==='available')addNotice({text:'Update available · '+state.latest,update:true});
        if(state.state==='ready')addNotice({text:'Update downloaded · '+state.latest,update:true});
      }).catch(()=>{});
    check();
    const timer=window.setInterval(check,30000);
    return ()=>{active=false;window.clearInterval(timer);};
  }, [initial.mobileLink,addNotice]);
  const draft = useDraft(initial.record, initial.saved, report);
  const { record } = draft;
  useEffect(() => {
    if (!isIssued(record) && record.tax_type !== undefined) draft.update({ tax_type: undefined });
  }, [record, draft.update]);
  const [entryError, setEntryError] = useState<string>();
  const [pageNumber, setPageNumber] = useState(0);
  const [page, setPage] = useState<Page | undefined>(initial.preview);
  const [drawing, setDrawing] = useState(false);
  const previewed = useRef({ record: initial.record, profile: initial.profile, page: 0 });
  const [expanded, setExpanded] = useState(false);
  const [split, setSplit] = useState(53);
  const workspace = useRef<HTMLDivElement>(null);
  const customerKey = useRef<string>();
  const productKey = useRef<string>();
  const issued = isIssued(record);
  const [financialRevision, setFinancialRevision] = useState('');
  const [refreshRevision, setRefreshRevision] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const refreshFlight = useRef(false);
  const [phoneConnected, setPhoneConnected] = useState<boolean>();
  const [authorityHolder, setAuthorityHolder] = useState<'desktop' | 'phone'>('desktop');
  const [outboundPending, setOutboundPending] = useState(0);
  const [finalizingPhase, setFinalizingPhase] = useState('');
  const [queuedId, setQueuedId] = useState<string>();
  const [expiredId, setExpiredId] = useState<string>();
  const draftPending = !issued && queuedId === record.id;
  const draftExpired = draftPending && expiredId === record.id;
  const documentStatus = issued ? record.document.status : undefined;
  const draftRef = draft.current;
  const loadDraft = draft.load;
  useEffect(() => {
    if (!initial.mobileLink) return;
    const controller = new AbortController();
    const refresh = () => void api<{status: string; financialImported: number; originalsArchived: number; authorityHolder?: 'desktop' | 'phone'; outboundPending?: number}>('link-status', {}, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        setPhoneConnected(data.status === 'connected');
        if (data.authorityHolder) setAuthorityHolder(data.authorityHolder);
        setOutboundPending(data.outboundPending ?? 0);
        setFinancialRevision(data.financialImported + ':' + data.originalsArchived);
      })
      .catch(() => { if (!controller.signal.aborted) setPhoneConnected(false); });
    refresh();
    const timer = window.setInterval(refresh, 1000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [initial.mobileLink]);
  useEffect(() => {
    if (!initial.mobileLink || documentStatus === 'ready') return;
    const controller = new AbortController();
    const watch = async () => {
      try {
        const status = await api<{record?: Issued; pending?: boolean; expired?: boolean}>(
          'issuance-status', { id: record.id }, { signal: controller.signal },
        );
        if (controller.signal.aborted || draftRef.current.id !== record.id) return;
        if (status.record) {
          if (!isIssued(draftRef.current)) {
            loadDraft(status.record, true);
            setPageNumber(0);
            setEntryError(undefined);
            setModal(previous => previous?.type === 'issue' ? undefined : previous);
          } else if (draftRef.current.document.status !== status.record.document.status) {
            loadDraft(status.record, true);
          }
        } else if (status.pending) {
          setQueuedId(record.id);
          if (status.expired) setExpiredId(record.id);
        }
      } catch { /* Keep the last known state until the local service responds. */ }
    };
    void watch();
    const timer = window.setInterval(watch, 1000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [initial.mobileLink, record.id, documentStatus, draftRef, loadDraft]);
  const [proposal, setProposal] = useState<{ date: string; number?: string; reason?: string; linked?: LinkedNumbering }>();
  useEffect(() => {
    if (issued || !studioPage) return;
    const controller = new AbortController();
    const refresh = () => { void api<Numbering & Partial<LinkedNumbering>>('numbering', { date: record.date }, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return;
        setProposal({ date: record.date, number: data.next[0] ?? (initial.mobileLink ? undefined : 'Series is full'), reason: data.reason, linked: initial.mobileLink ? data as LinkedNumbering : undefined });
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setProposal({ date: record.date, number: initial.mobileLink ? undefined : 'Sequence unavailable',
          reason: 'Desktop Link status is unavailable.' });
      }); };
    refresh();
    window.addEventListener('focus', refresh);
    const timer = window.setInterval(refresh, initial.mobileLink ? 1000 : 15000);
    return () => { controller.abort(); window.clearInterval(timer); window.removeEventListener('focus', refresh); };
  }, [record.date, record.id, issued, studioPage, initial.mobileLink, financialRevision, refreshRevision]);
  const currentProposal = proposal?.date === record.date ? proposal : undefined;
  const states = Object.entries(initial.states).map(([key, name]): SelectOption => [key, key + ' · ' + name, name]);
  states.sort((a, b) => Number(a[0]) - Number(b[0]));
  const supplyStates = [...states].sort((a, b) => {
    const rank = (key: string) => recentSupply.includes(key) ? recentSupply.indexOf(key) : recentSupply.length;
    return rank(a[0]) - rank(b[0]);
  });

  useEffect(() => { setResolvedTheme(theme, systemDark); }, [theme, systemDark]);
  useEffect(() => {
    Object.assign(document.documentElement.dataset, { text: appearance.text, density: appearance.density, reduce: String(appearance.reduce) });
    if (!initial.appearance) {
      try { localStorage.setItem('counter-appearance', JSON.stringify(appearance)); } catch { /* Apply for this session. */ }
    }
  }, [appearance, initial.appearance]);

  useEffect(() => {
    if (previewed.current.record === record && previewed.current.profile === profile && previewed.current.page === pageNumber) return;
    const controller = new AbortController();
    const id = window.setTimeout(() => {
      setDrawing(true);
      void api<Page>('preview', { record, page: pageNumber }, { signal: controller.signal })
        .then(result => {
          previewed.current = { record, profile, page: pageNumber };
          setPage(result);
        })
        .catch(error => { if (!controller.signal.aborted) report(error); })
        .finally(() => { if (!controller.signal.aborted) setDrawing(false); });
    }, 120);
    return () => { controller.abort(); window.clearTimeout(id); };
  }, [record, profile, pageNumber, report]);

  const inform = (text: string) => addNotice({ text });
  const close = () => setModal(undefined);
  const run = async (operation: () => Promise<void>) => {
    if (locked.current) return false;
    locked.current = true;
    setBusy(true);
    try { await operation(); return true; }
    catch (error) { report(error); return false; }
    finally { locked.current = false; setBusy(false); }
  };
  const focusProduct = () => requestAnimationFrame(() => document.getElementById('product-description')?.focus());
  const activeDraft = () => {
    const current = draft.current.current;
    if (isIssued(current)) throw Error('Open a draft to edit an invoice.');
    return current;
  };
  const update = (patch: Partial<Draft>) => {
    if (locked.current || draftPending) return;
    setEntryError(undefined);
    draft.update(patch);
  };
  const load = (invoice: Invoice, saved = true) => {
    draft.load(invoice, saved);
    setPageNumber(0);
    setPage(undefined);
    setEntryError(undefined);
    customerKey.current = undefined;
    productKey.current = undefined;
    close();
  };
  const clear = () => {
    productKey.current = undefined;
    update({ entry: {}, edit_index: -1 });
    focusProduct();
  };
  const add = () => {
    void run(async () => {
      const current = activeDraft();
      if (current.items.length >= 250 && current.edit_index < 0) throw Error('An invoice can contain up to 250 products.');
      let item: Item;
      try {
        ({ item } = await api<{ item: Item }>('item', current.entry));
      } catch (error) {
        setEntryError(errorMessage(error));
        return;
      }
      const items = [...current.items];
      if (current.edit_index < 0) items.push(item);
      else items[current.edit_index] = item;
      productKey.current = undefined;
      setEntryError(undefined);
      draft.update({ items, entry: {}, edit_index: -1 });
      focusProduct();
    });
  };
  const edit = (index: number) => {
    const current = activeDraft();
    if (current.edit_index === index) { focusProduct(); return; }
    if (Object.values(current.entry).some(Boolean)) { report(Error('Add or clear the current product entry before editing another item.')); return; }
    productKey.current = undefined;
    update({ edit_index: index, entry: current.items[index] });
    focusProduct();
  };
  const remove = (index: number) => {
    const current = activeDraft();
    const editIndex = current.edit_index;
    update({ items: current.items.filter((_, i) => i !== index),
      edit_index: editIndex === index ? -1 : editIndex > index ? editIndex - 1 : editIndex,
      entry: editIndex === index ? {} : current.entry });
    if (editIndex === index) productKey.current = undefined;
  };
  const move = (index: number, offset: number) => {
    const { items } = activeDraft();
    const next = index + offset;
    if (next < 0 || next >= items.length) return;
    const changed = [...items];
    [changed[index], changed[next]] = [changed[next], changed[index]];
    update({ items: changed });
  };
  const duplicate = (index: number) => {
    const { items } = activeDraft();
    if (items.length >= 250) { report(Error('An invoice can contain up to 250 products.')); return; }
    update({ items: [...items.slice(0, index + 1), items[index], ...items.slice(index + 1)] });
  };
  const increment = (index: number) => void run(async () => {
    const items = [...activeDraft().items];
    const changed = await api<{ item: Item }>('item-increment', items[index]);
    items[index] = changed.item;
    draft.update({ items });
  });

  const chooseCustomer = (value: CatalogCustomer) => {
    customerKey.current = value.id;
    const { name, mobile, gstin, address } = value;
    draft.update({ party: { name, mobile, gstin, address } });
  };
  const chooseProduct = (value: CatalogProduct) => {
    productKey.current = value.id;
    const { description, hsn, rate, unit, list_price, price } = value;
    draft.update({ entry: { description, hsn, rate, unit, list_price, price: value.last_price ?? price,
      quantity: activeDraft().entry.quantity || '1' } });
  };
  const findCustomer = () => void run(async () => {
    const rows = await api<CatalogCustomer[]>('catalog', { kind: 'customers' });
    setModal({ type: 'choices', title: 'Find customer', search: 'Search saved customers', empty: 'No saved customers.',
      choices: rows.filter(value => !value.archived).map(value => ({ id: value.id, title: value.name,
        detail: [value.mobile, value.gstin, value.address].filter(Boolean).join(' · '),
        choose: () => { chooseCustomer(value); close(); } })) });
  });
  const saveCustomer = () => void run(async () => {
    const { id } = await api<{ id: string }>('catalog-save', { kind: 'customers', id: customerKey.current, value: activeDraft().party });
    customerKey.current = id;
    inform('Customer saved.');
  });
  const findProduct = () => void run(async () => {
    const rows = await api<CatalogProduct[]>('catalog', { kind: 'products' });
    setModal({ type: 'choices', title: 'Find product', search: 'Search by description or HSN', empty: 'No saved products.',
      choices: rows.filter(item => !item.archived).map(item => ({ id: item.id, title: item.description,
        detail: [item.hsn, item.aliases, item.unit, item.rate + '% GST'].filter(Boolean).join(' · '),
        choose: () => { chooseProduct(item); close(); } })) });
  });
  const saveProduct = () => void run(async () => {
    const entry = activeDraft().entry;
    const { id } = await api<{ id: string }>('catalog-save', { kind: 'products', id: productKey.current, value: entry });
    productKey.current = id;
    inform('Product saved.');
  });
  const openPage = (next: string) => void run(async () => {
    if (!await draft.save()) return;
    setExpanded(false);
    navigate(next);
  });
  const openBookDraft = async ({ id }: { id: string }, action: 'edit' | 'duplicate' | 'correction') => {
    if (!await draft.save()) throw Error('Save the active draft before opening another record.');
    const invoice = action === 'edit' ? await api<Draft>('record', { id, issued: false })
      : await api<Draft>('book-duplicate', { id, correction: action === 'correction' });
    load(invoice);
    setExpanded(false);
    navigate('/');
  };
  const deleteBookDraft = async (id: string, revision: number) => {
    if (draft.current.current.id === id && !await draft.save()) throw Error('Save the active draft before deleting it.');
    const { draft: replacement } = await api<{ draft: Draft }>('book-delete-draft', { id, revision });
    if (draft.current.current.id === id) load(replacement, false);
  };
  const startNew = (choice?: 'save' | 'discard') => void run(async () => {
    const before = draft.current.current;
    if (!isIssued(before) && before.revision && !choice && !draftPending) { setModal({ type: 'new' }); return; }
    if (!isIssued(before) && !before.revision && !choice) {
      if(initial.mobileLink && currentProposal?.linked?.dateMismatch) load(await api<Draft>('new'));
      document.querySelector('.editor-pane')?.scrollTo(0, 0);
      return;
    }
    if (choice === 'save' && !await draft.save(true)) return;
    if (choice === 'discard') {
      await draft.settled();
      await api('discard', { id: before.id, revision: draft.savedRevision() });
    }
    load(await api<Draft>('new'));
    document.querySelector('.editor-pane')?.scrollTo(0, 0);
  });
  const save = () => void run(async () => { if (await draft.save(true)) inform('Draft saved.'); });
  const exportPdf = () => void run(async () => {
    await download(draft.current.current);

  });
  const print = () => {
    if (issued) {
      if (isDesktop()) void run(() => openPrintable(Promise.resolve(draft.current.current)));
      else exportPdf();
      return;
    }
    void run(async () => {
      if (initial.mobileLink && authorityHolder === 'phone' && currentProposal?.linked?.dateMismatch) {
        report(Error('Update the recovered draft to today’s date, then review it before finalizing.'));
        return;
      }
      await api<Result>('validate', activeDraft());
      setModal({ type: 'issue' });
    });
  };
  const finalize = () => void run(async () => {
    if (draftPending || !await draft.save(true)) return;
    if (initial.mobileLink && authorityHolder === 'phone' && currentProposal?.linked?.dateMismatch) {
      report(Error('Update the draft to today’s date and review it first.'));
      close();
      return;
    }
    const submittedId = activeDraft().id;
    setFinalizingPhase('Finalizing invoice.');
    try {
      const response = await api<{ record?: Issued; pending?: boolean; warning?: string; local?: boolean }>('finalize', {
        ...activeDraft(), saved_revision: draft.savedRevision(),
      });
      if (response.pending) {
        setQueuedId(submittedId);
        setProposal(undefined);
        close();
        inform(phoneConnected ? 'Sent to the paired phone. Waiting for the verified invoice number.' : 'Connection unavailable — draft preserved. The authorized phone will finalize when connected.');
        return;
      }
      if (!response.record) throw Error('Finalization could not be confirmed. The saved draft can be retried.');
      load(response.record);
      if (response.warning) { report(Error(response.warning)); return; }
      if (initial.mobileLink) {
        inform(response.record.document.status === 'ready'
          ? `Invoice ${response.record.number} finalized and PDF archived locally.`
          : `Invoice ${response.record.number} finalized locally.`);
        return;
      }
      if (isDesktop() && response.record.document.status === 'ready') await openPrintable(Promise.resolve(response.record));
      if (!isDesktop() && preferences.auto_pdf) await download(response.record);
      inform('Invoice finalized and archived.');
    } finally {
      setFinalizingPhase('');
    }
  });
  const restoreVault = async (name: string) => {
    if (!await draft.save()) throw Error('Save the active draft before restoring.');
    const restored = await api<Initial>('restore', { name, confirmed_latest: true });
    setProfile(restored.profile);
    setTheme(restored.theme);
    if (restored.appearance) setAppearance(restored.appearance);
    setPreferences(restored.preferences);
    load(restored.record, restored.saved);
  };
  const changeTheme = (next: Theme) => void run(async () => { await api('theme', { theme: next }); setTheme(next); });
  const changeAppearance = (next: Appearance) => {
    if (initial.appearance) void run(async () => { setAppearance(await api<Appearance>('appearance', next)); });
    else setAppearance(next);
  };
  const refreshAll = async () => {
    if (refreshFlight.current || locked.current || modal) return;
    refreshFlight.current = true;
    setRefreshing(true);
    let result = 'Refreshed locally';
    try {
      if (initial.mobileLink) {
        try {
          const before = await api<{lastSync?: string; device?: string}>('link-status', {}, {signal: AbortSignal.timeout(2500)});
          await api('link-refresh', {}, {signal: AbortSignal.timeout(3000)});
          if (before.device) {
            const deadline = Date.now() + 8000;
            do {
              const state = await api<{lastSync?: string; status: string; conflictCount?: number; outboundPending?: number; pendingImports?: number; pendingDocuments?: number}>('link-status', {}, {signal: AbortSignal.timeout(2000)});
              if (state.conflictCount) { result = 'Financial conflict requires review'; break; }
              if (state.status === 'connected' && state.lastSync && state.lastSync !== before.lastSync) {
                result = state.outboundPending || state.pendingImports || state.pendingDocuments ? 'Connected · changes pending' : 'Synchronized'; break;
              }
              if (state.status === 'connected') result = 'Connected · synchronization pending';
              await new Promise(resolve => window.setTimeout(resolve, 350));
            } while (Date.now() < deadline);
            if (result === 'Refreshed locally') result = 'Refreshed locally · Unable to connect';
          }
        } catch { result = 'Refreshed locally · Unable to connect'; }
      }
      const local = await api<{profile: Profile; preferences: Initial['preferences']}>('refresh-state');
      // The local draft and form buffers remain owned by their existing editors.
      setProfile(local.profile);
      setPreferences(local.preferences);
      setRecentSupply(await api<string[]>('recent-supply'));
      setRefreshRevision(value => value + 1);
      if (result.includes('Unable to connect') || result.includes('conflict') || result.includes('pending')) inform(result);
    } catch (error) { report(error); }
    finally { refreshFlight.current = false; setRefreshing(false); }
  };
  const toggleTheme = () => changeTheme(resolvedTheme === 'light' ? 'dark' : 'light');
  const togglePreview = () => setExpanded(current => !current);

  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (!studioPage) return;
      if (event.key === 'Escape' && expanded && !modal) { setExpanded(false); return; }
      if (!(event.ctrlKey || event.metaKey) || event.repeat || modal) return;
      const key = event.key.toLowerCase();
      if (key === 's' && !issued) { event.preventDefault(); save(); }
      if (key === 'enter' && !issued && !expanded) { event.preventDefault(); add(); }
      if (key === 'p') { event.preventDefault(); print(); }
    };
    window.addEventListener('keydown', handle);
    return () => window.removeEventListener('keydown', handle);
  });
  useEffect(() => {
    const timers = notices.filter(notice=>!notice.error).map(notice=>window.setTimeout(
      ()=>dismissNotice(notice.id), Math.max(0, (notice.downloadToken ? 12000 : 6000) - (Date.now()-notice.created)),
    ));
    return () => timers.forEach(timer=>window.clearTimeout(timer));
  }, [notices]);

  const nav: [string, string][] = [['/', 'Billing Studio'], ['/invoice-book', 'Invoice Book'],
    ['/products', 'Products'], ['/customers', 'Customers'], ['/reports', 'Reports'], ['/settings', 'Settings']];
  const adjustSplit = (value: number) => setSplit(Math.max(42, Math.min(70, value)));

  return <div className={'studio' + (expanded ? ' preview-expanded' : '') + (route ? ' book-page' : '')}>
    <a className="skip" href={studioPage ? '#billing-editor' : route ? '#invoice-book-content' : '#page-content'}>
      {studioPage ? 'Skip to invoice editor' : 'Skip to page content'}
    </a>
    <header className="app-header chrome">
      <div className="brand">
        <span className="product-mark" aria-hidden="true" />
        <div className="brand-text"><strong>{initial.edition?.name || profile.name || 'COUNTER-037'}</strong>{!isProduction() && <small className="environment-label">Development</small>}</div>
      </div>
      <div className="header-end"><nav aria-label="Billing navigation" className="main-nav">
        {nav.map(([target, label]) => (target === path || (target === '/invoice-book' && route))
          ? <span key={target} aria-current="page" className="active-nav">{label}</span>
          : <Button key={target} disabled={busy} onClick={() => openPage(target)}>{label}</Button>)}
      </nav>
      <div className="header-actions">
        {initial.mobileLink && (
          <button type="button"
            className={'link-pill ' + (phoneConnected ? 'is-connected' : phoneConnected === false ? 'is-offline' : 'is-waiting')}
            title={phoneConnected ? 'Paired phone connected · Open Desktop Link' : phoneConnected === false ? 'Phone offline · Recent mobile invoices may still be waiting to sync' : 'Checking phone connection'}
            aria-label={phoneConnected ? 'Companion connected. Open Desktop Link' : 'Phone offline. Open Desktop Link'}
            onClick={() => openPage('/settings#link')}>
            <span className="link-dot" aria-hidden="true" />
            <span>{phoneConnected ? 'Connected' : phoneConnected === false ? 'Offline' : 'Checking'}</span>
          </button>
        )}
        <span className={refreshing ? "global-refresh refreshing" : "global-refresh"}>
          <IconButton label="Refresh and synchronize" icon="reset" disabled={refreshing || busy || !!modal} onClick={() => void refreshAll()} />
        </span>
        <IconButton label={resolvedTheme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
          icon={resolvedTheme === 'light' ? 'moon' : 'sun'} onClick={toggleTheme} />
        <Button className="new-invoice-action" kind="filled" icon="plus" onClick={() => { if (!studioPage) navigate('/'); startNew(); }}
          disabled={busy}>New invoice</Button>
      </div></div>
    </header>
    <FinancialRevision.Provider value={financialRevision + ":" + refreshRevision}>
    {route ? <InvoiceBook route={route} navigate={navigate} openDraft={openBookDraft} deleteDraft={deleteBookDraft} />
      : path === '/products' || path === '/customers' ? <CatalogPage key={path} kind={path === '/products' ? 'products' : 'customers'} navigate={navigate} />
      : path === '/reports' ? <ReportsPage />
      : path === '/settings' ? <SettingsPage profile={profile} editProfile={() => setModal({ type: 'profile' })}
          productionStatus={productionStatus} activateProduction={() => setModal({ type: 'activation' })}
          section={section} restore={restoreVault} preferences={preferences} changePreferences={setPreferences}
          states={states} theme={theme} changeTheme={changeTheme} appearance={appearance} changeAppearance={changeAppearance} navigate={navigate} mobileLink={initial.mobileLink} edition={initial.edition} />
      : <>
    <main ref={workspace} className="workspace" style={{ '--editor-width': split + '%' } as CSSProperties}>
      <Editor record={record} proposedNumber={draftPending ? undefined : currentProposal?.number ?? currentProposal?.linked?.currentNext ?? currentProposal?.linked?.lastKnown ?? undefined}
        currentBusinessDate={initial.mobileLink && !draftPending ? currentProposal?.linked?.businessDate : undefined}
        linkedNumberHint={initial.mobileLink ? draftExpired ? 'Earlier-dated request preserved. Review the saved draft before preparing a new invoice.'
          : draftPending ? 'Waiting for the phone to finalize this draft.'
          : authorityHolder === 'desktop' ? (currentProposal?.number
            ? 'Ready to finalize on Windows.'
            : currentProposal?.reason ?? 'Checking local invoice sequence.')
          : currentProposal?.linked?.dateMismatch ? 'Current business-date sequence shown. Update the saved draft before finalizing.'
          : currentProposal?.number ? 'Verified phone sequence.'
          : currentProposal?.reason ?? 'Phone currently holds billing authority. Save draft offline or switch billing in Desktop Link.' : undefined}
        openNumbering={()=>openPage('/settings#numbering')}
        supplierState={profile.state} states={supplyStates} result={issued ? record.result : page?.result} busy={busy || draftPending} error={entryError}
        addressWarning={page?.address_warning} update={update}
        actions={{ findCustomer, saveCustomer, findProduct, saveProduct, chooseCustomer, chooseProduct, add, edit, remove, move, duplicate, increment, clear }} />
      <div className="splitter" role="separator" aria-label="Resize invoice editor" aria-controls="billing-editor"
        aria-orientation="vertical" aria-valuemin={42} aria-valuemax={70} aria-valuenow={split} tabIndex={0}
        onPointerDown={event => { event.currentTarget.setPointerCapture(event.pointerId); }}
        onPointerMove={event => {
          if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
          const bounds = workspace.current!.getBoundingClientRect();
          adjustSplit(Math.round(100 * (event.clientX - bounds.left) / bounds.width));
        }}
        onKeyDown={event => {
          if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
            event.preventDefault();
            adjustSplit(split + (event.key === 'ArrowLeft' ? -2 : 2));
          }
        }}><span /></div>
      <Preview page={page} loading={drawing} changePage={setPageNumber} expanded={expanded} expand={togglePreview} />
    </main>
    <BillingBar record={record} result={issued ? record.result : page?.result}
      status={finalizingPhase ? finalizingPhase
        : draftExpired ? 'Draft needs review · Earlier date'
        : draftPending ? 'Queued for phone companion'
        : initial.mobileLink && issued ? (
            documentStatus === 'ready'
              ? (outboundPending > 0 ? 'Invoice finalized · Sync pending' : phoneConnected ? 'Invoice finalized · Synchronized' : 'Invoice finalized')
              : 'Generating PDF'
          )
        : isProduction() && issued ? 'Invoice finalized' : statusLabel[draft.status]}
      busy={busy || draftPending} mobileLink={initial.mobileLink}
      save={save} exportPdf={exportPdf} issue={print} />
    </>}
    </FinancialRevision.Provider>
    <div className="notice-stack" aria-label="Notifications">
      {notices.map(notice=><div key={notice.id} className={'notice' + (notice.error ? ' notice-error' : '')} role={notice.error ? 'alert' : 'status'}>
        <div className="notice-body"><span>{notice.text}</span>
          {notice.downloadToken && <div className="notice-actions">
            <button type="button" onClick={()=>window.location.assign('/desktop-command/download/'+notice.downloadToken+'/file')}>Open file</button>
            <button type="button" onClick={()=>window.location.assign('/desktop-command/download/'+notice.downloadToken+'/folder')}>Open folder</button>
          </div>}
          {notice.update && <button type="button" onClick={()=>openPage('/settings#updates')}>View update</button>}
        </div><IconButton label="Dismiss message" icon="close" onClick={() => dismissNotice(notice.id)} />
      </div>)}
    </div>
    {modal?.type === 'choices' && <Dialog title={modal.title} close={close}><Choices modal={modal} /></Dialog>}
    {modal?.type === 'profile' && <ProfileDialog profile={profile} states={states} busy={busy} close={close} mobileLink={initial.mobileLink} edition={initial.edition}
      save={value => run(async () => { setProfile(await api<Profile>('profile', value)); if (isProduction()) setProductionStatus(await api<Initial['productionStatus']>('production-status')); close(); inform('Business profile saved.'); })} />}
    {modal?.type === 'activation' && <Dialog title="Activate production billing?" close={close} actions={<>
      <Button onClick={close} disabled={busy}>Cancel</Button>
      <Button kind="filled" disabled={busy} onClick={() => void run(async () => {
        await api('activate-production', { confirmed: true }); setProductionStatus('active'); close(); inform('Production billing activated for the approved scope.');
      })}>Confirm activation</Button>
    </>}><p>Confirm the reviewed GST rates, HSN classifications, place of supply, invoice numbering and particulars, rounding, and statutory obligations for this business.</p></Dialog>}
    {modal?.type === 'new' && <Dialog title="Start a new invoice?" close={close} actions={<>
      <Button onClick={close} disabled={busy}>Cancel</Button>
      <Button onClick={() => startNew('discard')} disabled={busy}>Discard draft</Button>
      <Button kind="filled" onClick={() => startNew('save')} disabled={busy}>Save and start new</Button>
    </>}><p>Save this draft to reopen it later, or discard it and begin a new invoice.</p></Dialog>}
    {modal?.type === 'issue' && <Dialog title={isProduction() || initial.mobileLink ? 'Finalize invoice?' : 'Finalize test invoice?'} close={close} actions={<>
      <Button onClick={close} disabled={busy}>Cancel</Button>
      <Button kind="filled" onClick={finalize} disabled={busy || draftPending || (!!initial.mobileLink && authorityHolder === 'phone' && !currentProposal?.linked?.currentNext && !currentProposal?.linked?.lastKnown)}>{isProduction() || initial.mobileLink ? 'Finalize invoice' : isDesktop() ? 'Finalize and print' : preferences.auto_pdf ? 'Finalize and export' : 'Finalize invoice'}</Button>
    </>}>{initial.mobileLink ? <>
      {(currentProposal?.number || currentProposal?.linked?.currentNext || currentProposal?.linked?.lastKnown) &&
        <p>Invoice <strong className="sp-mono">{currentProposal?.number ?? currentProposal?.linked?.currentNext ?? currentProposal?.linked?.lastKnown}</strong></p>}
      <p className="quiet-text">{authorityHolder === 'desktop'
        ? 'This invoice will be finalized and saved locally.'
        : 'Phone holds billing authority. Finalize through the connected phone or return billing to Windows.'}</p>
      {authorityHolder === 'phone' && <Button kind="outlined" disabled={busy} onClick={()=>{close();openPage('/settings#link');}}>Return billing to Windows</Button>}
    </> : <p>{isDesktop() ? 'Assign the invoice number and archive the original before opening the print dialog.'
      : preferences.auto_pdf ? 'Assign a TST invoice number and download a printable PDF.' : 'Assign a TST invoice number and archive the PDF.'}</p>}</Dialog>}
  </div>;
}

function App() {
  const [initial, setInitial] = useState<Initial>();
  const [startupReduce] = useState(() => readAppearance().reduce);
  const reduced = useMedia('(prefers-reduced-motion: reduce)') || (initial?.appearance?.reduce ?? startupReduce);
  const [elapsed, setElapsed] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!isDesktop()) return;
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.repeat) return;
      const active = 'md-dialog[open], md-menu[open], .document-pane.expanded, [aria-expanded="true"]';
      const interaction = document.querySelector(active) || event.composedPath().some(target =>
        target instanceof HTMLElement && (target.matches(active) || target.shadowRoot?.querySelector(active)));
      if (!interaction) window.setTimeout(() => {
        if (!event.defaultPrevented) window.location.assign('/desktop-command/windowed');
      }, 0);
    };
    window.addEventListener('keydown', escape, true);
    return () => window.removeEventListener('keydown', escape, true);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    const deadline = window.setTimeout(() => { controller.abort(); setError('The local workspace took too long to open. Check that Billing Studio is running and try again.'); }, 15000);
    setError('');
    void api<Initial>('initialize', {}, { signal: controller.signal }).then(data => {
      if (controller.signal.aborted) return;
      setResolvedTheme(data.theme);
      setInitial(data);
    }).catch(reason => { if (!controller.signal.aborted) setError(errorMessage(reason)); })
      .finally(() => window.clearTimeout(deadline));
    return () => { controller.abort(); window.clearTimeout(deadline); };
  }, [attempt]);
  useEffect(() => {
    if (reduced) return;
    const start = performance.now();
    const timer = window.setInterval(() => {
      const time = performance.now() - start;
      setElapsed(time);
      if (time >= 3500) window.clearInterval(timer);
    }, 40);
    return () => window.clearInterval(timer);
  }, [reduced]);
  if (initial && (reduced || elapsed >= 3500)) return <Studio initial={initial} />;
  const subtitle = 'GST Billing Studio';
  const brand = document.querySelector<HTMLMetaElement>('meta[name="counter-brand"]')?.content;
  return <main className="startup" aria-label="Starting Billing Studio"><span className="product-mark" aria-hidden="true" />
    <h1>{initial?.profile.name || (brand !== '__COUNTER_BRAND__' && brand) || 'COUNTER-037'}</h1>
    <div className="startup-status" data-stage={reduced || elapsed >= 1820 ? 'loading' : 'typing'}>
      {!error && (reduced ? <span role="status">Opening workspace…</span> : elapsed >= 1820
        ? <md-linear-progress indeterminate aria-label="Opening workspace" />
        : <span aria-label={subtitle}>{subtitle.slice(0, Math.ceil(elapsed / 1400 * subtitle.length))}</span>)}
    </div>
    {error && <><p role="alert">{error}</p><Button kind="filled" onClick={() => setAttempt(value => value + 1)}>Retry</Button></>}
  </main>;
}

createRoot(document.getElementById('root')!).render(<App />);

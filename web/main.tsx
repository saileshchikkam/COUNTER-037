import { useCallback, useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { createRoot } from 'react-dom/client';
import { api, download, emptyEntry, errorMessage, isIssued, money, useDraft } from './billing';
import type { Draft, Initial, Invoice, Issued, Item, Party, Preview as Page, Profile, Result, Theme } from './billing';
import { Button, Dialog, Field, IconButton, Select } from './material';
import type { SelectOption } from './material';
import { Editor } from './Editor';
import { bookRoute, InvoiceBook } from './InvoiceBook';
import { Preview } from './Preview';
import './theme.css';
import './studio.css';

type Choice = { id?: string | null; title: string; detail?: string; choose: () => void };
type Modal =
  | { type: 'choices'; title: string; choices: Choice[]; search: string; empty: string }
  | { type: 'profile' }
  | { type: 'new' }
  | { type: 'issue' }
  | { type: 'restore'; name: string }
  | { type: 'shortcuts' };

const statusLabel = { new: 'New draft', unsaved: 'Unsaved changes', saving: 'Saving draft…', saved: 'Draft saved',
  failed: 'Draft save failed', issued: 'Test invoice finalized' };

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

function ProfileDialog({ profile, states, busy, close, save }: {
  profile: Profile; states: SelectOption[]; busy: boolean; close: () => void; save: (profile: Profile) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState(profile);
  const [error, setError] = useState('');
  const fields = [['name', 'Business name', 100], ['gstin', 'Supplier GSTIN', 15], ['phone', 'Cell number', 25],
    ['address', 'Complete address', 240], ['bank', 'Bank details', 200], ['terms', 'Terms & conditions', 440]] as const;
  return <Dialog title="Business setup" close={close} actions={<>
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
      <Field label="Test invoice series" value="TST" readOnly />
    </div>
    {error && <p className="field-error" role="alert">{error}</p>}
  </Dialog>;
}

function BillingBar({ record, result, status, busy, save, exportPdf, issue }: {
  record: Invoice; result?: Result; status: string; busy: boolean;
  save: () => void; exportPdf: () => void; issue: () => void;
}) {
  const totals = result?.totals;
  const issued = isIssued(record);
  return <footer className="billing-bar chrome">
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
        <Button kind="outlined" icon="download" disabled={busy} onClick={exportPdf}>Export PDF</Button>
        <Button kind="filled" icon="print" disabled={busy} onClick={issue}>{issued ? 'Open printable PDF' : 'Finalize and Print'}</Button>
      </div>
    </div>
  </footer>;
}

function Studio({ initial }: { initial: Initial }) {
  const [path, setPath] = useState(() => window.location.pathname);
  const route = bookRoute(path);
  const navigate = (next: string) => {
    if (next === window.location.pathname) return;
    window.history.pushState(null, '', next);
    setPath(next);
  };
  useEffect(() => {
    const followHistory = () => setPath(window.location.pathname);
    window.addEventListener('popstate', followHistory);
    return () => window.removeEventListener('popstate', followHistory);
  }, []);
  const [profile, setProfile] = useState(initial.profile);
  const [theme, setTheme] = useState<Theme>(initial.theme);
  const [modal, setModal] = useState<Modal>();
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);
  const [notice, setNotice] = useState<{ text: string; error: boolean }>();
  const report = useCallback((error: unknown) => setNotice({ text: errorMessage(error), error: true }), []);
  const draft = useDraft(initial.record, initial.saved, report);
  const { record } = draft;
  const [entryError, setEntryError] = useState<string>();
  const [pageNumber, setPageNumber] = useState(0);
  const [page, setPage] = useState<Page | undefined>(initial.preview);
  const [drawing, setDrawing] = useState(false);
  const previewed = useRef({ record: initial.record, profile: initial.profile, page: 0 });
  const [expanded, setExpanded] = useState(false);
  const [split, setSplit] = useState(53);
  const [toolsOpen, setToolsOpen] = useState(false);
  const tools = useRef<HTMLElementTagNameMap['md-menu']>(null);
  const workspace = useRef<HTMLDivElement>(null);
  const customerKey = useRef<string>();
  const productKey = useRef<string>();
  const issued = isIssued(record);
  const states = Object.entries(initial.states).map(([key, name]): SelectOption => [key, key + ' · ' + name, name]);
  states.sort((a, b) => Number(a[0]) - Number(b[0]));

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);

  useEffect(() => {
    const menu = tools.current!;
    const willOpen = () => setToolsOpen(true);
    const willClose = () => setToolsOpen(false);
    menu.addEventListener('opening', willOpen);
    menu.addEventListener('closing', willClose);
    return () => {
      menu.removeEventListener('opening', willOpen);
      menu.removeEventListener('closing', willClose);
    };
  }, []);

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

  const inform = (text: string) => setNotice({ text, error: false });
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
    if (locked.current) return;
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

  const findCustomer = () => void run(async () => {
    const rows = await api<[string, Party][]>('customers');
    setModal({ type: 'choices', title: 'Find customer', search: 'Search saved customers', empty: 'No saved customers.',
      choices: rows.map(([id, value]) => ({ id, title: value.name, detail: [value.mobile, value.gstin, value.address].filter(Boolean).join(' · '),
        choose: () => { customerKey.current = id; update({ party: value }); close(); } })) });
  });
  const saveCustomer = () => void run(async () => {
    const { id } = await api<{ id: string }>('customer-save', { id: customerKey.current, value: activeDraft().party });
    customerKey.current = id;
    inform('Customer saved.');
  });
  const findProduct = () => void run(async () => {
    const { saved, recent } = await api<{ saved: [string, Item][]; recent: [null, Item][] }>('products');
    setModal({ type: 'choices', title: 'Find product', search: 'Search by description or HSN', empty: 'No saved or recent products.',
      choices: [...saved, ...recent].map(([id, item]) => ({ id, title: item.description, detail: `HSN ${item.hsn} · ${item.rate}% GST${id ? '' : ' · Recent invoice'}`,
        choose: () => { productKey.current = id ?? undefined; update({ entry: item }); close(); focusProduct(); } })) });
  });
  const saveProduct = () => void run(async () => {
    const { id } = await api<{ id: string }>('product-save', { id: productKey.current, value: activeDraft().entry });
    productKey.current = id;
    inform('Product saved.');
  });
  const openBook = () => void run(async () => {
    if (!await draft.save()) return;
    setExpanded(false);
    navigate('/invoice-book');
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
    if (!isIssued(before) && before.revision && !choice) { setModal({ type: 'new' }); return; }
    if (!isIssued(before) && !before.revision && !choice) {
      document.querySelector('.editor-pane')?.scrollTo(0, 0);
      return;
    }
    if (choice === 'save' && !await draft.save(true)) return;
    if (choice === 'discard') {
      await draft.save();
      await api('discard', { id: before.id });
    }
    load(await api<Draft>('new'));
    document.querySelector('.editor-pane')?.scrollTo(0, 0);
  });
  const save = () => void run(async () => { if (await draft.save(true)) inform('Draft saved.'); });
  const exportPdf = () => void run(async () => {
    await download(draft.current.current);
    inform('Test PDF exported.');
  });
  const print = () => {
    if (issued) { exportPdf(); return; }
    void run(async () => {
      await api<Result>('validate', activeDraft());
      setModal({ type: 'issue' });
    });
  };
  const finalize = () => void run(async () => {
    await draft.settled();
    const response = await api<{ record: Issued; warning?: string }>('finalize', activeDraft());
    load(response.record);
    if (response.warning) { report(Error(response.warning)); return; }
    await download(response.record);
    inform('Test invoice finalized. Printable PDF exported.');
  });
  const showBackups = (mode: 'verify' | 'restore') => void run(async () => {
    const names = await api<string[]>('backups');
    setModal({ type: 'choices', title: mode === 'verify' ? 'Verify test backup' : 'Restore test backup',
      search: 'Find backup', empty: 'Create a test backup first.',
      choices: names.map(name => ({ title: name, choose: () => {
        if (mode === 'restore') setModal({ type: 'restore', name });
        else void run(async () => { await api('verify-backup', { name }); close(); inform('Test backup verified.'); });
      } })) });
  });
  const toggleTheme = () => {
    const next = theme === 'light' ? 'dark' : 'light';
    setTheme(next);
    void api('theme', { theme: next }).catch(report);
  };
  const togglePreview = () => setExpanded(current => !current);

  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (route) return;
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
    if (!notice || notice.error) return;
    const timer = window.setTimeout(() => setNotice(current => current === notice ? undefined : current), 4500);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const toolbar: [string, () => void][] = [
    ['Business setup', () => setModal({ type: 'profile' })],
    ['Create test backup', () => void run(async () => {
      if (!await draft.save()) return;
      const backup = await api<{ name: string }>('backup');
      inform('Backup created · ' + backup.name);
    })],
    ['Verify test backup', () => showBackups('verify')],
    ['Restore test backup', () => showBackups('restore')],
    ['Keyboard shortcuts', () => setModal({ type: 'shortcuts' })],
  ];
  const adjustSplit = (value: number) => setSplit(Math.max(42, Math.min(70, value)));

  return <div className={'studio' + (expanded ? ' preview-expanded' : '')}>
    <a className="skip" href={route ? '#invoice-book-content' : '#billing-editor'}>
      {route ? 'Skip to Invoice Book' : 'Skip to invoice editor'}
    </a>
    <header className="app-header chrome">
      <div className="brand">
        <div className="brand-text"><strong>COUNTER-037</strong><span>{profile.name || 'Business setup required'}</span></div>
      </div>
      <nav aria-label="Billing navigation" className="main-nav">
        {route ? <Button onClick={() => navigate('/')}>Billing Studio</Button>
          : <span aria-current="page" className="active-nav">Billing Studio</span>}
        {route ? <span aria-current="page" className="active-nav">Invoice Book</span>
          : <Button icon="records" onClick={openBook} disabled={busy}>Invoice Book</Button>}
        <div className="tools-anchor" hidden={!!route}>
          <Button id="studio-tools" onClick={() => {
            if (toolsOpen) tools.current?.close(); else tools.current?.show();
          }} expanded={toolsOpen} popup="menu" disabled={busy} icon="down">Tools</Button>
          <md-menu ref={tools} anchor="studio-tools" positioning="fixed">
            {toolbar.map(([title, action]) => <md-menu-item key={title} onClick={action}>
              <span slot="headline">{title}</span>
            </md-menu-item>)}
          </md-menu>
        </div>
      </nav>
      <div className="header-actions">
        <IconButton label={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
          icon={theme === 'light' ? 'moon' : 'sun'} onClick={toggleTheme} />
        {!route && <Button kind="tonal" icon="plus" onClick={() => startNew()} disabled={busy}>New invoice</Button>}
      </div>
    </header>
    {route ? <InvoiceBook route={route} navigate={navigate} openDraft={openBookDraft} deleteDraft={deleteBookDraft} /> : <>
    <main ref={workspace} className="workspace" style={{ '--editor-width': split + '%' } as CSSProperties}>
      <Editor record={record} supplierState={profile.state} states={states} result={issued ? record.result : page?.result} busy={busy} error={entryError}
        update={update} actions={{ findCustomer, saveCustomer, findProduct, saveProduct, add, edit, remove, move, duplicate, increment, clear }} />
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
    <BillingBar record={record} result={issued ? record.result : page?.result} status={statusLabel[draft.status]} busy={busy}
      save={save} exportPdf={exportPdf} issue={print} />
    </>}
    {notice && <div className={'notice' + (notice.error ? ' notice-error' : '')} role={notice.error ? 'alert' : 'status'}>
      <span>{notice.text}</span><IconButton label="Dismiss message" icon="close" onClick={() => setNotice(undefined)} />
    </div>}
    {modal?.type === 'choices' && <Dialog title={modal.title} close={close}><Choices modal={modal} /></Dialog>}
    {modal?.type === 'profile' && <ProfileDialog profile={profile} states={states} busy={busy} close={close}
      save={value => run(async () => { setProfile(await api<Profile>('profile', value)); close(); inform('Business profile saved.'); })} />}
    {modal?.type === 'new' && <Dialog title="Start a new invoice?" close={close} actions={<>
      <Button onClick={close} disabled={busy}>Cancel</Button>
      <Button onClick={() => startNew('discard')} disabled={busy}>Discard draft</Button>
      <Button kind="filled" onClick={() => startNew('save')} disabled={busy}>Save and start new</Button>
    </>}><p>Save this draft to reopen it later, or discard it and begin a new invoice.</p></Dialog>}
    {modal?.type === 'issue' && <Dialog title="Finalize test invoice?" close={close} actions={<>
      <Button onClick={close} disabled={busy}>Cancel</Button>
      <Button kind="filled" onClick={finalize} disabled={busy}>Finalize and export</Button>
    </>}><p>A TST invoice number will be assigned and a printable test PDF will be exported. No physical printer will be used.</p></Dialog>}
    {modal?.type === 'restore' && <Dialog title="Restore test backup?" close={close} actions={<>
      <Button onClick={close} disabled={busy}>Cancel</Button>
      <Button kind="filled" disabled={busy} onClick={() => void run(async () => {
        if (!await draft.save()) return;
        const restored = await api<Initial>('restore', { name: modal.name });
        setProfile(restored.profile); setTheme(restored.theme); load(restored.record, restored.saved);
        inform('Test backup restored.');
      })}>Restore backup</Button>
    </>}><p>The current workspace will be backed up before restoring <strong>{modal.name}</strong>.</p></Dialog>}
    {modal?.type === 'shortcuts' && <Dialog title="Keyboard shortcuts" close={close}>
      <dl className="shortcuts"><dt>Save draft</dt><dd>Ctrl + S</dd><dt>Add or update product</dt><dd>Ctrl + Enter</dd>
        <dt>Finalize and print</dt><dd>Ctrl + P</dd><dt>Exit full-screen preview</dt><dd>Esc</dd></dl>
    </Dialog>}
  </div>;
}

function App() {
  const [initial, setInitial] = useState<Initial>();
  const [error, setError] = useState('');
  const begin = useCallback(() => {
    setError('');
    void api<Initial>('initialize').then(setInitial).catch(reason => setError(errorMessage(reason)));
  }, []);
  useEffect(begin, [begin]);
  if (initial) return <Studio initial={initial} />;
  return <main className="startup"><h1>Billing Studio</h1>
    {error ? <><p role="alert">{error}</p><Button kind="filled" onClick={begin}>Retry</Button></> :
      <md-linear-progress indeterminate aria-label="Opening test workspace" />}
  </main>;
}

createRoot(document.getElementById('root')!).render(<App />);

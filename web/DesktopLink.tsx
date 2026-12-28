import { useEffect, useState } from 'react';
import { api, errorMessage } from './billing';
import type { EditionInfo, LinkedNumbering } from './billing';
import { Button, Dialog, Select } from './material';

type Link = {
  addresses: string[];
  address: string | null;
  port: number | null;
  status: 'revoked' | 'connected' | 'waiting' | 'pairing' | 'stopped';
  device: string | null;
  lastSync: string | null;
  witnessed: number;
  error: string;
  pending: number;
  pendingToday?: number;
  expiredRequests?: number;
  authority?: string;
  authorityHolder?: 'desktop' | 'phone';
  authorityRevision?: number;
  pendingTarget?: string;
  outboundPending?: number;
  legacyMode?: boolean;
  protocolVersion?: number;
  dpapiProtected?: boolean;
  canSwitchToPhone?: boolean;
  canSwitchToWindows?: boolean;
  conflictCount?: number;
  conflicts?: { id: string; kind: string; detail: string; detectedAt: string }[];
  sealError?: string;
  financialReceived: number;
  financialImported: number;
  originalsArchived: number;
  pendingImports: number;
  pendingDocuments: number;
  numbering: LinkedNumbering;
};

const descriptions = {
  revoked: 'Access revoked',
  connected: 'Connected',
  waiting: 'Waiting for phone',
  pairing: 'Ready to pair',
  stopped: 'Paused',
};

export function DesktopLinkSettings({ edition }: { edition?: EditionInfo }) {
  const [link, setLink] = useState<Link>();
  const [address, setAddress] = useState('');
  const [pair, setPair] = useState<{ qr: string; code: string; expiresAt?: number }>();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [pollError,setPollError] = useState('');
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    let active = true;
    const refresh = () => void api<Link>('link-status').then(result => {
      if (active) { setLink(result); setPollError(''); }
    }).catch(failure => { if (active) setPollError(errorMessage(failure)); });
    refresh();
    const timer = window.setInterval(() => { refresh(); setNow(Date.now()); }, 1000);
    return () => { active = false; window.clearInterval(timer); };
  }, []);

  const run = async (action: string, data = {}) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await api<Link & { qr?: string; code?: string; expiresIn?: number | null }>(action, data);
      setLink(result);
      if (result.qr && result.code) {
        setPair({ qr: result.qr, code: result.code, expiresAt: result.expiresIn == null ? undefined : Date.now() + result.expiresIn * 1000 });
      } else if (action === 'link-disconnect' || action === 'link-revoke') {
        setPair(undefined);
      }
      if (action === 'link-sync') setNotice('Synchronization requested.');
      if (action === 'link-handover-to-phone') setNotice('Switch to Phone requested. Keep both apps open to finish switching.');
      if (action === 'link-handover-to-windows') setNotice('Return to Windows requested. Keep both apps open to finish switching.');
      if (action === 'link-handover-cancel') setNotice('Pending billing handover cancelled.');
      if (action === 'link-revoke') setConfirm(false);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally { setBusy(false); }
  };

  const choice = address || link?.address || link?.addresses[0] || '';
  const expired = !!pair?.expiresAt && now >= pair.expiresAt;
  const numbering = link?.numbering;

  return <section className="sp-page">
    <header className="sp-page-header">
      <h2>Desktop Link</h2>
      {link && <span role="status" className={`sp-badge sp-badge-${link.status}`}>
        <span className="link-dot" aria-hidden="true" />
        {descriptions[link.status]}
      </span>}
    </header>

    {link && <>
      <div className="sp-card">
        <div className="sp-card-header">
          <h3>Connection overview</h3>
        </div>
        <dl className="sp-kv-grid">
          <div><dt>Primary system</dt><dd>{edition?.name ?? 'COUNTER-037'} · Windows</dd></div>
          <div><dt>Trusted companion</dt><dd>{link.device ? 'Android phone' : 'Not paired'}</dd></div>
          <div><dt>Active billing device</dt><dd>{link.authorityHolder === 'phone' ? 'Phone (Shop companion)' : 'Windows (Primary)'}</dd></div>
          <div><dt>Synchronization</dt><dd>{link.conflictCount ? 'Financial conflict requires review' : link.sealError ? 'Recovery review required' : link.outboundPending || link.pendingImports || link.pendingDocuments || link.pendingToday ? 'Changes pending' : link.status === 'connected' ? 'Synchronized' : 'Saved locally'}</dd></div>
          <div><dt>Last synchronized</dt><dd>{link.lastSync ? new Date(link.lastSync).toLocaleString() : 'Never'}</dd></div>
          <div>
            <dt>{numbering?.currentNext ? 'Next invoice number' : numbering?.lastKnown ? 'Last known invoice' : 'Next invoice'}</dt>
            <dd className="sp-mono">
              {numbering?.currentNext ?? (numbering?.lastKnown ? `${numbering.lastKnown} (unverified)` : 'Awaiting verification')}
            </dd>
          </div>
        </dl>
        {link.status !== 'revoked' && <div className="sp-action-row">
          {link.port && link.device && <Button kind="filled" disabled={busy} onClick={() => void run('link-sync')}>Synchronize now</Button>}
          {link.device && !link.legacyMode && link.authorityHolder !== 'phone' && (
            <Button kind="outlined" disabled={busy || !link.canSwitchToPhone} onClick={() => void run('link-handover-to-phone')}>Switch billing to Phone</Button>
          )}
          {link.device && link.authorityHolder === 'phone' && !link.legacyMode && (
            <Button kind="filled" disabled={busy || !link.canSwitchToWindows} onClick={() => void run('link-handover-to-windows')}>Return billing to Windows</Button>
          )}
          {!!link.pendingTarget && (
            <Button kind="text" disabled={busy} onClick={() => void run('link-handover-cancel')}>Cancel handover</Button>
          )}
          <Button kind="outlined" disabled={busy} onClick={() => void run('link-refresh')}>Refresh connection</Button>
          {!link.port && <>
            <Select className="sp-compact-select" label="Local network" value={choice} options={link.addresses.map(ip => [ip, ip])} onValue={setAddress} />
            <Button kind="filled" disabled={busy || !choice} onClick={() => void run('link-connect', { address: choice })}>Connect mobile device</Button>
          </>}
          {!!link.port && <Button kind="outlined" disabled={busy} onClick={() => void run('link-disconnect')}>Pause Desktop Link</Button>}
        </div>}
      </div>

      <dl className="sp-stat-grid">
        <div><dt>Synchronized invoices</dt><dd>{link.financialImported}</dd></div>
        <div><dt>Archived original PDFs</dt><dd>{link.originalsArchived}</dd></div>
        <div><dt>Pending sync to Phone</dt><dd>{link.outboundPending ?? 0}</dd></div>
        <div><dt>Pending imports / PDFs</dt><dd>{link.pendingImports + link.pendingDocuments}</dd></div>
      </dl>

      {link.status !== 'revoked' && <div className="sp-card">
        <div className="sp-card-header">
          <div>
            <h3>{link.device ? 'Reconnect trusted phone' : 'Pair Android phone'}</h3>
            <p className="quiet-text">{link.device
              ? 'Identifies this desktop address and pinned certificate for the enrolled phone.'
              : 'Enrollment codes expire after two minutes and authorize one trusted phone.'}</p>
          </div>
          {!!link.port && <Button kind={pair && !expired ? 'outlined' : 'filled'} disabled={busy}
            onClick={() => void run('link-code')}>{pair && !expired ? 'Refresh QR' : 'Display QR'}</Button>}
        </div>
        {!link.port && <p className="quiet-text">Connect Desktop Link on a local network to generate a QR code.</p>}
        {link.port && expired && <p role="status" className="quiet-text">Code expired. Generate a new QR code when ready.</p>}
        {link.port && pair && !expired && <div className="sp-qr-panel">
          <img src={pair.qr} width="180" height="180" alt="Scan with COUNTER Mobile" />
          <div className="sp-qr-meta">
            {pair.expiresAt && <p role="status" className="quiet-text">Expires in {Math.max(0, Math.ceil((pair.expiresAt - now) / 1000))} seconds</p>}
            <details className="sp-details-inline"><summary>Manual code</summary><p className="manual-code">{pair.code}</p></details>
          </div>
        </div>}
      </div>}

      <details className="sp-card sp-details">
        <summary>Advanced diagnostics &amp; recovery</summary>
        <dl className="sp-kv-grid">
          <div><dt>Local endpoint</dt><dd className="sp-mono">{link.port ? `${link.address}:${link.port}` : 'Paused'}</dd></div>
          <div><dt>Transport</dt><dd>Pinned TLS (local network)</dd></div>
          <div><dt>Protocol</dt><dd>v{link.protocolVersion ?? 2}</dd></div>
          <div><dt>Trusted device identifier</dt><dd>{link.device ?? 'Not paired'}</dd></div>
          <div><dt>Authority revision</dt><dd>{link.authorityRevision ?? 1}</dd></div>
          <div><dt>Key protection</dt><dd>{link.dpapiProtected ? 'Windows DPAPI sealed' : 'Legacy PEM'}</dd></div>
          <div><dt>Ledger checkpoint</dt><dd className="sp-mono">{numbering?.cursor ?? link.witnessed}</dd></div>
          <div><dt>Authority receipts witnessed</dt><dd>{link.witnessed}</dd></div>
          <div><dt>Active queued requests</dt><dd>{link.pendingToday ?? link.pending}{link.expiredRequests ? ` (${link.expiredRequests} historical)` : ''}</dd></div>
        </dl>
        {(link.conflictCount ?? 0) > 0 && <div className="field-error">
          <strong>Financial conflict ({link.conflictCount}):</strong>
          <ul>{(link.conflicts ?? []).map(c => <li key={c.id}>{c.kind}: {c.detail}</li>)}</ul>
        </div>}
        <p className="quiet-text">If router isolation blocks discovery, connect Windows to the phone hotspot with COUNTER Mobile open.</p>
        <p className="quiet-text">If the phone is lost or records disagree, preserve both ledgers for reviewed recovery. A disconnected phone cannot receive revocation until it reconnects.</p>
        {link.device && link.status !== 'revoked' && <div className="linked-danger">
          <Button kind="outlined" disabled={busy} onClick={() => setConfirm(true)}>Revoke device access</Button>
        </div>}
      </details>
    </>}

    {notice && <p role="status" className="sp-notice">{notice}</p>}
    {(error || pollError || link?.error) && <p role="alert" className="field-error">{error || pollError || link?.error}</p>}

    {confirm && <Dialog title="Revoke device access?" close={() => setConfirm(false)} actions={<>
      <Button kind="text" onClick={() => setConfirm(false)}>Cancel</Button>
      <Button kind="filled" disabled={busy} onClick={() => void run('link-revoke', { confirmed: true })}>Revoke access</Button>
    </>}>
      <p>This stops synchronization and preserves authorization history. A disconnected phone can still hold offline authority. Review both ledgers before replacing it.</p>
    </Dialog>}
  </section>;
}

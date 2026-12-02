import { useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import type { Preview as VisiblePage } from './billing';
import { Button, IconButton } from './material';

export function Preview({ page, loading, changePage, expanded, expand, idPrefix = '', directFit }: {
  page?: VisiblePage; loading: boolean; changePage: (page: number) => void; expanded?: boolean; expand?: () => void;
  idPrefix?: string;
  directFit?: boolean;
}) {
  const [fit, setFit] = useState('page');
  const [zoom, setZoom] = useState(1);
  const viewport = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLElementTagNameMap['md-menu']>(null);
  const show = (mode: string, factor = 1) => {
    setZoom(factor);
    setFit(mode);
    viewport.current?.scrollTo(0, 0);
  };
  const last = (page?.pages ?? 1) - 1;
  const fitMenu = idPrefix + 'fit-menu';
  return <section className={'document-pane' + (expanded ? ' expanded' : '')} aria-label="Invoice preview">
      <div className="preview-tools">
        {directFit ? <><Button onClick={() => show('page')}>Fit page</Button><Button onClick={() => show('width')}>Fit width</Button></> : <>
        <IconButton id={fitMenu} label="Preview fit options" icon="down" popup="menu" onClick={() => menu.current?.show()} />
        <md-menu ref={menu} anchor={fitMenu} positioning="fixed" aria-label="Fit invoice preview">
          <md-menu-item onClick={() => show('page')}><span slot="headline">Fit page</span></md-menu-item>
          <md-menu-item onClick={() => show('width')}><span slot="headline">Fit width</span></md-menu-item>
        </md-menu></>}
        <IconButton label="Zoom out" icon="minus" disabled={zoom <= 0.5} onClick={() => setZoom(v => Math.max(.5, v - .25))} />
        <IconButton label="Zoom in" icon="plus" disabled={zoom >= 3} onClick={() => setZoom(v => Math.min(3, v + .25))} />
        <IconButton label="Reset zoom" icon="reset" onClick={() => show('page')} />
        {expand && <IconButton label={expanded ? 'Exit full-screen preview' : 'Full-screen preview'}
          icon={expanded ? 'collapse' : 'expand'} onClick={expand} />}
      </div>
    <div className={'paper-viewport' + (fit === 'width' ? ' fit-width' : '')} ref={viewport}
      style={{ '--paper-zoom': zoom } as CSSProperties} aria-busy={loading} tabIndex={0} aria-label="Invoice paper">
      <div className="paper-frame">
        {page && <img className="invoice-paper" width={794} height={1123}
          src={'data:image/png;base64,' + page.image} alt={`A4 tax invoice preview, page ${page.page + 1} of ${page.pages}`} />}
        {!page && loading && <md-circular-progress indeterminate aria-label="Loading invoice preview" />}
      </div>
    </div>
    {last > 0 && <div className="preview-navigation" aria-label="Invoice pages">
      <IconButton label="Previous page" icon="left" disabled={!page?.page} onClick={() => changePage((page?.page ?? 0) - 1)} />
      <span aria-live="polite">{(page?.page ?? 0) + 1} / {page?.pages ?? 1}</span>
      <IconButton label="Next page" icon="right" disabled={!page || page.page >= last} onClick={() => changePage((page?.page ?? 0) + 1)} />
    </div>}
  </section>;
}

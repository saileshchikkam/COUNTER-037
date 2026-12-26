import { useRef } from 'react';
import type { Draft, Entry, Invoice, Party, Result, TaxType } from './billing';
import { emptyEntry, isIssued, isProduction, money, taxLabels } from './billing';
import { Button, Field, IconButton, Rate, Select } from './material';
import type { SelectOption } from './material';
import { Suggestion } from './Suggestion';
import type { CatalogCustomer, CatalogProduct } from './Suggestion';

const partyFields: { key: keyof Party; name: string; max: number; type?: 'textarea'; mode?: 'tel' }[] = [
  { key: 'name', name: 'Party name', max: 100 },
  { key: 'mobile', name: 'Party mobile number', max: 22, mode: 'tel' },
  { key: 'gstin', name: 'GSTIN / UIN', max: 15 },
  { key: 'address', name: 'Address', max: 240, type: 'textarea' },
];

export function Editor({ record, proposedNumber, linkedNumberHint, currentBusinessDate, openNumbering, supplierState, states, result, busy, error, addressWarning, update, actions }: {
  record: Invoice; proposedNumber?: string; linkedNumberHint?: string; currentBusinessDate?: string; openNumbering?: () => void; supplierState: string; states: SelectOption[]; result?: Result; busy: boolean; error?: string;
  addressWarning?: string | null;
  update: (patch: Partial<Draft>) => void;
  actions: { findCustomer: () => void; saveCustomer: () => void; findProduct: () => void; saveProduct: () => void;
    chooseCustomer: (value: CatalogCustomer) => void; chooseProduct: (value: CatalogProduct) => void;
    add: () => void; edit: (index: number) => void; remove: (index: number) => void; move: (index: number, by: number) => void;
    duplicate: (index: number) => void; increment: (index: number) => void; clear: () => void };
}) {
  const issued = isIssued(record);
  const recommended = record.supply === (issued ? record.profile.state : supplierState) ? 'intrastate' : 'interstate';
  const taxType = issued ? record.tax_type ?? recommended : recommended;
  const editing = !issued && record.edit_index >= 0;
  const entry = issued ? emptyEntry : { ...emptyEntry, ...record.entry };
  const changeEntry = (patch: Partial<Entry>) => update({ entry: { ...entry, ...patch } });
  const keys = [['quantity','Qty.'], ['unit','Unit'], ['list_price','List Price'], ['price','Price (incl. GST)']] as const;
  const rowMenu = useRef<HTMLElementTagNameMap['md-menu']>(null);
  const selectedRow = useRef(0);
  const menuAction = (action: (row: number) => void) => () => action(selectedRow.current);

  return <div className="editor-pane" id="billing-editor" tabIndex={0} role="region" aria-label="Invoice editor">
    <div className="editor-content">
      <div className="editor-title">
        <h1>{issued ? (isProduction() ? 'Invoice' : 'Test invoice') : 'Invoice editor'}</h1>
        {issued && <span className="issued-number">{record.number}</span>}
        {!issued && record.correction_of && <span className="issued-number">Linked test correction draft</span>}
        {!issued && <div className="editor-jumps">
          {record.items.length > 0 && <Button onClick={() => document.getElementById('added-products')?.scrollIntoView({ block: 'start' })}>
            Review items
          </Button>}
        </div>}
      </div>
      <section aria-labelledby="party-details">
        <div className="section-heading">
          <h2 id="party-details">Party Details</h2>
          {!issued && <div className="section-actions">
            <Button icon="search" onClick={actions.findCustomer} disabled={busy}>Find customer</Button>
            <Button onClick={actions.saveCustomer} disabled={busy}>Save customer</Button>
          </div>}
        </div>
        <div className="party-fields">
          {partyFields.map(({ key, name, max, type, mode }) => <Field key={key}
            id={'party-' + key} label={name}
            className={key === 'address' ? 'party-address' : undefined} rows={key === 'address' ? 3 : undefined}
            error={key === 'address' ? addressWarning ?? undefined : undefined}
            value={record.party[key]} readOnly={issued || busy} max={max} type={type} mode={mode}
            onValue={value => update({ party: { ...record.party, [key]: value } })} />)}
        </div>
      </section>
      <section aria-labelledby="invoice-details">
        <h2 id="invoice-details">Invoice Details</h2>
        <div className="invoice-fields">
          <div className="number-proposal">
            <Field label="Invoice number" readOnly value={issued ? record.number : proposedNumber ?? (linkedNumberHint ? '—' : 'Checking sequence')} />
            {!issued && openNumbering && <IconButton icon="edit" label="Open invoice numbering settings" disabled={busy} onClick={openNumbering} />}
          </div>
          <Field id="invoice-date" label="Dated" type="date" value={record.date} readOnly={issued || busy}
            onValue={date => { if (date) update({ date }); }} />
          <Select id="supply" label="Place of supply" value={record.supply} disabled={issued || busy}
            options={states} onValue={supply => update({ supply, tax_type: undefined })} />
          <Select id="reverse" label="Reverse charge" value={record.reverse ? 'yes' : 'no'} disabled={issued || busy}
            options={[[ 'no', 'No' ], [ 'yes', 'Yes' ]]} onValue={reverse => update({ reverse: reverse === 'yes' })} />
        </div>
        {!issued && <small className="number-hint">{linkedNumberHint ?? 'Invoice number is assigned on finalization.'}</small>}
        {!issued && currentBusinessDate && currentBusinessDate !== record.date && <div className="linked-date-review" role="status">
          <p>This draft is dated {record.date}. Today in Asia/Kolkata is {currentBusinessDate}. Your customer and items will be preserved. Review the updated draft before finalizing.</p>
          <Button kind="outlined" disabled={busy} onClick={()=>update({date: currentBusinessDate})}>Update to today's date</Button>
        </div>}
        {!issued && isProduction() && <label><input type="checkbox" checked={record.transaction === 'ordinary-domestic-goods'}
          disabled={busy} onChange={event => update({ transaction: event.currentTarget.checked ? 'ordinary-domestic-goods' : '' })} />
          Ordinary domestic goods with the applicable place of supply confirmed</label>}
        <fieldset className="rate-options tax-type-options" disabled={issued || busy}>
          <legend>Tax Type</legend>
          <div>{(['intrastate', 'interstate'] as const).map((kind: TaxType) => <label key={kind}
            className={taxType === kind ? 'selected' : ''}>
            <md-radio name="invoice-tax-type" value={kind} checked={taxType === kind || undefined} aria-label={taxLabels[kind]}
              disabled />
            <span>{taxLabels[kind]} ({kind === 'intrastate' ? 'Intrastate' : 'Interstate'})</span>
          </label>)}</div>
          {!issued && <p>Automatically selected from the supplier state and place of supply.</p>}
        </fieldset>
      </section>
      {!issued && <section className="entry-section" aria-labelledby="product-entry">
        <div className="section-heading">
          <h2 id="product-entry">{editing ? 'Edit product' : 'Products'}</h2>
          <div className="section-actions">
            <Button icon="search" onClick={actions.findProduct} disabled={busy}>Find product</Button>
            <Button onClick={actions.saveProduct} disabled={busy}>Save product</Button>
          </div>
        </div>
        <div className="product-fields">
          <Suggestion<CatalogProduct> className="product-description" id="product-description" label="Description of Goods"
            kind="products" field="description" choose={actions.chooseProduct}
            describe={value => [value.description, [value.hsn, value.unit, '₹' + (value.last_price ?? value.price)].join(' · ')]}
            value={entry.description} max={240} readOnly={busy} onValue={description => changeEntry({ description })} />
          <Suggestion<CatalogProduct> id="product-hsn" label="HSN/SAC Code" value={entry.hsn} max={8} mode="numeric" readOnly={busy}
            kind="products" field="hsn" choose={value => changeEntry({ hsn: value.hsn })}
            describe={value => [value.hsn, value.description]}
            error={error?.includes('HSN/SAC') ? error : undefined}
            onValue={hsn => changeEntry({ hsn })} />
          <Rate value={entry.rate} disabled={busy} onValue={rate => { if (rate !== entry.rate) changeEntry({ rate }); }} />
        </div>
        <div className="price-fields">
          {keys.map(([key, label]) => <Field key={key} id={'product-' + key} label={label} value={entry[key]}
            mode={key === 'unit' ? undefined : 'decimal'} max={key === 'unit' ? 12 : 15} readOnly={busy}
            onValue={value => changeEntry({ [key]: value })} />)}
        </div>
        {error && !error.includes('HSN/SAC') && <p className="field-error" role="alert">{error}</p>}
        <div className="entry-actions">
          <Button kind="tonal" onClick={() => changeEntry({ price: entry.list_price })} disabled={busy || !entry.list_price}>
            Use list price
          </Button>
          <div className="entry-commit">
            <Button onClick={actions.clear} disabled={busy}>Clear</Button>
            <Button kind="filled" icon={editing ? 'check' : 'plus'} onClick={actions.add} disabled={busy}>
              {editing ? 'Update product' : 'Add product'}
            </Button>
          </div>
        </div>
      </section>}
      <section aria-labelledby="added-products">
        <div className="section-heading">
          <h2 id="added-products">Added Products</h2>
          <span className="list-count">{record.items.length} {record.items.length === 1 ? 'item' : 'items'}</span>
        </div>
        {record.items.length ? <div className="table-scroll">
          <table>
            <thead><tr><th scope="col">Product</th><th scope="col">GST</th><th scope="col">Qty.</th>
              <th scope="col">Amount</th>{!issued && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>{record.items.map((item, index) =>
              <tr key={index} className={editing && record.edit_index === index ? 'editing' : ''}>
                <td><strong>{item.description}</strong><small>HSN {item.hsn}</small></td>
                <td>{item.rate}%</td><td>{item.quantity} {item.unit}</td><td>{money(result?.lines[index])}</td>
                {!issued && <td><div className="line-actions">
                  <IconButton icon="edit" label={`Edit item ${index + 1}`} onClick={() => actions.edit(index)} disabled={busy} />
                  <IconButton id={`line-options-${index}`} icon="more" label={`More actions for item ${index + 1}`}
                    popup="menu" onClick={() => {
                      selectedRow.current = index;
                      const menu = rowMenu.current!;
                      menu.anchorElement = document.getElementById(`line-options-${index}`);
                      menu.show();
                    }} disabled={busy || editing} />
                  <IconButton icon="trash" label={`Delete item ${index + 1}`} onClick={() => actions.remove(index)} disabled={busy} />
                </div></td>}
              </tr>)}</tbody>
          </table>
        </div> : <p className="empty-items">Added products will appear here.</p>}
        {!issued && <md-menu ref={rowMenu} positioning="fixed" aria-label="Product actions">
          <md-menu-item onClick={menuAction(actions.duplicate)}><span slot="headline">Duplicate</span></md-menu-item>
          <md-menu-item onClick={menuAction(actions.increment)}><span slot="headline">Increase quantity by one</span></md-menu-item>
          <md-menu-item onClick={menuAction(index => actions.move(index, -1))}><span slot="headline">Move up</span></md-menu-item>
          <md-menu-item onClick={menuAction(index => actions.move(index, 1))}><span slot="headline">Move down</span></md-menu-item>
        </md-menu>}
      </section>
      <section aria-labelledby="tax-review">
        <h2 id="tax-review">Tax Summary and Review</h2>
        <div className="table-scroll">
          <table className="tax-review">
            <thead><tr>{['GST %', 'Taxable value', 'CGST', 'SGST', 'IGST', 'Included GST'].map(label =>
              <th scope="col" key={label}>{label}</th>)}</tr></thead>
            <tbody>{result?.groups.map(group => <tr key={group.rate}>
              <th scope="row">{group.rate}%</th>
              {[group.taxable, group.cgst, group.sgst, group.igst, group.tax].map((value, index) =>
                <td key={index}>{value == null ? '' : money(value)}</td>)}
            </tr>)}</tbody>
            {result && <tfoot><tr><th scope="row">Total</th>
              {[result.totals.taxable, result.totals.cgst, result.totals.sgst, result.totals.igst, result.totals.tax]
                .map((value, index) => <td key={index}>{value == null ? '' : money(value)}</td>)}
            </tr></tfoot>}
          </table>
        </div>
      </section>
    </div>
  </div>;
}

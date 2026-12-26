import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {financialYear, monthLabel, readableDate, currency, activeDestination, gstRates} from './presentation.ts';
assert.equal(financialYear(2026), '2026\u201327');
assert.equal(monthLabel('2026-12'), 'Dec 2026');
assert.equal(readableDate('2026-12-24'), '24 Dec 2026');
assert.equal(currency('123456789'), '\u20b912,34,567.89');
assert.equal(currency(-5), '-\u20b90.05');
assert.equal(currency(undefined), '\u2014');
assert.equal(activeDestination('Products', 'Settings'), 'Settings');
assert.equal(activeDestination('Products', 'Billing'), 'Billing');
assert.equal(activeDestination('Invoice', 'Home'), 'Invoices');
assert.equal(activeDestination('Software Updates', 'Home'), 'Settings');
assert.equal(gstRates([{rate:18},{rate:5},{rate:18}]), '5%, 18%');
assert.equal(gstRates([{rate:12}]), '12%');
assert.equal(gstRates([]), '');
const luminance = hex => {
  const components = hex.slice(1).match(/../g).map(x => parseInt(x, 16) / 255);
  const linear = components.map(x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4);
  return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2];
};
const ratio = (a,b) => (Math.max(luminance(a),luminance(b))+.05)/(Math.min(luminance(a),luminance(b))+.05);
const styles = readFileSync(new URL('./precision.ts',import.meta.url),'utf8');
for (const mode of ['light','dark']) {
  const block = styles.match(new RegExp(mode+'\\s*:\\s*\\{([^}]+)\\}'))[1];
  const colors = Object.fromEntries([...block.matchAll(/(\w+): '(#[0-9A-F]{6})'/g)].map(m=>[m[1],m[2]]));
  for (const [a,b,min] of [['primary','canvas',4.5],['primary','surface',4.5],['muted','surface',4.5],['muted','canvas',4.5],['onPrimary','primary',4.5],['outline','surface',3],['outline','canvas',3],['warning','surface',4.5]]) {
    const result=ratio(colors[a],colors[b]);
    assert.ok(result >= min, mode+' '+a+'/'+b+' '+result);
    console.log(mode+' '+a+'/'+b+' '+result.toFixed(2));
  }
}
console.log('PASS: 13 presentation assertions and 16 contrast checks');

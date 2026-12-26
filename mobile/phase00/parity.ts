import { readFileSync } from 'node:fs';

type Item = { quantity: string; price: string; rate: number };
type Group = { rate: number; gross: bigint; taxable: bigint; tax: bigint;
  cgst: bigint | null; sgst: bigint | null; igst: bigint | null };
type Invoice = { ordinal: string; items: Item[]; interstate: boolean; date: string };
const version = 'inclusive-group-v1';

function fixed(raw: string, places: number, max: bigint, positive = false): bigint {
  const value = raw.trim();
  if (!new RegExp('^\\d{1,10}(?:\\.\\d{1,' + places + '})?$').test(value)) {
    throw new Error('Invalid decimal input');
  }
  const [whole, fraction = ''] = value.split('.');
  const scaled = BigInt(whole + fraction.padEnd(places, '0'));
  if (scaled > max * 10n ** BigInt(places) || (positive && scaled === 0n)) {
    throw new Error('Input is outside the versioned limit');
  }
  return scaled;
}

function round(numerator: bigint, divisor: bigint): bigint {
  return (2n * numerator + divisor) / (2n * divisor);
}

const small = 'Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen'.split(' ');
const tens = 'x x Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety'.split(' ');
const scales = [[10_000_000n, 'Crore'], [100_000n, 'Lakh'], [1000n, 'Thousand'], [100n, 'Hundred']] as const;

function words(n: bigint): string {
  if (n < 20n) return small[Number(n)];
  for (const [scale, label] of scales) {
    if (n >= scale) {
      const rest = n % scale;
      return words(n / scale) + ' ' + label + (rest ? ' ' + words(rest) : '');
    }
  }
  return tens[Number(n / 10n)] + (n % 10n ? ' ' + small[Number(n % 10n)] : '');
}

function calculate(invoice: Invoice) {
  const lines = invoice.items.map(item => {
    if (![5, 18].includes(item.rate)) throw new Error('Unsupported GST rate');
    return round(fixed(item.quantity, 3, 999999n, true) * fixed(item.price, 4, 99999999n), 100000n);
  });
  const groups: Group[] = [];
  for (const rate of [5, 18]) {
    const matching = lines.filter((_, i) => invoice.items[i].rate === rate);
    if (!matching.length) continue;
    const gross = matching.reduce((sum, value) => sum + value, 0n);
    const taxable = round(gross * 100n, 100n + BigInt(rate));
    const tax = gross - taxable;
    const cgst = (tax + 1n) / 2n;
    groups.push({rate, gross, taxable, tax, cgst: invoice.interstate ? null : cgst,
      sgst: invoice.interstate ? null : tax - cgst, igst: invoice.interstate ? tax : null});
  }
  const sum = (key: keyof Omit<Group, 'rate'>) => groups.reduce((n, group) => n + (group[key] ?? 0n), 0n);
  const gross = sum('gross');
  const rs = gross / 100n;
  const ps = gross % 100n;
  const amount = words(rs) + (rs === 1n ? ' Rupee' : ' Rupees') +
    (ps ? ' and ' + words(ps) + (ps === 1n ? ' Paisa' : ' Paise') : '') + ' Only';
  const number = invoice.ordinal.padStart(3, '0');
  if (!/^\d{1,16}$/.test(number)) throw new Error('Invalid invoice number');
  const year = Number(invoice.date.slice(0, 4)) - (invoice.date.slice(5, 7) < '04' ? 1 : 0);
  const yearLabel = (n: number) => String(n % 100).padStart(2, '0');
  return {version, lines, groups, totals: {gross, taxable: sum('taxable'), tax: sum('tax'),
    cgst: invoice.interstate ? null : sum('cgst'), sgst: invoice.interstate ? null : sum('sgst'),
    igst: invoice.interstate ? sum('igst') : null}, words: amount,
    number, year: yearLabel(year) + '-' + yearLabel(year + 1)};
}

// Wire paise as decimal strings. BigInt stays internal and no money crosses the bridge as a JS Number.
const input: Invoice[] = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(input.map(calculate), (_, value) =>
  typeof value === 'bigint' ? value.toString() : value));

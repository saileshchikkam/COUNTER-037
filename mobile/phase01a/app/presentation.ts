/** Presentation only; no invoice allocations or monetary arithmetic. */
export const financialYear = (year: number) => String(year) + '\u2013' + String(year + 1).slice(-2);
export const monthLabel = (value: string) => {
  const match = /^(\d{4})-(\d{2})$/.exec(value);
  if (!match) return value;
  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  return (months[Number(match[2])-1] ?? match[2]) + ' ' + match[1];
};
export const readableDate = (value: string) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? String(Number(match[3])) + ' ' + monthLabel(match[1] + '-' + match[2]) : value;
};
export const currency = (paise: string | number | null | undefined) => {
  if (paise == null) return '\u2014';
  const integer = BigInt(paise);
  const sign = integer < 0 ? '-' : '';
  const amount = integer < 0 ? -integer : integer;
  const digits = String(amount / 100n);
  const grouped = digits.length <= 3 ? digits : digits.slice(0,-3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + digits.slice(-3);
  return sign + '\u20b9' + grouped + '.' + String(amount % 100n).padStart(2,'0');
};
export const gstRates = (items: readonly {rate:number}[] = []) => [...new Set(items.map(item=>item.rate))].sort((a,b)=>a-b).map(rate=>rate+'%').join(', ');
export const bottomClearance = (keyboardOpen:boolean, inset:number, navHeight:number, summaryHeight:number) =>
  keyboardOpen ? 16 : Math.max(0,inset)+8+Math.max(0,navHeight)+(summaryHeight>0?summaryHeight+6:0)+12;
export type ConnectionStatus = {
  paired?:boolean; connected?:boolean; standalone?:boolean; setupRequired?:boolean;
  pending?:number; catalogPending?:number; libraryPending?:boolean; conflictCount?:number;
  catalogConflicts?:readonly unknown[]; recoveryRestriction?:boolean; connectionError?:string;
  syncError?:string; networkAvailable?:boolean; lastSync?:string;
};
export const synchronizationState = (state: ConnectionStatus | undefined, refreshing:boolean) => {
  const financialConflict = !!state?.conflictCount;
  const recoveryRestricted = !!state?.recoveryRestriction;
  const catalogReview = !!state?.catalogConflicts?.length;
  const pending = !!(state?.pending || state?.catalogPending || state?.libraryPending);
  const connection = state?.standalone && !state.paired ? 'Standalone'
    : state?.connected ? 'Connected'
    : state?.connectionError ? 'Connection failed'
    : !state?.paired ? 'Connect to desktop' : 'Offline';
  const synchronization = financialConflict ? 'Financial conflict requires review'
    : recoveryRestricted ? 'Recovery review required'
    : state?.syncError ? 'Synchronization interrupted'
    : refreshing ? 'Synchronizing…'
    : catalogReview ? 'Catalog review required'
    : pending ? 'Changes pending'
    : state?.connected ? 'Synchronized' : 'Saved locally';
  const warning = financialConflict || recoveryRestricted || !!state?.connectionError || !!state?.syncError;
  const label = state?.setupRequired ? 'Set up mobile billing'
    : synchronization === 'Synchronized' || synchronization === 'Saved locally' ? connection
    : connection + ' · ' + synchronization;
  return {connection, synchronization, pending, catalogReview, warning, label};
};
export const synchronizationLabel = (state: ConnectionStatus | undefined, refreshing:boolean) =>
  synchronizationState(state, refreshing).label;
export const itemCountLabel = (count: number) => `${count} ${count === 1 ? 'item' : 'items'}`;
export const fiscalYearForDate = (value: string) => {
  const match = /^(\d{4})-(\d{2})-\d{2}$/.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  return Number(match[2]) < 4 ? year - 1 : year;
};
export const draftDateIssue = (draftDate: string, businessDay: string) => {
  if (!draftDate || !businessDay) return '';
  if (draftDate > businessDay) return `Invoice date is after today (${readableDate(businessDay)}).`;
  const draftFy = fiscalYearForDate(draftDate);
  const currentFy = fiscalYearForDate(businessDay);
  if (draftFy !== null && currentFy !== null && draftFy < currentFy) {
    return `Draft belongs to earlier FY ${financialYear(draftFy)}. Update date to ${readableDate(businessDay)} before finalizing.`;
  }
  return '';
};
export const activeDestination = (screen: string, origin: string): string => {
  if (['Invoice','Invoices'].includes(screen)) return 'Invoices';
  if (['Billing','Preview'].includes(screen)) return 'Billing';
  if (['Products','Customers','Product entry','Customer record','Saved drafts'].includes(screen)) return origin;
  if (screen === 'Home') return 'Home';
  return 'Settings';
};

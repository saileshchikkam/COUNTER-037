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
export const synchronizationLabel = (state: {
  paired?:boolean; connected?:boolean; standalone?:boolean; setupRequired?:boolean;
  pending?:number; catalogPending?:number; libraryPending?:boolean; conflictCount?:number;
  catalogConflicts?:readonly unknown[]; reason?:string;
} | undefined, refreshing:boolean) => {
  if (state?.conflictCount || state?.catalogConflicts?.length || state?.reason?.includes('checkpoint')) return 'Synchronization needs attention';
  if (refreshing) return 'Synchronizing…';
  if (state?.setupRequired) return 'Set up mobile billing';
  if (state?.standalone && !state.paired) return state.catalogPending?'Standalone · catalog changes pending':'Standalone · saved on phone';
  if (!state?.paired) return 'Connect to desktop';
  const pending=!!(state.pending||state.catalogPending||state.libraryPending);
  if (!state.connected) return pending?'Offline · changes pending':'Offline · saved locally';
  return pending?'Connected · changes pending':'Connected · synchronized';
};
export const activeDestination = (screen: string, origin: string): string => {
  if (['Invoice','Invoices'].includes(screen)) return 'Invoices';
  if (['Billing','Preview'].includes(screen)) return 'Billing';
  if (['Products','Customers','Product entry','Customer record','Saved drafts'].includes(screen)) return origin;
  if (screen === 'Home') return 'Home';
  return 'Settings';
};

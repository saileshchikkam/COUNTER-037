import React, {useCallback, useEffect, useRef, useState} from 'react';
import {
  AccessibilityInfo, Animated, AppState, BackHandler, DeviceEventEmitter, FlatList, Image, Keyboard, KeyboardAvoidingView, NativeModules, PermissionsAndroid,
  Platform, Pressable, RefreshControl, ScrollView, Share, StatusBar, Text, View, useColorScheme,
} from 'react-native';
import {SafeAreaProvider, SafeAreaView, useSafeAreaInsets} from 'react-native-safe-area-context';
import {mobileStyles, scheme} from './precision';
import states from './states.json';
import {Icon, OutlinedField, Selection} from './Components';
import {currency as money, financialYear, readableDate, monthLabel, activeDestination, gstRates} from './presentation';

type Party = {name?: string; address?: string; gstin?: string; mobile?: string};
type Item = {description: string; hsn: string; quantity: string; unit: string; price: string;
  list_price: string; rate: 5 | 18};
type Draft = {id: string; date: string; supply: string; party: Party; items: Item[]; revision: number};
type Receipt = {id: string; number: string; date: string; year: number; customer: string; grossPaise: string | number;
  draft?: Draft; result?: Preview['result']; documentStatus?: 'ready' | 'cached' | 'pending' | 'retry'};
type Preview = {result: {lines: string[]; totals: Record<string,string | null>;
  groups: Array<Record<string,string | number | null>>}; words: string};
type CatalogItem = Item & {id: string; revision?: string; archived?: boolean; pending?: boolean};
type CatalogParty = Party & {id: string; revision?: string; archived?: boolean; pending?: boolean};
type DownloadedPdf = {id:string;number:string;name:string};
type NumberingConfig = {year: number; revision: number; initial: number; padding: number; pad: boolean;
  use_prefix: boolean; prefix: string; use_year: boolean; separator: string; head: string; reason?: string};
type NumberingSummary = {year: number; label: string; revision: number; config: NumberingConfig; locked: boolean;
  lastIssuedOrdinal: number; lastIssued: string | null; next?: string; nextOrdinal?: number};
type Status = {download?:DownloadedPdf;paired: boolean; connected: boolean; ready: boolean; billing: boolean; reason?: string;
  year: string; day: string; todayCount?: number; todayGross?: string; next?: string; pending?: number; recent?: Receipt[]; draft: Draft;
  appearance: 'light' | 'dark' | 'system'; retiredDraft?: string;
  appVersion?: string; readableCustomerNames?: boolean;
  edition?: 'public' | 'private'; standalone?: boolean; setupRequired?: boolean;
  profileConfigured?: boolean; allowStandaloneProfile?: boolean;
  profile?: Record<string,string>; profileRevision?: number; libraryPending?: boolean;
  numbering?: NumberingSummary;
  authorityHolder?: 'desktop' | 'phone'; authorityLabel?: string; authorityRevision?: number;
  pendingTarget?: '' | 'desktop' | 'phone'; conflictCount?: number;
  archived?: Record<string, 'ready' | 'cached' | 'pending' | 'retry'>; lastSync?: string; catalogPending?: number;
  catalogConflicts?: {op: string; kind: 'products' | 'customers'; id?: string; error: string; value: Item | Party}[]};
type LibraryRow = CatalogItem | CatalogParty | Receipt;
type Page = {rows: LibraryRow[]; more: boolean; years?: number[]; months?: string[]};
type PilotUpdate = {state: string; latest: string; checked: string; notes: string; bytes: number; progress?: number};
type Pilot = {
  systemBars(dark:boolean):void; downloadPermissionNeeded(): Promise<boolean>; notifyLastDownload(): Promise<null>; downloadedPdf(share:boolean):Promise<string>;
  updateConfigured(): Promise<boolean>; pickDate(value:string):Promise<string|null>; pdfThumbnail(id:string):Promise<string|null>;
  updateCheck(access: string, download: boolean): Promise<string>;
  updateProgress(): Promise<number>; updateInstall(): Promise<string>; consumeUpdateIntent(): Promise<boolean>; diagnostics(): Promise<string>;
  status(): Promise<string>;
  page(kind: string, query: string, offset: number, year: number, month: string): Promise<string>;
  catalogRecord(kind: string, id: string): Promise<string>; scanQr(): Promise<string | null>; pair(qr: string): Promise<string>;
  sync(address: string): Promise<string>; syncNow(): Promise<string>; handover(target: string): Promise<string>;
  syncAfterCommit(): Promise<string>; waitForChange(): Promise<boolean>; newBill(): Promise<string>; saveBill(data: string): Promise<null>;
  previewBill(data: string): Promise<string>; issueBill(data: string): Promise<string>;
  catalog(kind: string, raw: string, id: string | null, revision: string | null, archive: string | null): Promise<string>;
  appearance(mode: Status['appearance']): Promise<string>;
  saveNumbering(data: string): Promise<string>;
  activateStandalone(): Promise<string>;
  saveProfile(data: string): Promise<string>;
  setReadableCustomerNames(enabled: boolean): Promise<string>;
  editionId?: string; brandName?: string; editionLabel?: string; qrScheme?: string;
  allowStandaloneProfile?: boolean; appVersion?: string;
  pdf?: (id: string, action: string) => Promise<string>;
};

const pilot = NativeModules.CounterPilot as Pilot;
const editionId = (pilot?.editionId === 'private' ? 'private' : 'public') as 'public' | 'private';
const brand = pilot?.brandName || 'COUNTER-037';
const editionLabel = pilot?.editionLabel || (editionId === 'public' ? 'Public edition' : 'Private edition');
const tabs = ['Home', 'Billing', 'Invoices', 'Settings'] as const;
type Tab = typeof tabs[number];
type Screen = Tab | 'Product entry' | 'Products' | 'Customers' | 'Preview' | 'Desktop Link' | 'About' | 'Invoice' | 'Customer record' | 'Advanced Connection Settings' | 'Business Profile' | 'Invoice Settings' | 'Software Updates' | 'Diagnostic Report';

const emptyItem: Item = {description: '', hsn: '', quantity: '1', unit: 'Nos', list_price: '', price: '', rate: 18};
async function allowNetwork() {
  if (Number(Platform.Version) < 37) return;
  const key = 'android.permission.ACCESS_LOCAL_NETWORK' as Parameters<typeof PermissionsAndroid.request>[0];
  if (await PermissionsAndroid.request(key) !== PermissionsAndroid.RESULTS.GRANTED) {
    throw new Error('Allow local network access to pair or synchronize.');
  }
}

function Workspace() {
  const system = useColorScheme();
  const [status, setStatus] = useState<Status>();
  const dark = status?.appearance === 'dark' || (status?.appearance !== 'light' && system === 'dark');
  const theme = scheme[dark ? 'dark' : 'light'];
  useEffect(()=>{pilot.systemBars(dark);},[dark]);
  const s = mobileStyles(theme);
  const [screen, setScreen] = useState<Screen>('Home');
  const insets=useSafeAreaInsets();
  const history=useRef<Screen[]>([]);
  const [origin,setOrigin]=useState<Tab>('Billing');
  const [reduce,setReduce]=useState(false);
  const [keyboardOpen,setKeyboardOpen]=useState(false);
  const [navHeight,setNavHeight]=useState(72);
  const [thumbnail,setThumbnail]=useState<{data:string;ratio:number;pages:number}>();
  const [configured,setConfigured]=useState<boolean>();
  useEffect(()=>{
    void AccessibilityInfo.isReduceMotionEnabled().then(setReduce);
    const motion=AccessibilityInfo.addEventListener('reduceMotionChanged',setReduce);
    const shown=Keyboard.addListener('keyboardDidShow',()=>setKeyboardOpen(true));
    const hidden=Keyboard.addListener('keyboardDidHide',()=>setKeyboardOpen(false));
    return ()=>{motion.remove();shown.remove();hidden.remove();};
  },[]);
  useEffect(()=>{if(screen==='Software Updates') void pilot.updateConfigured().then(setConfigured).catch(()=>setConfigured(false));},[screen]);
  const [draft, setDraft] = useState<Draft>();
  const [item, setItem] = useState<Item>(emptyItem);
  const [edit, setEdit] = useState<number>();
  const [catalogEdit, setCatalogEdit] = useState<{kind: 'products' | 'customers'; id?: string; revision?: string; archived?: boolean}>();
  const [customerEdit, setCustomerEdit] = useState<Party>({});
  const [preview, setPreview] = useState<Preview>();
  const [selected, setSelected] = useState<Receipt>();
  const [downloaded,setDownloaded]=useState<DownloadedPdf>();
  const [pdfBusy,setPdfBusy]=useState<string>();
  const [search, setSearch] = useState('');
  const [year, setYear] = useState<number>();
  const [month, setMonth] = useState('');
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Page>({rows: [], more: false});
  const [pageLoading, setPageLoading] = useState(false);
  const [pageError,setPageError]=useState(false);
  const [numInitial,setNumInitial]=useState('');
  const [numPadding,setNumPadding]=useState('3');
  const [numPad,setNumPad]=useState(true);
  const [numUsePrefix,setNumUsePrefix]=useState(false);
  const [numPrefix,setNumPrefix]=useState('');
  const [numUseYear,setNumUseYear]=useState(false);
  const [numSep,setNumSep]=useState('-');
  const [numReason,setNumReason]=useState('');
  const [numConfirm,setNumConfirm]=useState(false);
  const [numInitKey,setNumInitKey]=useState('');
  useEffect(()=>{
    const n=status?.numbering;
    if(screen==='Invoice Settings'&&n&&!numInitKey){
      setNumInitial(String(Math.max(n.config.initial,(n.lastIssuedOrdinal??0)+1)));
      setNumPadding(String(n.config.padding));
      setNumPad(n.config.pad);
      setNumUsePrefix(n.config.use_prefix);
      setNumPrefix(n.config.prefix);
      setNumUseYear(n.config.use_year);
      setNumSep(n.config.separator);
      setNumReason('');
      setNumConfirm(false);
      setNumInitKey(`${n.year}:${n.revision}`);
    }
  },[screen,status?.numbering,numInitKey]);
  const [profName,setProfName]=useState('');
  const [profGstin,setProfGstin]=useState('');
  const [profAddress,setProfAddress]=useState('');
  const [profPhone,setProfPhone]=useState('');
  const [profState,setProfState]=useState('37');
  const [profBank,setProfBank]=useState('');
  const [profTerms,setProfTerms]=useState('');
  const [profInitKey,setProfInitKey]=useState('');
  useEffect(()=>{
    const p=status?.profile;
    if(screen==='Business Profile'&&p&&!profInitKey){
      setProfName(p.name??'');
      setProfGstin(p.gstin??'');
      setProfAddress(p.address??'');
      setProfPhone(p.phone??'');
      setProfState(p.state||'37');
      setProfBank(p.bank??'');
      setProfTerms(p.terms??'');
      setProfInitKey(String(status?.profileRevision??0));
    }
  },[screen,status,profInitKey]);
  const [suggestions, setSuggestions] = useState<CatalogItem[]>([]);
  useEffect(() => {
    const term = item.description.trim().length >= 2 ? item.description.trim() : item.hsn.trim();
    if (screen !== 'Product entry' || term.length < 2) {setSuggestions([]); return;}
    let active = true;
    const timer = setTimeout(() => {
      void pilot.page('products',term,0,0,'').then(raw => {
        if (active) setSuggestions((JSON.parse(raw).rows as CatalogItem[]).filter(row => !row.archived).slice(0,4));
      }).catch(() => {if (active) setSuggestions([]);});
    }, 150);
    return () => {active=false; clearTimeout(timer);};
  }, [screen,item.description,item.hsn]);
  const paged = screen === 'Products' || screen === 'Customers' || screen === 'Invoices';
  useEffect(() => {
    if (!paged) return;
    let active = true;
    setPageLoading(true);setPageError(false);
    const timer = setTimeout(() => {
      void pilot.page(screen.toLowerCase(), search, offset, year ?? 0, month).then(raw => {
        if (active) {setPage(JSON.parse(raw) as Page); setPageLoading(false);}
      }).catch(() => {if (active) {setPageLoading(false);setPageError(true);}});
    }, 130);
    return () => { active = false; clearTimeout(timer); };
  }, [paged, screen, search, offset, year, month, status]);
  const [manual, setManual] = useState('');
  const [releaseAccess, setReleaseAccess] = useState('');
  const [pilotUpdate, setPilotUpdate] = useState<PilotUpdate>();
  const [updateBusy, setUpdateBusy] = useState(false);
  const updateFlight=useRef(false);
  const [updateBytes, setUpdateBytes] = useState(0);
  const [diagnostic, setDiagnostic] = useState('');
  useEffect(() => {
    if (!updateBusy) return;
    const timer = setInterval(() => void pilot.updateProgress().then(setUpdateBytes).catch(() => {}), 750);
    return () => clearInterval(timer);
  }, [updateBusy]);
  const [notice, setNotice] = useState('');
  const draftRef=useRef<Draft|undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const refreshFlight=useRef(false);
  const inFlight = useRef<Promise<void> | null>(null);
  const commandPending = useRef(false);
  const paired = useRef(false);
  const subtitle = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    Animated.timing(subtitle, {toValue: 1, duration: reduce?0:260, useNativeDriver: true}).start();
  }, [subtitle,reduce]);

  const update = useCallback(async (operation: () => Promise<string | null>, quiet = false, reset = false) => {
    if (quiet ? inFlight.current !== null : commandPending.current) return;
    if (!quiet) { commandPending.current = true; setBusy(true); setNotice(''); }
    const before = inFlight.current;
    const execution = (async () => {
      if (before) await before;
      try {
        const result = await operation();
        if (!result) return;
        const current = JSON.parse(result) as Status;
        paired.current = current.paired;
        setStatus(current);
        const existing=draftRef.current;
        if(reset||!existing||(current.retiredDraft===existing.id&&current.draft.id!==existing.id)){
          draftRef.current=current.draft; setDraft(current.draft);
        }
      } catch (failure) {
        setNotice(failure instanceof Error ? failure.message : 'The operation could not be completed.');
      }
    })();
    inFlight.current = execution;
    try { await execution; } finally {
      if (inFlight.current === execution) inFlight.current = null;
      if (!quiet) { commandPending.current = false; setBusy(false); }
    }
  }, []);
  useEffect(() => {
    void update(() => pilot.status(), true);
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = () => void update(() => paired.current ? pilot.sync('') : pilot.status(), true);
    const cycle = async () => {
      if (!active) return;
      if (AppState.currentState !== 'active' || !paired.current) {
        timer=setTimeout(cycle,5000);return;
      }
      await update(() => pilot.sync(''),true);
      // Wait on a separate authenticated request. Older desktops retain the short fallback.
      const supported = await pilot.waitForChange().catch(()=>false);
      if (active) timer=setTimeout(cycle,supported?0:5000);
    };
    timer=setTimeout(cycle,1000);
    const subscription=AppState.addEventListener('change',value=>{if(value==='active')refresh();});
    const network=DeviceEventEmitter.addListener('CounterNetworkChanged',()=>{
      if(AppState.currentState==='active')refresh();
    });
    return ()=>{active=false;clearTimeout(timer);subscription.remove();network.remove();};
  }, [update]);

  const refreshAll = async () => {
    if (refreshFlight.current || commandPending.current || keyboardOpen) return;
    refreshFlight.current=true; setRefreshing(true);
    try {
      await update(async()=>{
        if (!paired.current) { const raw=await pilot.status(); setNotice('Refreshed locally'); return raw; }
        try {
          await allowNetwork();
          const raw=await pilot.syncNow();
          const result=JSON.parse(raw) as Status;
          setNotice(result.conflictCount||result.catalogConflicts?.length?'Review synchronization conflicts':result.connected ? (result.pending||result.catalogPending||result.libraryPending?'Updated · Synchronization pending':'Synchronized'):'Refreshed locally · Unable to connect');
          return raw;
        } catch {
          const raw=await pilot.status(); setNotice('Refreshed locally · Unable to connect'); return raw;
        }
      });
    } finally { refreshFlight.current=false; setRefreshing(false); }
  };

  const change = (patch: Partial<Draft>) => {
    const current = draftRef.current ?? draft;
    if (!current) return;
    const next = {...current, ...patch};
    draftRef.current = next;
    setDraft(next);
    void pilot.saveBill(JSON.stringify(next)).catch(() => setNotice('The draft could not be saved.'));
  };
  const checkUpdate = async (download: boolean, quiet=false) => {
    if (updateFlight.current) return;
    updateFlight.current=true;setUpdateBusy(true); setUpdateBytes(0); if(!quiet)setNotice('');
    try {
      const checked=JSON.parse(await pilot.updateCheck(releaseAccess, download)) as PilotUpdate; setPilotUpdate(checked);
      if(checked.state==='available')setNotice('Update available · '+checked.latest);
      if(checked.state==='ready')setNotice('Update downloaded · '+checked.latest);
    }
    catch (failure) { if(!quiet)setNotice(failure instanceof Error ? failure.message : 'The update could not be verified.'); }
    finally { updateFlight.current=false;setUpdateBusy(false); }
  };
  useEffect(()=>{
    if(!configured||!releaseAccess||pilotUpdate?.state!=='current')return;
    const timer=setInterval(()=>{
      if(AppState.currentState==='active'&&!commandPending.current&&['Home','Settings','Software Updates'].includes(screen))void checkUpdate(false,true);
    },15*60*1000);
    return ()=>clearInterval(timer);
  },[configured,releaseAccess,pilotUpdate?.state,screen]);
  const currentDraft = draftRef.current ?? draft;
  const navigate=(next:Screen)=>{Keyboard.dismiss();if(next==='Invoice Settings')setNumInitKey('');if(next==='Business Profile')setProfInitKey('');setScreen(next);setNotice('');setSearch('');setOffset(0);setPage({rows:[],more:false});};
  const show=(next:Screen)=>{
    if(screen===next)return;
    if(screen==='Settings')setOrigin('Settings');
    if(screen==='Billing'||(screen==='Product entry'&&!catalogEdit))setOrigin('Billing');
    history.current.push(screen);navigate(next);
  };
  const goTab=(next:Tab)=>{history.current=[];setOrigin(next);navigate(next);};
  const popScreen=()=>{
    const previous=history.current.pop();
    if(previous){navigate(previous);return true;}
    if(screen==='Home')return false;
    goTab('Home');return true;
  };
  const goBack=()=>{if(keyboardOpen){Keyboard.dismiss();return true;}return popScreen();};
  useEffect(()=>{
    let active=true;
    const openUpdates=()=>void pilot.consumeUpdateIntent().then(open=>{
      if(active&&open){history.current=['Settings'];setOrigin('Settings');navigate('Software Updates');}
    }).catch(()=>{});
    openUpdates();
    const listener=AppState.addEventListener('change',value=>{if(value==='active')openUpdates();});
    return ()=>{active=false;listener.remove();};
  },[]);
  useEffect(()=>{const back=BackHandler.addEventListener('hardwareBackPress',goBack);return ()=>back.remove();},[screen,keyboardOpen]);
  const newBill=()=>{
    if(currentDraft&&(currentDraft.items.length||Object.values(currentDraft.party).some(Boolean))){goTab('Billing');return;}
    void update(async()=>{const result=await pilot.newBill();goTab('Billing');return result;},false,true);
  };
  const openReceipt=(row:Receipt)=>{setSelected(row);history.current=['Invoices'];navigate('Invoice');};
  useEffect(()=>{
    setThumbnail(undefined);
    if(screen!=='Invoice'||!selected)return;
    let active=true;
    void pilot.pdfThumbnail(selected.id).then(raw=>{if(active&&raw)setThumbnail(JSON.parse(raw));}).catch(()=>{});
    return ()=>{active=false;};
  },[screen,selected?.id,status?.archived?.[selected?.id??'']]);

  const action=(label:string,press:()=>void,secondary=false,disabled=false,icon?:string,fill=false)=>
    <Pressable key={label} accessibilityRole="button" accessibilityState={{disabled}} disabled={disabled} onPress={press}
      style={({pressed})=>[s.action,secondary&&s.secondary,disabled&&s.disabled,pressed&&!disabled&&{opacity:.76},fill&&{flex:1}]}>
      {icon&&<Icon name={icon} color={secondary?theme.primary:theme.onPrimary}/>}
      <Text style={[s.actionLabel,secondary&&s.secondaryLabel]}>{label}</Text>
    </Pressable>;
  const field=(label:string,value:string,onChange:(text:string)=>void,
    options:{numeric?:boolean;multiline?:boolean;secure?:boolean;search?:boolean;keyboardType?:'phone-pad'}={})=>
    <OutlinedField key={label} label={label} value={value} onChange={onChange} theme={theme} reduce={reduce} {...options}/>;
  const settingsRow=(label:string,icon:string,press:()=>void,detail?:string)=>
    <Pressable key={label} accessibilityRole="button" onPress={press} style={({pressed})=>[s.settingsRow,pressed&&{opacity:.7}]}>
      <Icon name={icon} color={theme.primary}/><View style={{flex:1,gap:4}}><Text style={s.strong}>{label}</Text>
      {!!detail&&<Text style={s.label}>{detail}</Text>}</View><Icon name="chevron" color={theme.primary}/>
    </Pressable>;
  const sectionTitle=(label:string)=><Text accessibilityRole="header" style={s.sectionHeading}>{label}</Text>;
  const description = (value: string) => <Text style={s.label}>{value}</Text>;
  const section = (children: React.ReactNode) => <View style={s.section}>{children}</View>;
  const title = (label: string) => <Text accessibilityRole="header" style={s.heading}>{label}</Text>;
  const capture = (index?: number) => {
    setCatalogEdit(undefined);
    setEdit(index);
    setItem(index === undefined ? {...emptyItem} : {...currentDraft!.items[index]});
    show('Product entry');
  };
  const editProduct = (row?: CatalogItem, values?: Item) => {
    setCatalogEdit({kind: 'products', id: row?.id, revision: row?.revision, archived: row?.archived});
    setItem(values ?? row ?? {...emptyItem});
    show('Product entry');
  };
  const editCustomer = (row?: CatalogParty, values?: Party) => {
    setCatalogEdit({kind: 'customers', id: row?.id, revision: row?.revision, archived: row?.archived});
    setCustomerEdit(values ?? row ?? {});
    show('Customer record');
  };
  const submitCatalog = (value: Party | Item, archiveValue: boolean | null = null) => {
    if (!catalogEdit) return;
    const {kind, id, revision} = catalogEdit;
    void update(async () => {
      const result = await pilot.catalog(kind, JSON.stringify(value), id ?? null, revision ?? null, archiveValue == null ? null : String(archiveValue));
      popScreen();
      setNotice('Change saved on the phone. Reconnect to synchronize.');
      return result;
    });
  };
  const review = () => void update(async () => {
    if (!currentDraft) return null;
    await pilot.saveBill(JSON.stringify(currentDraft));
    setPreview(JSON.parse(await pilot.previewBill(JSON.stringify(currentDraft))) as Preview);
    show('Preview');
    return null;
  });
  const issue = async () => {
    let committed=false;
    await update(async () => {
    if (!currentDraft) return null;
    const raw = await pilot.issueBill(JSON.stringify(currentDraft));
    const receipt = (JSON.parse(raw) as Status).recent?.find(row => row.id === currentDraft.id);
    if (receipt) {
      const result=JSON.parse(raw) as Status;
      draftRef.current=result.draft;setDraft(result.draft);setItem({...emptyItem});setEdit(undefined);setPreview(undefined);
      openReceipt(receipt);
      committed=true;
    }
    return raw;
  });
    if(committed&&paired.current) void update(()=>pilot.syncAfterCommit(),true);
  };
  const pdf = (row: Receipt, operation: string) => void update(async () => {
    setPdfBusy(operation);
    try {
      if(!pilot.pdf)throw Error('The approved original is pending synchronization.');
      const raw=await pilot.pdf(row.id,operation);
      if(operation==='download'){
        const result=(JSON.parse(raw) as Status).download;
        if(!result)throw Error('Could not verify the downloaded PDF.');
        setDownloaded(result);
        setNotice('PDF downloaded · '+result.name);
        if(await pilot.downloadPermissionNeeded().catch(()=>false)){
          const permission=await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS).catch(()=>null);
          if(permission===PermissionsAndroid.RESULTS.GRANTED)void pilot.notifyLastDownload();
        }
      }
      return raw;
    }finally{setPdfBusy(undefined);}
  });
  const archive = (id: string) => status?.archived?.[id] ?? (selected?.id === id ? selected.documentStatus : status?.recent?.find(row=>row.id===id)?.documentStatus);
  const recentRows = status?.recent ?? [];
  const syncLabel = status?.conflictCount || status?.reason?.includes('checkpoint') || status?.catalogConflicts?.length ? 'Synchronization needs attention'
    : status?.setupRequired ? 'Choose standalone billing or pair Desktop Link'
    : status?.standalone && !status?.paired ? 'Standalone phone billing'
    : !status?.paired ? 'Pair with Desktop Link'
    : busy && screen==='Desktop Link' ? 'Synchronizing / connecting'
    : status.authorityHolder === 'desktop' ? (status.connected ? 'Windows active · Phone companion' : 'Windows holds billing')
    : !status.connected ? 'Offline — saved on phone'
    : status.pending ? 'Invoices awaiting synchronization'
    : (status.catalogPending || status.libraryPending) ? 'Library updates awaiting synchronization' : 'All invoices synced';
  const ratesLabel=(receipt:Receipt)=>gstRates(receipt.draft?.items);
  const receiptRow=(receipt:Receipt)=><Pressable key={receipt.id} style={s.detailRow} accessibilityRole="button" onPress={()=>openReceipt(receipt)}>
    <Icon name="invoices" color={theme.primary}/><View style={{flex:1,gap:4}}>
      <Text style={s.strong}>{receipt.number} · {receipt.customer||'Walk-in customer'}</Text>
      <Text style={s.label}>{readableDate(receipt.date)} · {archive(receipt.id)==='cached'?'Original saved':archive(receipt.id)==='ready'?'Original on desktop':'Original pending'}</Text>
      {!!ratesLabel(receipt)&&<Text style={s.label}>GST {ratesLabel(receipt)}</Text>}<Text style={s.strong}>{money(receipt.grossPaise)}</Text></View><Icon name="chevron" color={theme.primary}/>
  </Pressable>;
  let content: React.ReactNode;
  switch (screen) {
    case 'Home':
      content=<><View style={s.brand}>
        <Image accessible={false} source={{uri:'pilot_mark'}} resizeMode="contain" style={[s.brandMark, editionId === 'public' && {tintColor: undefined}]}/>
        <View style={s.brandText}><Text accessibilityRole="header" style={s.brandTitle}>{brand}</Text>
          <Animated.Text style={[s.label,{opacity:subtitle}]}>GST Billing Studio</Animated.Text></View></View>
        {status?.setupRequired && section(<>
          {sectionTitle('Set up mobile billing')}
          {description('Choose standalone phone billing or link this device with your Windows billing studio.')}
          {action('Use standalone on this phone',()=>void update(async()=>{
            const raw=await pilot.activateStandalone();
            const next=JSON.parse(raw) as Status;
            if(!next.profileConfigured) show('Business Profile');
            return raw;
          }),false,busy)}
          {action(`Pair with ${brand} Windows`,()=>show('Desktop Link'),true,busy)}
        </>)}
        {status?.standalone && !status?.profileConfigured && section(<>
          {sectionTitle('Finish business setup')}
          {description('Add your business name, GSTIN, address, and state before issuing invoices.')}
          {action('Configure Business Profile',()=>show('Business Profile'),false,busy)}
        </>)}
        {section(<>{description("Today's sales")}<Text style={s.heroValue}>{money(status?.todayGross)}</Text>
          <View style={s.row}><View style={s.column}>{description('Issued today')}<Text style={s.value}>{status?.todayCount??'\u2014'}</Text></View>
          <View style={s.column}>{description('Next invoice')}<Text style={s.value}>{status?.next??'\u2014'}</Text></View></View>
          {description('Financial year '+(status?.year?financialYear(Number(String(status.year).slice(0,4))):'\u2014'))}
          {action(currentDraft&&(currentDraft.items.length>0||Object.values(currentDraft.party).some(Boolean))?'Resume invoice':'New Invoice',newBill,false,busy||!status,'plus')}
          {currentDraft&&(currentDraft.items.length>0||Object.values(currentDraft.party).some(Boolean))&&description('Saved draft available')}
          <View style={s.status}><Icon name="sync" color={theme.primary}/><Text style={[s.label,{flex:1}]}>{syncLabel}</Text></View></>)}
        {section(<><View style={s.row}>{sectionTitle('Recent invoices')}{action('View all',()=>goTab('Invoices'),true)}</View>
          {recentRows.length?recentRows.slice(0,4).map(receiptRow):description('No invoices yet.')}</>)}</>;
      break;
    case 'Billing':
      content = currentDraft ? <>
        {title('Billing Studio')}
        {section(<>
          {sectionTitle('Invoice details')}
          {action('Invoice date · '+readableDate(currentDraft.date),()=>void pilot.pickDate(currentDraft.date).then(date=>{if(date)change({date});}).catch(()=>setNotice('Date selection unavailable.')),true,false,'calendar')}
          {description('Invoice number assigned at finalization · ' + (status?.next ? 'Next ' + status.next : 'Authority unavailable'))}
          {sectionTitle('Customer details')}
          {field('Customer name', currentDraft.party.name ?? '', name => change({party: {...currentDraft.party, name}}))}
          {field('Customer GSTIN / UIN', currentDraft.party.gstin ?? '', gstin => change({party: {...currentDraft.party, gstin}}))}
          {field('Customer address', currentDraft.party.address ?? '', address => change({party: {...currentDraft.party, address}}), {multiline: true})}
          {field('Customer mobile', currentDraft.party.mobile ?? '', mobile => change({party: {...currentDraft.party, mobile}}), {keyboardType:'phone-pad'})}
          {action('Find customer', () => show('Customers'), true)}
          <Selection label="Place of supply" value={currentDraft.supply} options={Object.entries(states).map(([value,label])=>({value,label:value+' · '+label}))} onChange={supply=>change({supply})} theme={theme}/>
          {description(currentDraft.supply === (status?.profile?.state ?? '37') ? 'CGST + SGST' : 'IGST')}
        </>)}
        {section(<>{sectionTitle('Products')}
          {currentDraft.items.map((row, index) => <View key={index} style={s.item}>
            <Text style={s.strong}>{row.description}</Text>
            {description(row.quantity + ' ' + row.unit + ' · ' + row.rate + '% GST')}
            <View style={s.row}>
              {action('Edit product ' + (index + 1), () => capture(index), true)}
              {action('Remove ' + (index + 1), () => change({items: currentDraft.items.filter((_, i) => i !== index)}), true)}
            </View>
          </View>)}
          {action('Add product', () => capture())}
        </>)}
        <View style={s.row}>
          {action('Save draft', () => void update(async () => {
            await pilot.saveBill(JSON.stringify(currentDraft));
            setNotice('Draft saved.');
            return null;
          }), true, busy)}
          {action('Preview', review, false, busy || !currentDraft.items.length)}
        </View>
      </> : title('Billing Studio');
      break;
    case 'Product entry':
      content = <>{title('Product entry')}{section(<>
        {field('Description of goods', item.description, description => setItem({...item, description}))}
        {field('HSN / SAC', item.hsn, hsn => setItem({...item, hsn}), {numeric: true})}
        {suggestions.map(row =>
              action(row.description + ' · ' + row.hsn, () => setItem({...row, quantity: item.quantity}), true))}
        {action('Browse products', () => show('Products'), true)}
        {field('Quantity', item.quantity, quantity => setItem({...item, quantity}), {numeric: true})}
        {field('Unit', item.unit, unit => setItem({...item, unit}))}
        {field('List price', item.list_price, list_price => setItem({...item, list_price}), {numeric: true})}
        {field('Selling price including GST', item.price, price => setItem({...item, price}), {numeric: true})}
        {!!item.list_price && action('Use list price as selling price', () => setItem({...item, price: item.list_price}), true)}
        <View style={s.row}>{([5, 18] as const).map(rate =>
          action(rate + '% GST', () => setItem({...item, rate}), item.rate !== rate))}</View>
        {catalogEdit ? <>
          {action('Save product', () => submitCatalog(item), false, busy || !status?.billing || !item.description.trim() || !item.hsn || !item.price)}
          {!!catalogEdit.id && action(catalogEdit.archived ? 'Reactivate product' : 'Archive product',
            () => submitCatalog(item, !catalogEdit.archived), true, busy || !status?.billing)}
        </> : action(edit === undefined ? 'Add to invoice' : 'Update product', () => {
          const items = [...(currentDraft?.items ?? [])];
          if (edit === undefined) items.push(item); else items[edit] = item;
          change({items}); goTab('Billing');
        }, false, !item.description.trim() || !item.hsn || !item.price)}
      </>)}</>;
      break;
    case 'Products':
    case 'Customers': {
      const product = screen === 'Products';
      content = <>{title(screen)}{description('Changes synchronize with the desktop')}
        {action(product ? 'New product' : 'New customer', () => product ? editProduct() : editCustomer(), false, !status?.billing)}
        {field(product ? 'Search description or HSN' : 'Search customer', search, value => {setSearch(value); setOffset(0);},{search:true})}
      </>;
      break;
    }
    case 'Customer record':
      content = <>{title('Customer record')}{section(<>
        {field('Customer name', customerEdit.name ?? '', name => setCustomerEdit({...customerEdit, name}))}
        {field('Customer GSTIN / UIN', customerEdit.gstin ?? '', gstin => setCustomerEdit({...customerEdit, gstin}))}
        {field('Customer mobile', customerEdit.mobile ?? '', mobile => setCustomerEdit({...customerEdit, mobile}))}
        {field('Customer address', customerEdit.address ?? '', address => setCustomerEdit({...customerEdit, address}), {multiline: true})}
        {action('Save customer', () => submitCatalog(customerEdit), false, busy || !status?.billing || !customerEdit.name?.trim())}
        {!!catalogEdit?.id && action(catalogEdit.archived ? 'Reactivate customer' : 'Archive customer',
          () => submitCatalog(customerEdit, !catalogEdit.archived), true, busy || !status?.billing)}
      </>)}</>;
      break;
    case 'Preview':
      content = <>{title('Invoice preview')}{section(<>
        {description('Draft · ' + currentDraft?.date)}
        <Text style={s.strong}>{currentDraft?.party.name || 'Walk-in customer'}</Text>
        {currentDraft?.items.map((row, index) => <View key={index} style={[s.item, s.row]}>
          <Text style={s.body}>{row.description} · {row.quantity}</Text><Text style={s.body}>{money(preview?.result.lines[index])}</Text>
        </View>)}
        {preview?.result.groups.map(group => <View key={group.rate} style={s.item}>
          <Text style={s.body}>{group.rate}% GST</Text>
          {description('Taxable ' + money(group.taxable) + ' · Tax ' + money(group.tax))}
        </View>)}
        {(['taxable', 'cgst', 'sgst', 'igst', 'gross'] as const).filter(key => preview?.result.totals[key] != null).map(key =>
          <View key={key} style={s.row}><Text style={s.body}>{{taxable: 'Taxable amount', cgst: 'CGST', sgst: 'SGST', igst: 'IGST', gross: 'Grand total'}[key]}</Text>
            <Text style={s.strong}>{money(preview?.result.totals[key])}</Text></View>)}
        {description(preview?.words ?? '')}
      </>)}
      {description('Development invoice · not for business use')}
      {action('Finalize invoice', issue, false, busy || !status?.ready)}
      {!status?.ready && description(status?.reason ?? 'The phone authority is unavailable.')}
      {action('Back to Billing', () => goTab('Billing'), true)}
      </>;
      break;
    case 'Invoices':
      content=<>{title('Invoice Book')}{field('Search invoices',search,value=>{setSearch(value);setOffset(0);},{search:true})}
        <View style={s.row}>
          <Selection label="Financial year" value={String(year??'')} options={[{value:'',label:'All years'},...(page.years??[]).map(value=>({value:String(value),label:financialYear(value)}))]} onChange={value=>{setYear(value?Number(value):undefined);setMonth('');setOffset(0);}} theme={theme}/>
          <Selection label="Month" value={month} options={[{value:'',label:'All months'},...(page.months??[]).map(value=>({value,label:monthLabel(value)}))]} onChange={value=>{setMonth(value);setOffset(0);}} theme={theme}/>
        </View></>;
      break;
    case 'Invoice':
      content=selected?<>{title('Invoice '+selected.number)}{section(<>
        {description(readableDate(selected.date))}<Text style={s.strong}>{selected.customer||'Walk-in customer'}</Text>
        {description('Grand total')}<Text style={s.heroValue}>{money(selected.grossPaise)}</Text>
        {!!ratesLabel(selected)&&description('GST '+ratesLabel(selected))}
        {description(archive(selected.id)==='cached'?'Original PDF saved on this phone.':archive(selected.id)==='ready'?'Original PDF available from desktop.':archive(selected.id)==='retry'?'Original PDF is pending. Open PDF to retry.':'Original PDF pending. Reconnect to Desktop Link.')}
      </>)}
        {action('New invoice',newBill,false,busy,'plus')}
        {([['Open','Download'],['Share','Print']] as const).map(labels=><View key={labels[0]} style={[s.row,{alignItems:'stretch'}]}>{labels.map(value=>
          <View key={value} style={{flex:1,minWidth:130}}>{action(value+' PDF',()=>pdf(selected,value.toLowerCase()),value!=='Open',busy||!['ready','cached','retry'].includes(archive(selected.id)??'')||(archive(selected.id)==='ready'&&!status?.connected),value==='Open'?'invoices':value.toLowerCase(),true)}</View>)}</View>)}
        {pdfBusy==='download'&&<Text accessibilityLiveRegion="polite" style={s.label}>Downloading and verifying original PDF…</Text>}
        {downloaded?.id===selected.id&&section(<>
          <Text accessibilityLiveRegion="polite" style={s.strong}>Invoice {downloaded.number} downloaded.</Text>
          {description(downloaded.name+' · Downloads / COUNTER')}
          <View style={s.row}>{action('Open downloaded PDF',()=>void update(()=>pilot.downloadedPdf(false)),true,busy)}
          {action('Share download',()=>void update(()=>pilot.downloadedPdf(true)),true,busy)}</View>
        </>)}
        {section(<>{sectionTitle('Original invoice')}
          {thumbnail?<Pressable accessibilityRole="button" accessibilityLabel="Open original PDF preview" onPress={()=>pdf(selected,'open')}>
            <Image source={{uri:'data:image/png;base64,'+thumbnail.data}} resizeMode="contain" style={{width:'100%',aspectRatio:thumbnail.ratio,backgroundColor:'#FFFFFF'}}/>
            {description(thumbnail.pages>1?'First page · '+thumbnail.pages+' pages':'Tap to view original PDF')}</Pressable>:description('Original preview unavailable until the verified PDF is accessible.')}
        </>)}
        {action('Back to Invoice Book',()=>goTab('Invoices'),true)}</>:title('Invoice Book');
      break;
    case 'Settings':
      content=<>{title('Settings')}
        {section(<>{sectionTitle('Appearance')}<View style={s.row}>
          {(['light','dark','system'] as const).map(mode=>action(mode[0].toUpperCase()+mode.slice(1),()=>void update(()=>pilot.appearance(mode)),status?.appearance!==mode,busy))}
        </View></>)}
        {section(<>{sectionTitle('Business tools')}
          {settingsRow('Business Profile','user',()=>show('Business Profile'),status?.allowStandaloneProfile&&!status?.paired?(status?.profileConfigured?'Editable · standalone profile':'Setup required'):'Read only · managed on Windows')}
          {settingsRow('Invoice Settings','file',()=>show('Invoice Settings'),status?.numbering?.next?`Next ${status.numbering.next} · FY ${status.numbering.label}`:'Numbering & format')}
          {settingsRow('Products','box',()=>show('Products'))}{settingsRow('Customers','user',()=>show('Customers'))}</>)}
        {section(<>{sectionTitle('Connection and support')}
          {settingsRow('Desktop Link','desktop',()=>show('Desktop Link'),syncLabel)}
          {settingsRow('Software Updates','download',()=>show('Software Updates'))}
          {settingsRow('Diagnostic Report','info',()=>show('Diagnostic Report'))}{settingsRow('About','info',()=>show('About'))}</>)}</>;
      break;
    case 'Business Profile':
      content=<>{title('Business Profile')}{(status?.allowStandaloneProfile&&!status?.paired)?section(<>
        {description('Development profile · production billing requires approval.')}
        {field('Business name',profName,setProfName)}
        {field('Business GSTIN',profGstin,setProfGstin)}
        {field('Address',profAddress,setProfAddress,{multiline:true})}
        {field('Contact phone',profPhone,setProfPhone,{keyboardType:'phone-pad'})}
        <Selection label="Supplier state" value={profState} options={Object.entries(states).map(([value,label])=>({value,label:value+' · '+label}))} onChange={setProfState} theme={theme}/>
        {field('Bank details',profBank,setProfBank,{multiline:true})}
        {field('Terms and conditions',profTerms,setProfTerms,{multiline:true})}
        {action('Save business profile',()=>void update(async()=>{
          if(profInitKey!==String(status?.profileRevision??0))throw Error('The business profile changed. Reopen Settings and review before saving.');
          const saved=await pilot.saveProfile(JSON.stringify({
            name:profName.trim(),gstin:profGstin.trim().toUpperCase(),address:profAddress.trim(),
            phone:profPhone.trim(),state:profState,series:'TST',bank:profBank.trim(),terms:profTerms.trim(),
          }));
          setProfInitKey('');
          setNotice('Business profile saved.');
          return saved;
        }),false,busy||!profName.trim()||!profGstin.trim()||!profAddress.trim())}
      </>):section(<>{description(status?.paired?'Managed on the paired Windows application':'Configure business profile after setup')}
        <Text style={s.strong}>{status?.profile?.name||(status?.profileConfigured===false?'Business profile not configured yet':'Waiting for profile synchronization')}</Text>
        {['gstin','address','state','phone','bank','terms'].map(key=>status?.profile?.[key]?
          <View key={key}>{description(({gstin:'GSTIN',address:'Address',state:'State',phone:'Contact',bank:'Bank details',terms:'Invoice terms'} as Record<string,string>)[key])}
          <Text style={s.body}>{key==='state'?(states as Record<string,string>)[status.profile[key]]??status.profile[key]:status.profile[key]}</Text></View>:null)}
</>)}</>;
      break;
    case 'Invoice Settings': {
      const n=status?.numbering;
      const locked=!!n?.locked;
      const desktopActive = status?.authorityHolder === 'desktop';
      const fyShort=n?`${String(n.year).slice(-2)}-${String(n.year+1).slice(-2)}`:'';
      const headParts=[numUsePrefix?numPrefix.trim().toUpperCase():'',numUseYear?fyShort:''].filter(Boolean);
      const head=headParts.length?headParts.join(numSep)+numSep:'';
      const floor=Math.max(1,(n?.lastIssuedOrdinal??0)+1);
      const validInit=/^[0-9]{1,16}$/.test(numInitial.trim())&&Number(numInitial.trim())>0;
      const start=validInit?Math.max(Number(numInitial.trim()),floor):floor;
      const width=numPad?Math.min(6,Math.max(1,Number(numPadding)||3)):1;
      const previewSeq=Array.from({length:5},(_,i)=>head+String(start+i).padStart(width,'0')).filter(v=>/^[A-Z0-9/-]{1,16}$/.test(v));
      content=<>{title('Invoice Settings')}
        {section(<>
          {description(n?.next?'Verified next invoice':'Next invoice')}
          <Text style={s.value}>{n?.next??status?.next??'Awaiting verification'}</Text>
          {description(`Financial year ${n?.label??status?.year??'\u2014'}`)}
          {description(`Active billing device: ${status?.authorityLabel??'Windows'}`)}
          {description(`Last issued: ${n?.lastIssued??'None'}`)}

        </>)}
        {section(<>
          {sectionTitle('Numbering preferences')}
          {desktopActive && description('Windows holds active billing authority. Edit numbering on Windows or continue billing on this phone first.')}
          {field(locked?'Next eligible number':'Starting number',numInitial,setNumInitial,{numeric:true})}
          {description(`Minimum digit width: ${numPad?numPadding:'None (1, 2, 3)'}`)}
          {!locked&&!desktopActive&&<View style={s.row}>{(['2','3','4','5'] as const).map(w=>action(`${w} digits`,()=>{setNumPad(true);setNumPadding(w);},!(numPad&&numPadding===w),busy))}</View>}
          {!locked&&!desktopActive&&<View style={s.row}>
            {action(numUsePrefix?'Hide prefix':'Add prefix',()=>setNumUsePrefix(v=>!v),!numUsePrefix,busy)}
            {action(numUseYear?'Hide FY':'Include FY',()=>setNumUseYear(v=>!v),!numUseYear,busy)}
          </View>}
          {!locked&&!desktopActive&&numUsePrefix&&field('Business prefix',numPrefix,setNumPrefix)}
          {!locked&&!desktopActive&&(numUsePrefix||numUseYear)&&<View style={s.row}>{([['-','Hyphen'],['/','Slash'],['','None']] as const).map(([v,lbl])=>action(lbl,()=>setNumSep(v),numSep!==v,busy))}</View>}
          {locked&&description('Prefix, year text, and digit width are locked for active financial years.')}
          {locked&&!desktopActive&&field('Reconciliation reason (if skipping forward)',numReason,setNumReason,{multiline:true})}
          {description(`Upcoming sequence: ${previewSeq.join(' · ')||'Check number and format'}`)}
          {!desktopActive && (!numConfirm
            ? action('Review and save',()=>setNumConfirm(true),false,busy||!n||!validInit||!previewSeq.length)
            : <>{description(`Confirm next ${previewSeq[0]} for FY ${n!.label}?`)}
                <View style={s.row}>
                  {action('Cancel',()=>setNumConfirm(false),true,busy)}
                  {action('Confirm and save',()=>void update(async()=>{
                    if(numInitKey!==`${n!.year}:${n!.revision}`)throw Error('Numbering changed. Reopen Invoice Settings and review the current sequence.');
                    const saved=await pilot.saveNumbering(JSON.stringify({
                      year:n!.year,revision:Number(numInitKey.split(':')[1]),initial:numInitial.trim(),
                      padding:Number(numPadding)||3,pad:numPad,use_prefix:numUsePrefix,
                      prefix:numPrefix.trim(),use_year:numUseYear,separator:numSep,
                      reason:numReason.trim(),confirmed:true,
                    }));
                    setNumConfirm(false);setNumInitKey('');setNotice('Invoice numbering updated.');
                    return saved;
                  }),false,busy)}
                </View></>)}
        </>)}
        {section(<>
          {sectionTitle('Include customer name in PDF filenames')}
          {status?.allowStandaloneProfile&&(!status?.paired||status?.authorityHolder==='phone')?<View style={s.row}>
            {action('On',()=>void update(()=>pilot.setReadableCustomerNames(true)),status?.readableCustomerNames===false,busy)}
            {action('Off',()=>void update(()=>pilot.setReadableCustomerNames(false)),status?.readableCustomerNames!==false,busy)}
          </View>:description(status?.readableCustomerNames!==false?'On':'Off')}
        </>)}</>;
      break;
    }
    case 'Desktop Link':
      content=<>{title('Desktop Link')}{section(<>
        <View style={{paddingVertical:24,flexDirection:'row',alignItems:'center',justifyContent:'center',gap:24}}>
          <Icon name="phone" size={48} color={theme.primary}/><Icon name="sync" size={32} color={theme.primary}/><Icon name="desktop" size={48} color={theme.primary}/></View>
        <Text style={s.value}>{status?.connected?'Connected':status?.paired?'Disconnected':'Pair desktop'}</Text>{description(syncLabel)}
        {status?.lastSync&&description('Last synchronization '+status.lastSync)}
        {status?.paired&&description(`Active billing device: ${status.authorityLabel??'Windows'}`)}
        {status?.paired&&description(status.ready?'Phone offline billing active':'Windows primary billing · Drafts available on phone')}
        {!!status?.reason&&description(status.reason)}
        {!!status?.conflictCount&&<Text style={s.warning}>Financial conflict detected ({status.conflictCount}). Open Diagnostics and review before issuing.</Text>}
        {status?.paired&&action('Synchronize now',()=>void update(async()=>{await allowNetwork();return pilot.syncNow();}),false,busy,'sync')}
        {status?.paired&&status.authorityHolder==='desktop'&&action('Continue billing on Phone',()=>void update(async()=>{await allowNetwork();return pilot.handover('phone');}),true,busy||!status.connected)}
        {status?.paired&&status.authorityHolder==='phone'&&action('Return billing to Windows',()=>void update(async()=>{await allowNetwork();return pilot.handover('desktop');}),true,busy||!status.connected)}
        {action('Scan desktop QR',()=>void update(async()=>{await allowNetwork();const payload=await pilot.scanQr();return payload?pilot.pair(payload):null;}),!!status?.paired,busy)}
        {settingsRow('Advanced Connection Settings','settings',()=>show('Advanced Connection Settings'))}
      </>)}</>;
      break;
    case 'Advanced Connection Settings':
      content=<>{title('Advanced Connection Settings')}{section(<>
        {description('Use the current address displayed in Windows Desktop Link.')}
        {field(status?.paired?'Desktop address and port':'Desktop pairing code',manual,setManual,{secure:!status?.paired})}
        {action(status?.paired?'Connect using address':'Pair manually',()=>void update(async()=>{
          await allowNetwork();const result=status?.paired?await pilot.sync(manual.trim()):await pilot.pair(manual.trim());setManual('');return result;
        }),false,busy||!manual.trim())}
        {(status?.catalogConflicts ?? []).map(change => <View key={change.op} style={s.item}>
          <Text style={s.warning}>{change.error}</Text>
          {action('Review ' + ((change.value as Item).description ?? (change.value as Party).name ?? 'library draft'), () => {
            void (async () => {
              try {
                const current = change.id ? JSON.parse(await pilot.catalogRecord(change.kind, change.id)) : undefined;
                if (change.kind === 'products') editProduct(current ?? undefined, change.value as Item);
                else editCustomer(current ?? undefined, change.value as Party);
              } catch {setNotice('Could not load the current library record.');}
            })();
          }, true)}
        </View>)}
        {description('If issuance is locked after a restart, reconnect to the enrolled desktop to verify the latest checkpoint.')}
      </>)}</>;
      break;
    case 'Software Updates': {
      const appVersion = status?.appVersion || pilot?.appVersion || '0.6.2-dev';
      content=<>{title('Software Updates')}{section(<>
        {description('Current version')}<Text style={s.value}>{appVersion}</Text>
        {description('Last successful check: '+(pilotUpdate?.checked||'Not checked'))}
        {configured===undefined?description('Checking local update configuration…'):!configured?description(`${editionId==='public'?'Public':'Private'} update service is not configured. Local signed updates remain available.`):field(`${editionId==='public'?'Public':'Private'} release access`,releaseAccess,setReleaseAccess,{secure:true})}
        {action('Check for Updates',()=>configured?void checkUpdate(false):setNotice('The update service is not configured.'),false,updateBusy||configured===undefined)}
        {pilotUpdate&&<>{description(({current:'Up to date',available:'Update available',ready:'Ready to install',error:'Unable to check'} as Record<string,string>)[pilotUpdate.state]??pilotUpdate.state)}{description(pilotUpdate.latest)}{description(pilotUpdate.notes)}
          {pilotUpdate.bytes>0&&description(Math.round(pilotUpdate.bytes/1024)+' KB')}
          {updateBusy&&description('Downloaded '+Math.round(updateBytes/1024)+' KB')}
          {configured&&action('Download update',()=>void checkUpdate(true),true,updateBusy||pilotUpdate.state!=='available')}
          {configured&&action('Install update',()=>void update(()=>pilot.updateInstall()),true,updateBusy||pilotUpdate.state!=='ready')}</>}
      </>)}</>;
      break;
    }
    case 'Diagnostic Report':
      content=<>{title('Diagnostic Report')}{section(<>{description('Review the locally generated diagnostic report before sharing.')}
        {action('Generate report',()=>void pilot.diagnostics().then(setDiagnostic).catch(()=>setNotice('Could not generate report.')))}
        {!!diagnostic&&<><Text selectable style={s.body}>{diagnostic}</Text>{action('Share report',()=>void Share.share({message:diagnostic}),true,false,'share')}</>}
      </>)}</>;
      break;
    case 'About': {
      const appVersion = status?.appVersion || pilot?.appVersion || '0.6.2-dev';
      content=<>{title('About')}{section(<><Image accessible={false} source={{uri:'pilot_mark'}} style={[s.brandMark, editionId === 'public' && {tintColor: undefined}]} resizeMode="contain"/>
        <Text style={s.strong}>{brand}</Text>{description(`GST Billing Studio · ${editionLabel}`)}{description(`${appVersion} · Local-first · GST Invoice v1.2`)}{description('Every bill. Every detail.')}{description('Complex engineering. Simple billing.')}{description('Soft Precision · Development edition')}</>)}</>;
      break;
    }
  }

  const renderLibraryRow = (row: LibraryRow, index: number) => {
    if (screen === 'Invoices') {
      const invoice = row as Receipt;
      const previous = page.rows[index - 1] as Receipt | undefined;
      return <View>{previous?.date !== invoice.date && <Text style={s.sectionHeading}>{readableDate(invoice.date)}</Text>}{receiptRow(invoice)}</View>;
    }
    if (screen === 'Products') {
      const product = row as CatalogItem;
      return <View style={s.item}><Text style={s.strong}>{product.description} · {product.hsn}</Text>
        {product.archived && description('Archived')}{product.pending && description('Saved on phone · awaiting synchronization')}
        <View style={s.row}>
          {origin==='Billing' && !product.archived && action('Use product', () => {
            setCatalogEdit(undefined); setItem({...product, quantity:item.quantity}); popScreen();
          }, true)}
          {action('Edit product', () => editProduct(product), true, !status?.billing || !!product.pending)}
        </View></View>;
    }
    const customer = row as CatalogParty;
    return <View style={s.item}><Text style={s.strong}>{customer.name || 'Customer'}</Text>
      {customer.archived && description('Archived')}{customer.pending && description('Saved on phone · awaiting synchronization')}
      <View style={s.row}>
        {origin==='Billing' && !customer.archived && action('Use customer', () => {
          change({party:{name:customer.name,address:customer.address,gstin:customer.gstin,mobile:customer.mobile}}); goTab('Billing');
        }, true)}
        {action('Edit customer', () => editCustomer(customer), true, !status?.billing || !!customer.pending)}
      </View></View>;
  };
  const pager = <View style={s.row}>
    {action('Previous', () => setOffset(Math.max(0, offset-25)), true, offset===0 || pageLoading)}
    {description('Page ' + (Math.floor(offset/25)+1))}
    {action('Next', () => setOffset(offset+25), true, !page.more || pageLoading)}
  </View>;

  const destination=activeDestination(screen,origin);
  const compactNavigation=insets.bottom>=24;
  const bottomGap=compactNavigation?2:8;
  const bodyStyle=[s.screen,{paddingBottom:keyboardOpen?24:navHeight+insets.bottom+bottomGap+12}];
  const nested=!tabs.includes(screen as Tab);
  const canRefresh=!keyboardOpen&&['Home','Invoices','Products','Customers','Settings','Desktop Link'].includes(screen);
  const refreshControl=canRefresh?<RefreshControl refreshing={refreshing} onRefresh={()=>void refreshAll()} colors={[theme.primary]} progressBackgroundColor={theme.surface}/>:undefined;
  if(!status)return <SafeAreaView style={s.safe}><StatusBar barStyle={dark?'light-content':'dark-content'}/>
    <View style={s.startup}><Image accessible={false} source={{uri:'pilot_mark'}} resizeMode="contain" style={[s.startupMark, editionId === 'public' && {tintColor: undefined}]}/>
      <Text style={[s.brandTitle,{textAlign:'center'}]}>{brand}</Text>
      <Animated.Text style={[s.label,{opacity:subtitle}]}>GST Billing Studio</Animated.Text>
      <View style={{height:3,width:180,backgroundColor:theme.outline}}><Animated.View style={{height:3,width:180,backgroundColor:theme.primary,opacity:subtitle}}/></View>
      {!!notice&&<>{description(notice)}{action('Retry',()=>void update(()=>pilot.status()))}</>}</View></SafeAreaView>;
  return <SafeAreaView style={s.safe} edges={['top','left','right']}>
    <StatusBar barStyle={dark?'light-content':'dark-content'}/>
    {nested&&<Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={goBack} style={{height:48,width:64,paddingLeft:16,justifyContent:'center'}}><Icon name="back" color={theme.primary}/></Pressable>}
    <KeyboardAvoidingView style={{flex:1}} behavior={Platform.OS==='ios'?'padding':undefined}>
      {paged?<FlatList key={screen} data={page.rows} keyExtractor={row=>row.id} renderItem={({item:row,index})=>renderLibraryRow(row,index)}
        contentContainerStyle={bodyStyle} refreshControl={refreshControl} keyboardShouldPersistTaps="handled" ListHeaderComponent={<View style={{gap:16}}>{content}</View>}
        ListEmptyComponent={description(pageLoading?'Loading…':pageError?'Could not load records. Reopen this screen to retry.':'No matching records.')}
        ListFooterComponent={<View style={{gap:16}}>{pager}{!!notice&&<Text style={s.warning} accessibilityLiveRegion="polite">{notice}</Text>}</View>}
        initialNumToRender={8} windowSize={5}/>
      :<ScrollView contentContainerStyle={bodyStyle} refreshControl={refreshControl} keyboardShouldPersistTaps="handled">{content}{!!notice&&<Text style={s.warning} accessibilityLiveRegion="polite">{notice}</Text>}</ScrollView>}
    </KeyboardAvoidingView>
    {insets.bottom>0&&<View pointerEvents="none" style={{position:'absolute',left:0,right:0,bottom:0,height:insets.bottom,backgroundColor:theme.canvas}}/>}
    {!keyboardOpen&&<View style={[s.navigation,compactNavigation&&{padding:3},{bottom:insets.bottom+bottomGap}]} accessibilityRole="tablist" onLayout={e=>setNavHeight(e.nativeEvent.layout.height)}>
      {tabs.map(tab=><Pressable key={tab} accessibilityRole="tab" accessibilityState={{selected:destination===tab}} onPress={()=>goTab(tab)} style={[s.navButton,compactNavigation&&{minHeight:48,paddingVertical:3,gap:2},destination===tab&&s.navActive]}>
        <Icon name={tab.toLowerCase()} color={theme.primary}/><Text style={[s.navLabel,destination===tab&&s.navSelected]}>{tab}</Text></Pressable>)}
    </View>}
  </SafeAreaView>;
}

export default function App() {
  return <SafeAreaProvider><Workspace /></SafeAreaProvider>;
}

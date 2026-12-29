import React, {useCallback, useEffect, useRef, useState} from 'react';
import {
  AccessibilityInfo, Animated, AppState, BackHandler, DeviceEventEmitter, FlatList, Image, Keyboard, KeyboardAvoidingView, Modal, NativeModules, PermissionsAndroid,
  Platform, Pressable, RefreshControl, ScrollView, Share, StatusBar, StyleSheet, Text, View, useColorScheme,
} from 'react-native';
import {SafeAreaProvider, SafeAreaView, useSafeAreaInsets} from 'react-native-safe-area-context';
import {mobileStyles, scheme} from './precision';
import states from './states.json';
import {Icon, NavTab, OutlinedField, Selection} from './Components';
import {currency as money, financialYear, readableDate, monthLabel, activeDestination, gstRates, bottomClearance, synchronizationState, itemCountLabel, draftDateIssue} from './presentation';

type Party = {name?: string; address?: string; gstin?: string; mobile?: string};
type Item = {description: string; hsn: string; quantity: string; unit: string; price: string;
  list_price: string; rate: 5 | 18};
type Draft = {id: string; date: string; supply: string; party: Party; items: Item[]; revision: number; transaction?: 'ordinary-domestic-goods'};
type Receipt = {id: string; number: string; date: string; year: number; customer: string; grossPaise: string | number;
  draft?: Draft; result?: Preview['result']; documentStatus?: 'ready' | 'cached' | 'pending' | 'retry'};
type Preview = {result: {lines: string[]; totals: Record<string,string | null>;
  groups: Array<Record<string,string | number | null>>}; words: string};
type CatalogItem = Item & {id: string; revision?: string; archived?: boolean; pending?: boolean};
type CatalogParty = Party & {id: string; revision?: string; archived?: boolean; pending?: boolean};
type SavedDraft = {id:string;date:string;customer:string;itemCount:number};
type CatalogConflict = {op:string;kind:'products'|'customers';id?:string;error:string;value:Item|Party;archive?:boolean;resolutionPending?:boolean};
type DownloadedPdf = {id:string;number:string;name:string};
type NumberingConfig = {year: number; revision: number; initial: number; padding: number; pad: boolean;
  use_prefix: boolean; prefix: string; use_year: boolean; separator: string; head: string; reason?: string};
type NumberingSummary = {year: number; label: string; revision: number; config: NumberingConfig; locked: boolean;
  lastIssuedOrdinal: number; lastIssued: string | null; next?: string; nextOrdinal?: number};
type Status = {download?:DownloadedPdf;paired: boolean; connected: boolean; ready: boolean; billing: boolean; reason?: string;
  year: string; day: string; todayCount?: number; todayGross?: string; next?: string; pending?: number; recent?: Receipt[]; draft: Draft;
  appearance: 'light' | 'dark' | 'system'; retiredDraft?: string;
  appVersion?: string; readableCustomerNames?: boolean;
  edition?: 'public' | 'private'; standalone?: boolean; setupRequired?: boolean; production?: boolean;
  profileConfigured?: boolean; allowStandaloneProfile?: boolean;
  productionApprovalStatus?: 'candidate'|'setup'|'activation-required'|'active'; approvedStartingNumber?:string|null;
  profile?: Record<string,string>; profileRevision?: number; libraryPending?: boolean;
  numbering?: NumberingSummary;
  authorityHolder?: 'desktop' | 'phone'; authorityLabel?: string; authorityRevision?: number;
  pendingTarget?: '' | 'desktop' | 'phone'; conflictCount?: number;
  archived?: Record<string, 'ready' | 'cached' | 'pending' | 'retry'>; lastSync?: string; catalogPending?: number;
  catalogConflicts?: CatalogConflict[]; savedDraftCount?:number; confirmDateRequired?:boolean;
  recoveryRestriction?:boolean; connectionError?:string; syncError?:string; networkAvailable?:boolean};
type LibraryRow = CatalogItem | CatalogParty | Receipt | SavedDraft;
type Page = {rows: LibraryRow[]; more: boolean; years?: number[]; months?: string[]};
type PilotUpdate = {state: string; latest: string; checked: string; notes: string; bytes: number; progress?: number};
type Pilot = {
  systemBars(dark:boolean):void; downloadPermissionNeeded(): Promise<boolean>; notifyLastDownload(): Promise<null>; downloadedPdf(share:boolean):Promise<string>;
  openPublicReleases():Promise<null>; updateConfigured(): Promise<boolean>; pickDate(value:string):Promise<string|null>; pdfThumbnail(id:string):Promise<string|null>;
  updateCheck(access: string, download: boolean): Promise<string>;
  updateProgress(): Promise<number>; updateInstall(): Promise<string>; consumeUpdateIntent(): Promise<boolean>; diagnostics(): Promise<string>;
  status(): Promise<string>;
  page(kind: string, query: string, offset: number, year: number, month: string): Promise<string>;
  catalogRecord(kind: string, id: string): Promise<string>; scanQr(): Promise<string | null>; pair(qr: string): Promise<string>;
  sync(address: string): Promise<string>; syncNow(): Promise<string>; handover(target: string): Promise<string>;
  syncAfterCommit(): Promise<string>; waitForChange(): Promise<boolean>; newBill(): Promise<string>; deleteDraft(id: string): Promise<string>; saveBill(data: string): Promise<null>;
  previewBill(data: string): Promise<string>; issueBill(data: string): Promise<string>;
  catalog(kind: string, raw: string, id: string | null, revision: string | null, archive: string | null): Promise<string>;
  appearance(mode: Status['appearance']): Promise<string>;
  saveNumbering(data: string): Promise<string>;
  activateStandalone(): Promise<string>;
  activateProduction(confirmed:boolean):Promise<string>;
  confirmStandaloneClock(date:string):Promise<string>;
  resumeBill(id:string):Promise<string>;
  resolveCatalogConflict(op:string,revision:string,keepPhone:boolean):Promise<string>;
  saveProfile(data: string): Promise<string>;
  setReadableCustomerNames(enabled: boolean): Promise<string>;
  documentFolder():Promise<string>; chooseDocumentFolder():Promise<string|null>; resetDocumentFolder():Promise<string>;
  recoveryFile(create:boolean,passphrase:string):Promise<string|null>;
  editionId?: string; brandName?: string; editionLabel?: string; qrScheme?: string;
  allowStandaloneProfile?: boolean; appVersion?: string; previewMode?:boolean;
  pdf?: (id: string, action: string) => Promise<string>;
};

const pilot = NativeModules.CounterPilot as Pilot;
const editionId = (pilot?.editionId === 'private' ? 'private' : 'public') as 'public' | 'private';
const brand = pilot?.brandName || 'COUNTER-037';
const editionLabel = pilot?.editionLabel || (editionId === 'public' ? 'Public edition' : 'Private edition');
const tabs = ['Home', 'Billing', 'Invoices', 'Settings'] as const;
type Tab = typeof tabs[number];
type Screen = Tab | 'Product entry' | 'Products' | 'Customers' | 'Preview' | 'Desktop Link' | 'About' | 'Invoice' | 'Customer record' | 'Advanced Connection Settings' | 'Business Profile' | 'Invoice Settings' | 'Software Updates' | 'Diagnostic Report' | 'Saved drafts' | 'Catalog conflict' | 'Documents and Storage';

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
  const s = mobileStyles(theme);
  const [screen, setScreen] = useState<Screen>('Home');
  const insets=useSafeAreaInsets();
  useEffect(()=>{
    pilot.systemBars(dark);
    const listener=AppState.addEventListener('change',state=>{if(state==='active')pilot.systemBars(dark);});
    return ()=>listener.remove();
  },[dark,insets.bottom]);
  const history=useRef<Screen[]>([]);
  const [origin,setOrigin]=useState<Tab>('Billing');
  const [reduce,setReduce]=useState(false);
  const [keyboardOpen,setKeyboardOpen]=useState(false);
  const [navHeight,setNavHeight]=useState(60);
  const [summaryHeight,setSummaryHeight]=useState(62);
  const [liveSummary,setLiveSummary]=useState<{draft:Draft;result:Preview['result']}>();
  const [thumbnail,setThumbnail]=useState<{data:string;ratio:number;pages:number}>();
  const [configured,setConfigured]=useState<boolean>();
  const [deleteTarget,setDeleteTarget]=useState<SavedDraft>();
  const [issueStage,setIssueStage]=useState('');
  const addingItemRef=useRef(false);
  const saveChain=useRef<Promise<void>>(Promise.resolve());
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
  const [productionConfirmed,setProductionConfirmed]=useState(false);
  const [selected, setSelected] = useState<Receipt>();
  const [downloaded,setDownloaded]=useState<DownloadedPdf>();
  const [pdfBusy,setPdfBusy]=useState<string>();
  const [search, setSearch] = useState('');
  const [catalogFilter,setCatalogFilter]=useState<'active'|'archived'|'all'>('active');
  const [conflictReview,setConflictReview]=useState<{change:CatalogConflict;current:CatalogItem|CatalogParty}>();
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
  const paged = screen === 'Products' || screen === 'Customers' || screen === 'Invoices' || screen === 'Saved drafts';
  useEffect(() => {
    if (!paged) return;
    let active = true;
    setPageLoading(true);setPageError(false);
    const timer = setTimeout(() => {
      void pilot.page(screen==='Saved drafts'?'drafts':screen.toLowerCase(), search, offset, year ?? 0, screen==='Invoices'?month:catalogFilter).then(raw => {
        if (active) {setPage(JSON.parse(raw) as Page); setPageLoading(false);}
      }).catch(() => {if (active) {setPageLoading(false);setPageError(true);}});
    }, 130);
    return () => { active = false; clearTimeout(timer); };
  }, [paged, screen, search, offset, year, month, catalogFilter, status]);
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
  const [documentFolder, setDocumentFolder] = useState<{folder:string;valid:boolean;custom:boolean}>();
  const [folderBusy,setFolderBusy] = useState(false);
  const [recoveryPassword,setRecoveryPassword] = useState('');
  const [recoveryConfirm,setRecoveryConfirm] = useState('');
  const [recoveryBusy,setRecoveryBusy] = useState(false);
  const [recoveryResult,setRecoveryResult] = useState<{receipts:number;originals:number;authorityRestored:boolean}>();
  useEffect(()=>{
    if(screen!=='Documents and Storage'){setRecoveryPassword('');setRecoveryConfirm('');setRecoveryResult(undefined);}
  },[screen]);
  const recoveryFile=async(create:boolean)=>{
    if(recoveryBusy||recoveryPassword.length<12||(create&&recoveryPassword!==recoveryConfirm))return;
    const password=recoveryPassword;
    setRecoveryPassword('');setRecoveryConfirm('');setRecoveryResult(undefined);setRecoveryBusy(true);setNotice('');
    try {
      const raw=await pilot.recoveryFile(create,password);
      if(raw){setRecoveryResult(JSON.parse(raw));setNotice(create?'Encrypted recovery copy saved and verified.':'Recovery copy verified in isolation.');}
    } catch(failure){
      setNotice(failure instanceof Error?failure.message:'Recovery verification failed.');
    } finally{setRecoveryBusy(false);}
  };
  useEffect(()=>{
    if(screen !== 'Documents and Storage')return;
    let active=true;
    void pilot.documentFolder().then(raw=>{if(active)setDocumentFolder(JSON.parse(raw));})
      .catch(()=>{if(active)setNotice('Could not read the export folder.');});
    return ()=>{active=false;};
  },[screen]);
  const changeDocumentFolder=async(reset:boolean)=>{
    if(folderBusy)return;
    setFolderBusy(true);setNotice('');
    try {
      const raw=await (reset?pilot.resetDocumentFolder():pilot.chooseDocumentFolder());
      if(raw)setDocumentFolder(JSON.parse(raw));
    } catch (failure) {
      setNotice(failure instanceof Error ? failure.message : 'Could not use the selected folder.');
    } finally {setFolderBusy(false);}
  };
  const draftRef=useRef<Draft|undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const refreshFlight=useRef(false);
  const inFlight = useRef<Promise<void> | null>(null);
  const commandPending = useRef(false);
  const paired = useRef(false);
  const subtitle = useRef(new Animated.Value(0)).current;
  const transition = useRef(new Animated.Value(1)).current;
  useEffect(()=>{
    transition.setValue(reduce?1:.94);
    const animation=Animated.timing(transition,{toValue:1,duration:reduce?0:120,useNativeDriver:true});
    animation.start();
    return ()=>animation.stop();
  },[screen,reduce,transition]);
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
        if(!quiet || !draftRef.current) setNotice(failure instanceof Error ? failure.message : 'The operation could not be completed.');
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
        if (!paired.current) return pilot.status();
        try {
          await allowNetwork();
          const raw=await pilot.syncNow();
          return raw;
        } catch {
          return pilot.status();
        }
      });
    } finally { refreshFlight.current=false; setRefreshing(false); }
  };

  const persistDraft = useCallback((snapshot?: Draft) => {
    const target = snapshot ?? draftRef.current;
    if (!target) return Promise.resolve();
    const payload = JSON.stringify(target);
    const nextSave = saveChain.current.then(() => pilot.saveBill(payload).then(() => undefined, () => {
      setNotice('The draft could not be saved.');
    }));
    saveChain.current = nextSave;
    return nextSave;
  }, []);
  const flushDraft = useCallback(async () => {
    await persistDraft(draftRef.current);
    await saveChain.current;
  }, [persistDraft]);
  useEffect(() => {
    const bg = AppState.addEventListener('change', state => {
      if (state !== 'active' && draftRef.current) void persistDraft(draftRef.current);
    });
    const stageSub = DeviceEventEmitter.addListener('CounterIssueProgress', (stage: string) => setIssueStage(stage));
    return () => { bg.remove(); stageSub.remove(); };
  }, [persistDraft]);
  const change = (patch: Partial<Draft>) => {
    const current = draftRef.current ?? draft;
    if (!current) return;
    const next = {...current, ...patch};
    draftRef.current = next;
    setDraft(next);
    void persistDraft(next);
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
    if(!configured||(editionId==='private'&&!releaseAccess)||pilotUpdate?.state!=='current')return;
    const timer=setInterval(()=>{
      if(AppState.currentState==='active'&&!commandPending.current&&['Home','Settings','Software Updates'].includes(screen))void checkUpdate(false,true);
    },15*60*1000);
    return ()=>clearInterval(timer);
  },[configured,releaseAccess,pilotUpdate?.state,screen]);
  const currentDraft = draftRef.current ?? draft;
  // Use the native financial engine for the display total. It never allocates a number.
  useEffect(()=>{
    if(screen!=='Billing'||!currentDraft?.items.length)return;
    let active=true;
    const snapshot=currentDraft;
    const timer=setTimeout(()=>{
      void pilot.previewBill(JSON.stringify(snapshot)).then(raw=>{
        if(active)setLiveSummary({draft:snapshot,result:(JSON.parse(raw) as Preview).result});
      }).catch(()=>{if(active)setLiveSummary(undefined);});
    },180);
    return ()=>{active=false;clearTimeout(timer);};
  },[screen,currentDraft]);
  const billTotals=liveSummary?.draft===currentDraft?liveSummary?.result:undefined;
  const navigate=(next:Screen)=>{Keyboard.dismiss();void flushDraft();addingItemRef.current=false;if(next==='Invoice Settings')setNumInitKey('');if(next==='Business Profile')setProfInitKey('');setScreen(next);setNotice('');setSearch('');setCatalogFilter('active');setOffset(0);setPage({rows:[],more:false});};
  const show=(next:Screen)=>{
    if(screen===next)return;
    if(screen==='Settings')setOrigin('Settings');
    if(screen==='Home')setOrigin('Home');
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
  const hasDraft=!!(currentDraft&&(currentDraft.items.length||Object.values(currentDraft.party).some(Boolean)));
  const newBill=()=>void update(async()=>{
    await flushDraft();
    const result=hasDraft?await pilot.newBill():await pilot.status();
    setItem({...emptyItem});setPreview(undefined);setEdit(undefined);goTab('Billing');return result;
  },false,true);
  const resumeBill=(id:string)=>void update(async()=>{
    await flushDraft();
    const raw=await pilot.resumeBill(id);
    setItem({...emptyItem});setPreview(undefined);setEdit(undefined);goTab('Billing');return raw;
  },false,true);
  const confirmDeleteDraft=()=>void update(async()=>{
    if(!deleteTarget)return null;
    const targetId=deleteTarget.id;
    setDeleteTarget(undefined);
    const raw=await pilot.deleteDraft(targetId);
    setNotice('Draft deleted.');
    return raw;
  },false,true);
  const openReceipt=(row:Receipt)=>{setSelected(row);history.current=['Invoices'];navigate('Invoice');};
  useEffect(()=>{
    setThumbnail(undefined);
    if(screen!=='Invoice'||!selected)return;
    let active=true;
    void pilot.pdfThumbnail(selected.id).then(raw=>{if(active&&raw)setThumbnail(JSON.parse(raw));}).catch(()=>{});
    return ()=>{active=false;};
  },[screen,selected?.id,status?.archived?.[selected?.id??'']]);

  const action=(label:string,press:()=>void,secondary=false,disabled=false,icon?:string,fill=false,accessibleLabel?:string)=>
    <Pressable key={label} accessibilityRole="button" accessibilityLabel={accessibleLabel??label} accessibilityState={{disabled}} disabled={disabled} onPress={press}
      style={({pressed})=>[s.action,secondary&&s.secondary,disabled&&s.disabled,pressed&&!disabled&&{opacity:.76},fill&&{flex:1}]}>
      {icon&&<Icon name={icon} color={secondary?theme.primary:theme.onPrimary} size={20}/>}
      <Text style={[s.actionLabel,secondary&&s.secondaryLabel]}>{label}</Text>
    </Pressable>;
  const pillAction=(label:string,press:()=>void,disabled=false,icon?:string,accessibleLabel?:string)=>
    <Pressable key={label} accessibilityRole="button" accessibilityLabel={accessibleLabel??label} accessibilityState={{disabled}} disabled={disabled} onPress={press} hitSlop={4}
      style={({pressed})=>[s.pillAction,disabled&&s.disabled,pressed&&!disabled&&{opacity:.76}]}>
      {icon&&<Icon name={icon} color={theme.primary} size={18}/>}
      <Text style={s.pillActionLabel}>{label}</Text>
    </Pressable>;
  const iconBtn=(icon:string,accessibleLabel:string,press:()=>void,disabled=false)=>
    <Pressable key={accessibleLabel} accessibilityRole="button" accessibilityLabel={accessibleLabel} accessibilityState={{disabled}} disabled={disabled} onPress={press} hitSlop={4}
      style={({pressed})=>[s.iconButton,disabled&&s.disabled,pressed&&!disabled&&{opacity:.72}]}>
      <Icon name={icon} color={theme.primary} size={20}/>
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
      setNotice(status?.standalone?'Catalog saved':'Change saved on the phone. Reconnect to synchronize.');
      return result;
    });
  };
  const review = () => void update(async () => {
    if (!currentDraft) return null;
    await flushDraft();
    setPreview(JSON.parse(await pilot.previewBill(JSON.stringify(currentDraft))) as Preview);
    setProductionConfirmed(false);
    show('Preview');
    return null;
  });
  const issue = async () => {
    setIssueStage('Checking invoice…');
    let committed = false;
    try {
      await update(async () => {
        if (!currentDraft) return null;
        await flushDraft();
        if(status?.production && !productionConfirmed)throw Error('Confirm ordinary domestic goods before issuing.');
        const raw = await pilot.issueBill(JSON.stringify(status?.production ?
          {...currentDraft,transaction:'ordinary-domestic-goods'} : currentDraft));
        const parsed = JSON.parse(raw) as Status;
        const receipt = parsed.recent?.find(row => row.id === currentDraft.id);
        if (receipt) {
          committed = true;
          draftRef.current=parsed.draft;setDraft(parsed.draft);setItem({...emptyItem});setEdit(undefined);setPreview(undefined);
          openReceipt(receipt);
        }
        return raw;
      });
    } finally {
      setIssueStage('');
      if (committed && paired.current) void update(() => pilot.syncAfterCommit(), true);
    }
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
        setNotice('PDF saved · ' + result.name);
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
  const connectionState = synchronizationState(status,refreshing||(busy&&screen==='Desktop Link'));
  const syncLabel = connectionState.label;
  const syncWarning = connectionState.warning;
  const ratesLabel=(receipt:Receipt)=>gstRates(receipt.draft?.items);
  const genuineAlert=!!(status?.conflictCount||status?.recoveryRestriction||status?.syncError);
  const receiptRow=(receipt:Receipt)=><Pressable key={receipt.id} style={({pressed})=>[s.detailRow,{minHeight:52,paddingVertical:6},pressed&&{opacity:.7}]} accessibilityRole="button"
    accessibilityLabel={'Invoice '+receipt.number+', '+(receipt.customer||'Walk-in customer')+', '+readableDate(receipt.date)+', '+money(receipt.grossPaise)+(ratesLabel(receipt)?', GST '+ratesLabel(receipt):'')} onPress={()=>openReceipt(receipt)}>
    <View style={{flex:1,gap:2}}>
      <View style={s.row}><Text style={s.strong}>#{receipt.number}</Text><Text style={s.amount}>{money(receipt.grossPaise)}</Text></View>
      <Text style={s.body} numberOfLines={1}>{receipt.customer||'Walk-in customer'}</Text>
      <Text style={s.label} numberOfLines={1}>{readableDate(receipt.date)}{ratesLabel(receipt)?' · GST '+ratesLabel(receipt):''} · {(archive(receipt.id)??receipt.documentStatus)==='cached'?'PDF saved':(archive(receipt.id)??receipt.documentStatus)==='ready'?'PDF on desktop':'PDF pending'}</Text>
    </View><Icon name="chevron" color={theme.muted} size={18}/>
  </Pressable>;
  const saveInvoiceItem=(keepAdding:boolean)=>{
    if(addingItemRef.current)return;
    addingItemRef.current=true;
    const nextItem={...item,description:item.description.trim()};
    const items=[...(currentDraft?.items??[])];
    if(edit===undefined)items.push(nextItem);else items[edit]=nextItem;
    change({items});
    if(keepAdding){
      setEdit(undefined);
      setItem({...emptyItem});
      setSuggestions([]);
      setNotice(`Added "${nextItem.description}"`);
      addingItemRef.current=false;
    }else{
      goTab('Billing');
    }
  };
  const dateProblem=currentDraft&&status?.day?draftDateIssue(currentDraft.date,status.day):'';
  const canFinalizeConnected=!!(status?.ready||(status?.paired&&status?.authorityHolder==='desktop'&&!status?.conflictCount&&!status?.recoveryRestriction&&!status?.confirmDateRequired&&status?.profileConfigured&&status?.billing));
  let content: React.ReactNode;
  switch (screen) {
    case 'Home':
      content=<><View style={[s.brand,{paddingVertical:2}]}>
        <Image accessible={false} source={{uri:'pilot_mark'}} resizeMode="contain" style={[s.brandMark, editionId === 'public' && {tintColor: undefined}]}/>
        <View style={s.brandText}><Text accessibilityRole="header" style={s.brandTitle}>{brand}</Text>
          <Animated.Text style={[s.label,{opacity:subtitle}]}>GST Billing Studio{pilot.previewMode?' · Preview':''}</Animated.Text></View></View>
        {status?.setupRequired && section(<>
          {sectionTitle('Set up mobile billing')}
          {description(status.production?'Complete standalone billing setup for the reviewed production scope.':'Choose standalone phone billing or link this device with your Windows billing studio.')}
          {action('Use standalone on this phone',()=>void update(async()=>{
            const raw=await pilot.activateStandalone();
            const next=JSON.parse(raw) as Status;
            if(!next.profileConfigured) show('Business Profile');
            return raw;
          }),false,busy)}
          {!status.production&&action(`Pair with ${brand} Windows`,()=>show('Desktop Link'),true,busy)}
        </>)}
        {status?.standalone && !status?.profileConfigured && section(<>
          {sectionTitle('Finish business setup')}
          {description('Add your business name, GSTIN, address, and state before issuing invoices.')}
          {action('Configure Business Profile',()=>show('Business Profile'),false,busy)}
        </>)}
        {status?.production&&status.productionApprovalStatus==='activation-required'&&section(<>
          {sectionTitle('Activate billing')}
          {description('Confirm the reviewed starting invoice number '+(status.approvedStartingNumber??'')+' and format before issuing.')}
          {action('Invoice Settings',()=>show('Invoice Settings'),true,busy)}
          {action('Activate approved billing',()=>void update(()=>pilot.activateProduction(true)),false,busy)}
        </>)}
        <View style={s.dashboard}>
          <View style={s.compactHeader}>{description("Today's sales")}{description('FY '+(status?.year?financialYear(Number(String(status.year).slice(0,4))):'—'))}</View>
          <Text style={s.heroValue} accessibilityLabel={'Today’s sales '+money(status?.todayGross)}>{money(status?.todayGross)}</Text>
          <View style={s.divider}/>
          <View style={s.row}><View style={s.column}>{description('Issued today')}<Text style={s.value}>{status?.todayCount??'—'}</Text></View>
            <View style={s.column}>{description('Next invoice')}<Text style={s.value}>{status?.next??'—'}</Text></View></View>
        </View>
        {action('New Invoice',newBill,false,busy||!status,'plus')}
        {!!status?.savedDraftCount&&pillAction('Saved drafts ('+status.savedDraftCount+')',()=>show('Saved drafts'),busy)}
        {status?.confirmDateRequired&&section(<>{sectionTitle('Confirm business date')}{description('After restarting, confirm the device date before standalone billing.')}
          {action('Confirm '+readableDate(status.day),()=>void update(()=>pilot.confirmStandaloneClock(status.day)),false,busy)}</>)}
        {genuineAlert&&<Pressable accessibilityRole="button" accessibilityLabel={'Financial notice, '+syncLabel} onPress={()=>show('Desktop Link')} style={[s.section,{flexDirection:'row',alignItems:'center',minHeight:48,paddingVertical:8}]}>
          <Icon name="info" color={theme.warning} size={20}/>
          <View style={{flex:1}}><Text style={s.warning}>{syncLabel}</Text></View>
          <Icon name="chevron" color={theme.muted} size={18}/>
        </Pressable>}
        <View style={s.compactHeader}>{sectionTitle('Recent invoices')}{pillAction('View all',()=>goTab('Invoices'))}</View>
        <View style={s.compactList}>{recentRows.length?recentRows.slice(0,4).map(receiptRow):<View style={{paddingVertical:14}}>{description('No invoices yet. Start your first invoice from Home.')}</View>}</View></>;
      break;
    case 'Billing':
      content = currentDraft ? <>
        {title('Billing Studio')}
        {section(<>
          <View style={s.row}>
            <View style={[s.column,{gap:3}]}>{description('Invoice number')}<Text style={s.value}>{status?.next??status?.numbering?.next??'—'}</Text></View>
            <View style={[s.column,{alignItems:'flex-end',gap:3}]}>
              {description('Invoice date')}
              <Pressable accessibilityRole="button" accessibilityLabel={'Invoice date '+readableDate(currentDraft.date)}
                onPress={()=>void pilot.pickDate(currentDraft.date).then(date=>{if(date)change({date});}).catch(()=>setNotice('Date selection unavailable.'))}
                style={({pressed})=>[{flexDirection:'row',alignItems:'center',gap:6,minHeight:44,paddingHorizontal:10,borderRadius:8,borderWidth:1,borderColor:theme.border,backgroundColor:theme.canvas},pressed&&{opacity:.75}]}>
                <Icon name="calendar" color={theme.primary} size={18}/><Text style={s.strong}>{readableDate(currentDraft.date)}</Text>
              </Pressable>
            </View>
          </View>
          {!!dateProblem&&<View style={s.feedback}>
            <Text style={[s.label,{flex:1}]}>{dateProblem}</Text>
            {pillAction('Use today',()=>change({date:status!.day}),busy)}
          </View>}
        </>)}
        {section(<>
          <View style={[s.compactHeader,{flexWrap:'nowrap'}]}>{sectionTitle('Customer details')}{iconBtn('search','Find customer',()=>show('Customers'))}</View>
          <View style={{gap:6}}>
            {field('Customer name', currentDraft.party.name ?? '', name => change({party: {...currentDraft.party, name}}))}
            <View style={s.row}><View style={s.column}>{field('Mobile number', currentDraft.party.mobile ?? '', mobile => change({party: {...currentDraft.party, mobile}}), {keyboardType:'phone-pad'})}</View>
              <View style={s.column}>{field('GSTIN / UIN', currentDraft.party.gstin ?? '', gstin => change({party: {...currentDraft.party, gstin}}))}</View></View>
            {field('Customer address', currentDraft.party.address ?? '', address => change({party: {...currentDraft.party, address}}), {multiline:true})}
          </View>
          <Selection label="Place of supply" value={currentDraft.supply} options={Object.entries(states).map(([value,label])=>({value,label:value+' · '+label}))} onChange={supply=>change({supply})} theme={theme}/>
          <View style={s.row}><View style={s.chip}>{description(currentDraft.supply === (status?.profile?.state ?? '37') ? 'CGST + SGST' : 'IGST')}</View>{description('Reverse charge: No')}</View>
        </>)}
        {section(<><View style={s.compactHeader}>{sectionTitle('Products · '+currentDraft.items.length)}</View>
          {!currentDraft.items.length ? <>
            {description('Add products to calculate the invoice total.')}
            {action('Add product',()=>capture(),false,false,'plus')}
          </> : <>
            {currentDraft.items.map((row, index) => <View key={index} style={s.item}>
              <View style={[s.row,{flexWrap:'nowrap',alignItems:'flex-start'}]}>
                <View style={{flex:1,gap:2}}>
                  <Text style={s.strong}>{row.description}</Text>
                  {description(row.quantity + ' ' + row.unit + ' · ₹' + row.price + ' · ' + row.rate + '% GST')}
                </View>
                <Text style={s.amount}>{money(billTotals?.lines[index])}</Text>
              </View>
              <View style={[s.row,{justifyContent:'flex-end',marginTop:4}]}>
                {pillAction('Edit', () => capture(index), false, 'edit', 'Edit product '+(index+1))}
                {iconBtn('trash', 'Remove product '+(index+1), () => change({items: currentDraft.items.filter((_, i) => i !== index)}))}
              </View>
            </View>)}
            {action('Add another product',()=>capture(),true,false,'plus')}
          </>}
        </>)}
        {keyboardOpen && currentDraft.items.length > 0 && action('Review invoice', review, false, busy)}
      </> : title('Billing Studio');
      break;
    case 'Product entry':
      content = <>{title(catalogEdit?(catalogEdit.id?'Edit product':'New product'):edit===undefined?'Add product':'Edit product')}{section(<>
        {field('Description of goods', item.description, description => setItem({...item, description}))}
        {field('HSN / SAC', item.hsn, hsn => setItem({...item, hsn}), {numeric: true})}
        {suggestions.map(row =>
              action(row.description + ' · ' + row.hsn, () => setItem({...row, quantity: item.quantity}), true))}
        {action('Find product', () => show('Products'), true,false,'search')}
        <View style={s.row}><View style={s.column}>{field('Quantity', item.quantity, quantity => setItem({...item, quantity}), {numeric: true})}</View>
          <View style={s.column}>{field('Unit', item.unit, unit => setItem({...item, unit}))}</View></View>
        {sectionTitle('GST rate')}
        <View style={s.row}>{([5,18] as const).map(rate=>action(rate+'% GST',()=>setItem({...item,rate}),item.rate!==rate,false,undefined,true))}</View>
        <View style={s.row}><View style={s.column}>{field('List price', item.list_price, list_price => setItem({...item, list_price}), {numeric: true})}</View>
          <View style={s.column}>{field('Price incl. GST', item.price, price => setItem({...item, price}), {numeric: true})}</View></View>
        {!!item.list_price && action('Use list price as selling price', () => setItem({...item, price: item.list_price}), true)}
        {catalogEdit ? <>
          {action('Save product', () => submitCatalog(item), false, busy || !status?.billing || !item.description.trim() || !item.hsn || !item.price)}
          {!!catalogEdit.id && action(catalogEdit.archived ? 'Reactivate product' : 'Archive product',
            () => submitCatalog(item, !catalogEdit.archived), true, busy || !status?.billing)}
        </> : edit === undefined ? <>
          {action('Add to invoice', () => saveInvoiceItem(false), false, busy || !item.description.trim() || !item.hsn || !item.price)}
          {action('Save and add another', () => saveInvoiceItem(true), true, busy || !item.description.trim() || !item.hsn || !item.price, 'plus')}
        </> : action('Update product', () => saveInvoiceItem(false), false, busy || !item.description.trim() || !item.hsn || !item.price)}
      </>)}</>;
      break;
    case 'Products':
    case 'Customers': {
      const product = screen === 'Products';
      content = <><View style={s.compactHeader}>{title(screen)}{action(product ? 'New product' : 'New customer', () => product ? editProduct() : editCustomer(), false, !status?.billing,'plus')}</View>
        {field(product ? 'Search description or HSN' : 'Search customer', search, value => {setSearch(value); setOffset(0);},{search:true})}
        {origin!=='Billing'&&<View style={s.segmented}>{(['active','archived','all'] as const).map(filter=>
          <Pressable key={filter} accessibilityRole="radio" accessibilityState={{checked:catalogFilter===filter}}
            onPress={()=>{setCatalogFilter(filter);setOffset(0);}} style={[s.segment,catalogFilter===filter&&s.segmentSelected]}>
            <Text style={[s.segmentLabel,catalogFilter===filter&&s.segmentLabelSelected]}>{filter[0].toUpperCase()+filter.slice(1)}</Text>
          </Pressable>)}</View>}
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
        {description('Draft · ' + readableDate(currentDraft?.date ?? ''))}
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
      {!status?.production && description('Practice invoice · not valid for tax use')}
      {status?.production&&<Pressable accessibilityRole="checkbox" accessibilityState={{checked:productionConfirmed}}
        onPress={()=>setProductionConfirmed(!productionConfirmed)} style={[s.secondary,s.action]}>
        <Text style={s.secondaryLabel}>{productionConfirmed?'Confirmed: ordinary domestic goods':'Confirm ordinary domestic goods'}</Text>
      </Pressable>}
      {busy && !!issueStage && <Text accessibilityLiveRegion="polite" style={s.label}>{issueStage}</Text>}
      {action(status?.production?'Finalize invoice':'Finalize practice invoice', issue, false, busy || !canFinalizeConnected || (!!status?.production&&!productionConfirmed))}
      {!canFinalizeConnected && description(status?.reason ?? 'Billing authority is currently unavailable.')}
      {canFinalizeConnected && status?.paired && status?.authorityHolder === 'desktop' && !status?.connected && !status?.networkAvailable && description('Windows holds the shared invoice series. Reconnect to transfer billing to this phone. You can save this draft offline.')}
      {status?.confirmDateRequired&&action('Confirm '+readableDate(status.day),()=>void update(()=>pilot.confirmStandaloneClock(status.day)),true,busy)}
      {action('Back to Billing', () => goTab('Billing'), true)}
      </>;
      break;
    case 'Invoices':
      content=<>{title('Invoice Book')}{field('Search invoices',search,value=>{setSearch(value);setOffset(0);},{search:true})}
        <View style={s.row}>
          <Selection inline label="Financial year" value={String(year??'')} options={[{value:'',label:'All years'},...(page.years??[]).map(value=>({value:String(value),label:financialYear(value)}))]} onChange={value=>{setYear(value?Number(value):undefined);setMonth('');setOffset(0);}} theme={theme}/>
          <Selection inline label="Month" value={month} options={[{value:'',label:'All months'},...(page.months??[]).map(value=>({value,label:monthLabel(value)}))]} onChange={value=>{setMonth(value);setOffset(0);}} theme={theme}/>
        </View></>;
      break;
    case 'Invoice':
      content=selected?<>{title('Invoice '+selected.number)}{section(<>
        {description(readableDate(selected.date))}<View style={s.row}><Text style={[s.strong,{flex:1}]}>{selected.customer||'Walk-in customer'}</Text><Text style={s.value}>{money(selected.grossPaise)}</Text></View>
        {!!ratesLabel(selected)&&description('GST '+ratesLabel(selected))}
        {description(archive(selected.id)==='cached'?'Original PDF saved on this phone.':archive(selected.id)==='ready'?'Original PDF available from desktop.':archive(selected.id)==='retry'?'Original PDF is pending. Open PDF to retry.':'Original PDF pending. Reconnect to Desktop Link.')}
      </>)}
        {([['Open','Download'],['Share','Print']] as const).map(labels=><View key={labels[0]} style={[s.row,{alignItems:'stretch'}]}>{labels.map(value=>
          <View key={value} style={{flex:1,minWidth:130}}>{action(value+' PDF',()=>pdf(selected,value.toLowerCase()),value!=='Open',busy||!['ready','cached','retry'].includes(archive(selected.id)??'')||(archive(selected.id)==='ready'&&!status?.connected),value==='Open'?'invoices':value.toLowerCase(),true)}</View>)}</View>)}
        {pdfBusy==='download'&&<Text accessibilityLiveRegion="polite" style={s.label}>Downloading and verifying original PDF…</Text>}
        {section(<>{sectionTitle('Original invoice')}
          {thumbnail?<Pressable accessibilityRole="button" accessibilityLabel="Open original PDF preview" onPress={()=>pdf(selected,'open')}>
            <Image source={{uri:'data:image/png;base64,'+thumbnail.data}} resizeMode="contain" style={{width:'100%',aspectRatio:thumbnail.ratio,backgroundColor:'#FFFFFF'}}/>
            {description(thumbnail.pages>1?'First page · '+thumbnail.pages+' pages':'Tap to view original PDF')}</Pressable>:description('Original preview unavailable until the verified PDF is accessible.')}
        </>)}
        <View style={s.row}>{action('New invoice',newBill,false,busy,'plus',true)}{action('Invoice Book',()=>goTab('Invoices'),true,false,undefined,true)}</View></>:title('Invoice Book');
      break;
    case 'Settings': {
      content=<>{title('Settings')}
        {section(<>{sectionTitle('Appearance')}<View style={s.segmented}>
          {(['light','dark','system'] as const).map(mode=><Pressable key={mode} accessibilityRole="radio"
            accessibilityState={{checked:status?.appearance===mode,disabled:busy}} disabled={busy}
            onPress={()=>void update(()=>pilot.appearance(mode))} style={[s.segment,status?.appearance===mode&&s.segmentSelected]}>
            <Text style={[s.segmentLabel,status?.appearance===mode&&s.segmentLabelSelected]}>{mode[0].toUpperCase()+mode.slice(1)}</Text>
          </Pressable>)}
        </View></>)}
        {section(<>{sectionTitle('Business tools')}
          {settingsRow('Business Profile','user',()=>show('Business Profile'),status?.allowStandaloneProfile&&!status?.paired?(status?.profileConfigured?'Editable · standalone profile':'Setup required'):'Read only · managed on Windows')}
          {settingsRow('Documents and Storage','download',()=>show('Documents and Storage'),'PDF export destination')}
          {settingsRow('Invoice Settings','invoices',()=>show('Invoice Settings'),status?.numbering?.next?`Next ${status.numbering.next} · FY ${status.numbering.label}`:'Numbering & format')}
          {settingsRow('Products','box',()=>show('Products'))}{settingsRow('Customers','user',()=>show('Customers'))}</>)}
        {section(<>{sectionTitle('Connection and support')}
          {!status?.production&&settingsRow('Desktop Link','desktop',()=>show('Desktop Link'),status?.standalone?'Optional desktop connection':syncLabel)}
          {settingsRow('Software Updates','download',()=>show('Software Updates'))}
          {settingsRow('Diagnostic Report','info',()=>show('Diagnostic Report'))}{settingsRow('About','info',()=>show('About'))}</>)}</>;
      break;
    }
    case 'Documents and Storage':
      content=<>{title('Documents and Storage')}{section(<>
        {sectionTitle('PDF export destination')}
        <Text style={s.strong}>{documentFolder?.folder ?? 'Loading folder…'}</Text>
        {description('Original invoices remain in the protected app archive. Downloads are separate verified copies.')}
        {documentFolder?.valid===false&&<Text style={s.warning}>The selected folder is unavailable. Choose it again or restore the default.</Text>}
        {action('Choose folder',()=>void changeDocumentFolder(false),false,folderBusy)}
        {action('Restore default',()=>void changeDocumentFolder(true),true,folderBusy||!documentFolder?.custom)}
      </>)}
      {section(<>
        {sectionTitle('Recovery copies')}
        {editionId==='public'||status?.production?<>
          {description('Create an encrypted recovery copy for a standalone ledger, or verify a previous copy without restoring invoice authority. Keep the passphrase and file separately.')}
          {field('Recovery passphrase',recoveryPassword,setRecoveryPassword,{secure:true})}
          {status?.standalone&&field('Confirm passphrase for new copy',recoveryConfirm,setRecoveryConfirm,{secure:true})}
          {status?.standalone&&action('Save recovery copy',()=>void recoveryFile(true),false,
            busy||recoveryBusy||recoveryPassword.length<12||recoveryPassword!==recoveryConfirm)}
          {action('Verify recovery copy',()=>void recoveryFile(false),true,busy||recoveryBusy||recoveryPassword.length<12)}
          {recoveryResult&&description('Verified: '+recoveryResult.receipts+' receipts, '+recoveryResult.originals+' original PDFs. Numbering authority has not been restored.')}
        </>:description('Synchronize your phone and create verified recovery copies in Windows Data Vault.')}
      </>)}</>;
      break;
    case 'Business Profile':
      content=<>{title('Business Profile')}{(status?.allowStandaloneProfile&&!status?.paired)?section(<>
        {!status?.production&&description('To issue tax invoices, complete business verification and approval.')}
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
            phone:profPhone.trim(),state:profState,series:status?.production?'INV':'TST',bank:profBank.trim(),terms:profTerms.trim(),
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
        <View style={s.row}><Icon name="desktop" color={theme.primary} size={28}/>
          <View style={{flex:1,gap:4}}><Text style={syncWarning?s.warning:s.sectionHeading}>{connectionState.connection}</Text>
            {description(connectionState.synchronization)}
            {status?.lastSync&&description('Last successful synchronization '+new Date(status.lastSync).toLocaleString())}
            {status?.networkAvailable===false&&description('Local network unavailable')}
            {!!status?.connectionError&&description(status.connectionError)}
            {!!status?.syncError&&description(status.syncError)}</View>
        </View>
        {status?.paired&&<><View style={s.divider}/><View style={s.row}>{description('Active billing device')}<Text style={s.strong}>{status.authorityLabel??'Windows'}</Text></View>
          {description(status.ready?'Offline billing available on this phone':'Save drafts on this phone when billing is unavailable.')}</>}
        {!!status?.reason&&description(status.reason)}
        {!!status?.conflictCount&&<Text style={s.warning}>Financial conflict detected ({status.conflictCount}). Open Diagnostics and review before issuing.</Text>}
        {!!status?.catalogConflicts?.length&&description(status.catalogConflicts.length+' catalog change(s) pending review in Advanced Connection Settings.')}
        {status?.paired&&action('Synchronize now',()=>void refreshAll(),false,busy||refreshing,'sync')}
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
          <Text style={s.warning}>{change.resolutionPending?'Resolution awaiting synchronization':change.error}</Text>
          {action('Review ' + ((change.value as Item).description ?? (change.value as Party).name ?? 'library draft'), () => {
            void (async () => {
              try {
                const current = change.id ? JSON.parse(await pilot.catalogRecord(change.kind, change.id)) : undefined;
                if(!current?.revision)throw Error('The desktop record is unavailable. Preserve the phone change for recovery.');
                setConflictReview({change,current});show('Catalog conflict');
              } catch(failure){setNotice(failure instanceof Error?failure.message:'Could not load the current library record.');}
            })();
          }, true,!!change.resolutionPending)}
        </View>)}
        {description('If issuance is locked after a restart, reconnect to the enrolled desktop to verify the latest checkpoint.')}
      </>)}</>;
      break;
    case 'Saved drafts':
      content=<>{title('Saved drafts')}</>;
      break;
    case 'Catalog conflict': {
      const review=conflictReview;
      const fields=review?.change.kind==='products'
        ? ['description','hsn','quantity','unit','rate','list_price','price']
        : ['name','gstin','mobile','address'];
      const compare=(row:Item|Party|CatalogItem|CatalogParty,key:string)=>String((row as unknown as Record<string,unknown>)[key]??'—');
      content=<>{title('Resolve catalog conflict')}{review&&section(<>
        {description('Review both values before choosing which edit to retain.')}
        <View style={s.row}><Text style={[s.strong,{flex:1}]}>Windows</Text><Text style={[s.strong,{flex:1}]}>Phone</Text></View>
        {fields.map(key=><View key={key} style={s.item}>
          {description(({hsn:'HSN/SAC',gstin:'GSTIN',rate:'GST rate',price:'Selling price',list_price:'List price'} as Record<string,string>)[key]??key)}
          <View style={s.row}><Text style={[s.body,{flex:1}]}>{compare(review.current,key)}</Text><Text style={[s.body,{flex:1}]}>{compare(review.change.value,key)}</Text></View>
        </View>)}
        <View style={s.item}>{description('Availability')}<View style={s.row}>
          <Text style={[s.body,{flex:1}]}>{review.current.archived?'Archived':'Active'}</Text>
          <Text style={[s.body,{flex:1}]}>{review.change.archive===undefined?'Keep current':review.change.archive?'Archived':'Active'}</Text>
        </View></View>
        {(['Windows','Phone'] as const).map(choice=>action('Keep '+choice,()=>void update(async()=>{
          await allowNetwork();
          const raw=await pilot.resolveCatalogConflict(review.change.op,review.current.revision!,choice==='Phone');
          popScreen();return raw;
        }),choice==='Windows',busy||!status?.connected))}
      </>)}</>;
      break;
    }
    case 'Software Updates': {
      const appVersion = status?.appVersion || pilot?.appVersion || '1.0.0-rc9';
      content=<>{title('Software Updates')}{section(<>
        {description('Current version')}<Text style={s.value}>{appVersion}</Text>
        {description('Last successful check: '+(pilotUpdate?.checked||'Not checked'))}
        {configured===undefined?description('Checking update availability…'):editionId==='public'?description('Official public GitHub releases'):!configured?
          description('Restricted updates are delivered through verified local packages. Billing remains available offline.'):
          field('Restricted release access',releaseAccess,setReleaseAccess,{secure:true})}
        {action('Check for Updates',()=>configured?void checkUpdate(false):setNotice('The update service is not configured.'),false,updateBusy||configured===undefined)}
        {editionId==='public'&&action('Official releases',()=>void pilot.openPublicReleases().catch(()=>setNotice('Could not open the release page.')),true,updateBusy)}
        {pilotUpdate&&<>{description(({current:'Up to date',available:'Update available',manual:'Manual update available',ready:'Ready to install',error:'Unable to check'} as Record<string,string>)[pilotUpdate.state]??pilotUpdate.state)}{description(pilotUpdate.latest)}{description(pilotUpdate.notes)}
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
      const appVersion = status?.appVersion || pilot?.appVersion || '1.0.0-rc9';
      content=<>{title('About')}{section(<><Image accessible={false} source={{uri:'pilot_mark'}} style={[s.brandMark, editionId === 'public' && {tintColor: undefined}]} resizeMode="contain"/>
        <Text style={s.strong}>{brand}</Text>{description(`GST Billing Studio · ${editionLabel}`)}{description(`${appVersion} · Local-first · GST Invoice v1.2`)}{description('Every bill. Every detail.')}{description('Complex engineering. Simple billing.')}{description('Soft Precision')}{!status?.production&&description('Tax invoicing: approval pending')}</>)}</>;
      break;
    }
  }

  const renderLibraryRow = (row: LibraryRow, index: number) => {
    if (screen === 'Invoices') {
      const invoice = row as Receipt;
      const previous = page.rows[index - 1] as Receipt | undefined;
      return <View>{previous?.date !== invoice.date && <Text style={s.sectionHeading}>{readableDate(invoice.date)}</Text>}{receiptRow(invoice)}</View>;
    }
    if (screen === 'Saved drafts') {
      const saved=row as SavedDraft;
      const label=saved.customer||'Unnamed draft';
      return <View style={[s.catalogCard,{paddingVertical:10}]}>
        <View style={{flex:1,gap:2}}>
          <Text style={s.strong} numberOfLines={1}>{label}</Text>
          {description(readableDate(saved.date)+' · '+itemCountLabel(saved.itemCount))}
        </View>
        {pillAction('Resume',()=>resumeBill(saved.id),busy)}
        {iconBtn('trash','Delete draft '+label,()=>setDeleteTarget(saved),busy)}
      </View>;
    }
    if (screen === 'Products') {
      const product = row as CatalogItem;
      const selectable = origin==='Billing' && !product.archived;
      const canEdit = !!status?.billing && !product.pending;
      return <View style={[s.catalogCard,{paddingVertical:10}]}>
        <Pressable accessibilityRole="button" accessibilityLabel={(selectable?'Select ':'Edit ')+product.description}
          disabled={!selectable && !canEdit}
          onPress={selectable ? () => {
            setCatalogEdit(undefined); setItem({...product, quantity:item.quantity}); popScreen();
          } : () => editProduct(product)}
          style={({pressed})=>[{flex:1,gap:2},pressed&&{opacity:.72}]}>
          <View style={[s.row,{flexWrap:'nowrap'}]}>
            <Text style={[s.strong,{flex:1}]} numberOfLines={1}>{product.description}</Text>
            <Text style={s.amount}>₹{product.price}</Text>
          </View>
          {description('HSN '+product.hsn+' · '+product.rate+'% GST · '+product.unit+(product.archived?' · Archived':product.pending?' · Sync pending':''))}
        </Pressable>
        {iconBtn('edit', 'Edit '+product.description, () => editProduct(product), !canEdit)}
      </View>;
    }
    const customer = row as CatalogParty;
    const selectable = origin==='Billing' && !customer.archived;
    const canEdit = !!status?.billing && !customer.pending;
    const nameLabel = customer.name || 'Customer';
    return <View style={[s.catalogCard,{paddingVertical:10}]}>
      <Pressable accessibilityRole="button" accessibilityLabel={(selectable?'Select ':'Edit ')+nameLabel}
        disabled={!selectable && !canEdit}
        onPress={selectable ? () => {
          change({party:{name:customer.name,address:customer.address,gstin:customer.gstin,mobile:customer.mobile}}); goTab('Billing');
        } : () => editCustomer(customer)}
        style={({pressed})=>[{flex:1,gap:2},pressed&&{opacity:.72}]}>
        <Text style={s.strong} numberOfLines={1}>{nameLabel}</Text>
        {(!!customer.mobile||!!customer.gstin||customer.archived||customer.pending)&&description([customer.mobile,customer.gstin?'GSTIN '+customer.gstin:'',customer.archived?'Archived':'',customer.pending?'Sync pending':''].filter(Boolean).join(' · '))}
      </Pressable>
      {iconBtn('edit', 'Edit '+nameLabel, () => editCustomer(customer), !canEdit)}
    </View>;
  };
  const pager = <View style={s.row}>
    {action('Previous', () => setOffset(Math.max(0, offset-25)), true, offset===0 || pageLoading)}
    {description('Page ' + (Math.floor(offset/25)+1))}
    {action('Next', () => setOffset(offset+25), true, !page.more || pageLoading)}
  </View>;

  const destination=activeDestination(screen,origin);
  const bottomGap=8;
  const showSummary=screen==='Billing'&&!!currentDraft&&!keyboardOpen;
  const bodyStyle=[s.screen,{paddingBottom:bottomClearance(keyboardOpen,insets.bottom,navHeight,showSummary?summaryHeight:0)}];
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
    {!!notice&&<View style={{paddingHorizontal:16,paddingVertical:5,flexDirection:'row',alignItems:'center',gap:8,backgroundColor:theme.surface}}><Text accessibilityLiveRegion="polite" style={[s.label,{flex:1}]}>{notice}</Text><Pressable accessibilityRole="button" accessibilityLabel="Dismiss message" onPress={()=>setNotice('')} style={{width:48,height:48,justifyContent:'center',alignItems:'center'}}><Icon name="close" color={theme.primary} size={20}/></Pressable></View>}
    <Animated.View style={{flex:1,opacity:transition}}><KeyboardAvoidingView style={{flex:1}} behavior={Platform.OS==='ios'?'padding':undefined}>
      {paged?<FlatList key={screen} data={page.rows} keyExtractor={row=>row.id} renderItem={({item:row,index})=>renderLibraryRow(row,index)}
        contentContainerStyle={bodyStyle} refreshControl={refreshControl} keyboardShouldPersistTaps="handled" ListHeaderComponent={<View style={{gap:12}}>{content}</View>}
        ListEmptyComponent={description(pageLoading?'Loading…':pageError?'Could not load records. Reopen this screen to retry.':'No matching records.')}
        ListFooterComponent={(offset>0||page.more)?<View style={{gap:10}}>{pager}</View>:undefined}
        initialNumToRender={8} windowSize={5}/>
      :<ScrollView contentContainerStyle={bodyStyle} refreshControl={refreshControl} keyboardShouldPersistTaps="handled">{content}</ScrollView>}
    </KeyboardAvoidingView></Animated.View>
    {showSummary&&<View style={[s.summary,{bottom:insets.bottom+bottomGap+navHeight+6}]} onLayout={e=>setSummaryHeight(e.nativeEvent.layout.height)}>
      <View style={{flex:1,minWidth:104,gap:2}}>{description('Grand total · '+itemCountLabel(currentDraft!.items.length))}<Text style={s.amount}>{currentDraft!.items.length?money(billTotals?.totals.gross):money(0)}</Text></View>
      {action('Review invoice',review,false,busy||!currentDraft!.items.length,undefined)}
    </View>}
    {!keyboardOpen&&<View style={[s.navigation,{bottom:insets.bottom+bottomGap}]} accessibilityRole="tablist" onLayout={e=>setNavHeight(e.nativeEvent.layout.height)}>
      {(['Home','Billing'] as const).map(tab=><NavTab key={tab} name={tab.toLowerCase()} label={tab} selected={destination===tab} onPress={()=>goTab(tab)} theme={theme} reduce={reduce}/>)}
      <Pressable key="new-invoice" accessibilityRole="button" accessibilityLabel="New invoice" disabled={busy||!status} onPress={newBill}
        style={({pressed})=>[s.navCenter,(busy||!status)&&s.disabled,pressed&&{opacity:.82}]}>
        <Icon name="plus" color={theme.onPrimary} size={22}/>
      </Pressable>
      {(['Invoices','Settings'] as const).map(tab=><NavTab key={tab} name={tab.toLowerCase()} label={tab} selected={destination===tab} onPress={()=>goTab(tab)} theme={theme} reduce={reduce}/>)}
    </View>}
    <Modal visible={!!deleteTarget} transparent statusBarTranslucent navigationBarTranslucent animationType="none" onRequestClose={()=>setDeleteTarget(undefined)}>
      <View style={{flex:1,justifyContent:'center',alignItems:'center',padding:24,backgroundColor:'#00000080'}}>
        <Pressable style={StyleSheet.absoluteFill} accessible={false} onPress={()=>setDeleteTarget(undefined)}/>
        <View accessibilityViewIsModal style={s.modalCard}>
          <Text accessibilityRole="header" style={s.sectionHeading}>Delete draft?</Text>
          <Text style={s.body}>Remove saved draft for {deleteTarget?.customer||'Unnamed draft'} ({itemCountLabel(deleteTarget?.itemCount??0)}). Issued invoices and invoice numbers are unaffected.</Text>
          <View style={[s.row,{justifyContent:'flex-end'}]}>
            {action('Cancel',()=>setDeleteTarget(undefined),true,busy)}
            {action('Delete',confirmDeleteDraft,false,busy,'trash')}
          </View>
        </View>
      </View>
    </Modal>
  </SafeAreaView>;
}

export default function App() {
  return <SafeAreaProvider><Workspace /></SafeAreaProvider>;
}

import React, {useEffect, useRef, useState} from 'react';
import {Animated, Image, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, View,
  useWindowDimensions, type ImageSourcePropType, type KeyboardTypeOptions} from 'react-native';
import {type Theme, mobileStyles} from './precision';
import {useSafeAreaInsets} from 'react-native-safe-area-context';

const artwork: Record<string, ImageSourcePropType> = {
  home: require('./icons/home.png'),
  home_filled: require('./icons/home_filled.png'),
  billing: require('./icons/billing.png'),
  billing_filled: require('./icons/billing_filled.png'),
  invoices: require('./icons/invoices.png'),
  invoices_filled: require('./icons/invoices_filled.png'),
  settings: require('./icons/settings.png'),
  settings_filled: require('./icons/settings_filled.png'),
  search: require('./icons/search.png'),
  close: require('./icons/close.png'),
  plus: require('./icons/plus.png'),
  chevron: require('./icons/chevron.png'),
  back: require('./icons/back.png'),
  down: require('./icons/down.png'),
  phone: require('./icons/phone.png'),
  desktop: require('./icons/desktop.png'),
  sync: require('./icons/sync.png'),
  user: require('./icons/user.png'),
  box: require('./icons/box.png'),
  info: require('./icons/info.png'),
  download: require('./icons/download.png'),
  share: require('./icons/share.png'),
  print: require('./icons/print.png'),
  check: require('./icons/check.png'),
  calendar: require('./icons/calendar.png'),
  lock: require('./icons/lock.png'),
  edit: require('./icons/edit.png'),
  trash: require('./icons/trash.png'),
};
export function Icon({name, color, size=24}: {name: string; color: string; size?: number}) {
  return <Image accessible={false} source={artwork[name] ?? artwork.info} resizeMode="contain"
    style={{width:size,height:size,tintColor:color}} />;
}
export function OutlinedField({label,value,onChange,theme,numeric,multiline,secure,keyboardType,search,reduce,invalid,readOnly}: {
  label:string;value:string;onChange:(text:string)=>void;theme:Theme;numeric?:boolean;multiline?:boolean;
  secure?:boolean;keyboardType?:KeyboardTypeOptions;search?:boolean;reduce?:boolean;invalid?:boolean;readOnly?:boolean;
}) {
  const [focused,setFocused] = useState(false);
  const {fontScale} = useWindowDimensions();
  const floating = focused || value.length > 0;
  const lift = useRef(new Animated.Value(floating ? 1 : 0)).current;
  const [labelHeight,setLabelHeight] = useState(18 * fontScale);
  useEffect(() => {
    Animated.timing(lift,{toValue:floating?1:0,duration:reduce?0:130,useNativeDriver:false}).start();
  },[floating,lift,reduce]);
  const color=invalid?theme.warning:theme.primary;
  const left=search?44:12;
  return <View style={{marginTop:Math.max(5,labelHeight/2),backgroundColor:theme.surface,borderColor:invalid?theme.warning:focused?theme.primary:theme.outline,
    borderWidth:focused||invalid?2:1,borderRadius:8,flexDirection:'row',alignItems:multiline?'flex-start':'center',minHeight:48}}>
    {search && <View style={{paddingLeft:12}}><Icon name="search" color={theme.primary}/></View>}
    <TextInput accessibilityLabel={label} accessibilityState={{disabled:!!readOnly}} editable={!readOnly}
      value={value} onChangeText={onChange} onFocus={()=>setFocused(true)} onBlur={()=>setFocused(false)}
      multiline={multiline} secureTextEntry={secure} keyboardType={keyboardType ?? (numeric?'decimal-pad':'default')}
      autoCorrect={!numeric&&!secure&&!search&&keyboardType!=='phone-pad'} selectionColor={theme.primary}
      style={{flex:1,minHeight:Math.max(multiline?64:48,24+20*fontScale),paddingHorizontal:10,paddingVertical:10,
        fontFamily:'google-sans-flex-400',fontSize:15,color:theme.primary, textAlignVertical:multiline?'top':'center'}} />
    <Animated.View pointerEvents="none" accessible={false} onLayout={e=>setLabelHeight(e.nativeEvent.layout.height)}
      style={{position:'absolute',left, maxWidth:search?'69%':'90%', paddingHorizontal:4,backgroundColor:theme.surface,
        top:lift.interpolate({inputRange:[0,1],outputRange:[12,-labelHeight/2]})}}>
      <Animated.Text accessible={false} style={{color,fontFamily:'google-sans-flex-500',
        fontSize:lift.interpolate({inputRange:[0,1],outputRange:[15,12]})}}>{label}</Animated.Text>
    </Animated.View>
    {search && value!=='' && <Pressable accessibilityRole="button" accessibilityLabel={'Clear '+label.toLowerCase()}
      onPress={()=>onChange('')} style={{width:48,height:48,alignItems:'center',justifyContent:'center'}}>
      <Icon name="close" color={theme.primary}/></Pressable>}
  </View>;
}

export type Choice = {value:string;label:string};
export function Selection({label,value,options,onChange,theme,inline=false}: {
  label:string;value:string;options:Choice[];onChange:(value:string)=>void;theme:Theme;inline?:boolean;
}) {
  const [open,setOpen]=useState(false);
  const insets=useSafeAreaInsets();
  const s=mobileStyles(theme);
  return <View style={[s.pill,inline&&{flexGrow:1,flexBasis:120}]}>
    <Pressable accessibilityRole="button" accessibilityLabel={label+', '+(options.find(x=>x.value===value)?.label ?? value)}
      accessibilityState={{expanded:open}} onPress={()=>setOpen(true)} style={{minHeight:48,flexDirection:'row',alignItems:'center',gap:6}}>
      <View style={{flex:1,gap:4}}><Text style={s.label}>{label}</Text>
        <Text style={s.strong}>{options.find(x=>x.value===value)?.label ?? value}</Text></View>
      <Icon name="down" color={theme.primary}/>
    </Pressable>
    <Modal visible={open} transparent statusBarTranslucent navigationBarTranslucent animationType="none" onRequestClose={()=>setOpen(false)}>
      <View style={{flex:1,justifyContent:'flex-end',backgroundColor:'#00000080'}}>
        <Pressable style={StyleSheet.absoluteFill} accessible={false} onPress={()=>setOpen(false)}/>
        <View accessibilityViewIsModal style={{backgroundColor:theme.surface,borderTopLeftRadius:24,borderTopRightRadius:24,
          maxHeight:'85%',padding:16,paddingBottom:Math.max(12,insets.bottom+8),gap:8}}>
          <View style={s.row}><Text style={s.heading}>{label}</Text>
            <Pressable accessibilityRole="button" accessibilityLabel="Close selection" onPress={()=>setOpen(false)}
              style={{width:48,height:48,justifyContent:'center',alignItems:'center'}}><Icon name="close" color={theme.primary}/></Pressable></View>
          <ScrollView keyboardShouldPersistTaps="handled">
            {options.map(option=><Pressable key={option.value} accessibilityRole="radio"
              accessibilityState={{checked:value===option.value}}
              onPress={()=>{onChange(option.value);setOpen(false);}}
              style={[s.settingsRow,value===option.value&&{backgroundColor:theme.selected,paddingHorizontal:8,borderRadius:8}]}>
              <Text style={[s.body,{flex:1}]}>{option.label}</Text>{value===option.value&&<Icon name="check" color={theme.primary}/>}
            </Pressable>)}
          </ScrollView>
        </View>
      </View>
    </Modal>
  </View>;
}

export function NavTab({name, label, selected, onPress, theme, reduce}: {
  name: string; label: string; selected: boolean; onPress: () => void; theme: Theme; reduce?: boolean;
}) {
  const anim = useRef(new Animated.Value(selected ? 1 : 0)).current;
  useEffect(() => {
    Animated.timing(anim, {toValue: selected ? 1 : 0, duration: reduce ? 0 : 150, useNativeDriver: true}).start();
  }, [selected, anim, reduce]);
  const s = mobileStyles(theme);
  const scale = anim.interpolate({inputRange: [0, 1], outputRange: [0.96, 1]});
  const opacity = anim.interpolate({inputRange: [0, 1], outputRange: [0.88, 1]});
  return <Pressable accessibilityRole="tab" accessibilityState={{selected}} onPress={onPress}
    style={({pressed}) => [s.navButton, pressed && {opacity: .72}]}>
    <Animated.View style={{alignItems: 'center', justifyContent: 'center', gap: 2, transform: [{scale}], opacity}}>
      <Icon name={selected ? `${name}_filled` : name} color={selected ? theme.primary : theme.muted} size={22}/>
      <Text style={[s.navLabel, selected && s.navSelected]} numberOfLines={1}>{label}</Text>
    </Animated.View>
  </Pressable>;
}

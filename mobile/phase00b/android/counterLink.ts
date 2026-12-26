import {NativeModules} from 'react-native';

export type LinkStatus = {
  listening: boolean;
  advertised: boolean;
  paired: boolean;
  pairingUri?: string;
};

type NativeLink = {
  start(wifiAddress: string): Promise<LinkStatus>;
  status(): Promise<LinkStatus>;
  stop(): Promise<null>;
};

export function privateLink(): NativeLink {
  const link = NativeModules.CounterMobileLink as NativeLink | undefined;
  if (!link) {
    throw new Error('The private Android development probe is unavailable.');
  }
  return link;
}

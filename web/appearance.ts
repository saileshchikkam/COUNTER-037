import { useEffect, useState } from 'react';
import type { Theme } from './billing';

export type Appearance = { text: 'small' | 'default' | 'large'; density: 'compact' | 'comfortable'; reduce: boolean };

export function readAppearance(): Appearance {
  try {
    const value = JSON.parse(localStorage.getItem('counter-appearance') ?? '{}');
    return { text: value.text === 'small' || value.text === 'large' ? value.text : 'default',
      density: value.density === 'compact' ? 'compact' : 'comfortable', reduce: value.reduce === true };
  } catch { return { text: 'default', density: 'comfortable', reduce: false }; }
}

export function useMedia(query: string) {
  const [matches, setMatches] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const sync = () => setMatches(media.matches);
    media.addEventListener('change', sync);
    sync();
    return () => media.removeEventListener('change', sync);
  }, [query]);
  return matches;
}

export function setResolvedTheme(theme: Theme, dark = matchMedia('(prefers-color-scheme: dark)').matches) {
  document.documentElement.dataset.theme = theme === 'system' ? dark ? 'dark' : 'light' : theme;
}

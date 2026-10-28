/** Dynamic lucide lookups by name (menus, DynamicIcon, extension bridge): names
 * may come from user configuration, so the generated subset cannot hold them all.
 * A hit renders at once; a miss loads the full package once (its own chunk) and
 * then renders the real icon. Static `import { X } from 'lucide-react'` uses the subset. */
import { createElement, useEffect, useState, type ComponentType } from 'react';
import * as subset from './lucideSubset';

let loaded: Record<string, any> | null = null;
let loading: Promise<Record<string, any>> | null = null;
const loadFull = () => loading ??= import('lucide-react/dist/esm/lucide-react.mjs').then(module => (loaded = module as any));
const lazy = new Map<string, ComponentType<any>>();

function lazyIcon(name: string) {
  let component = lazy.get(name);
  if (!component) {
    component = (props: any) => {
      const [, ready] = useState(0);
      useEffect(() => { if (!loaded) void loadFull().then(() => ready(1)); }, []);
      const real = loaded?.[name] ?? loaded?.HelpCircle;
      return real ? createElement(real, props) : null;
    };
    (component as any).displayName = name;
    lazy.set(name, component);
  }
  return component;
}

function lookup(own: Record<string, any>) {
  return new Proxy(own, {
    get(target, name) {
      if (typeof name !== 'string') return Reflect.get(target, name);
      return target[name] ?? loaded?.[name] ?? (/^[A-Z]/.test(name) ? lazyIcon(name) : undefined);
    },
  });
}

export const LucideIcons: Record<string, any> = lookup({ ...subset });
export const icons: Record<string, any> = lookup({ ...subset.icons });

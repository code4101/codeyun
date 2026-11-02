/** A stand-in for an export that is only ever called (`X.open(...)`, `fn(...)`), loaded on first use.
 * Lets the canvas start without downloading windows it never opens (AI, settings, export...). */
export function lazyExport(load: () => Promise<Record<string, any>>, name: string): any {
  let module: Promise<Record<string, any>> | undefined;
  const target = () => (module ??= load().catch(error => { module = undefined; throw error; })).then(value => value[name]);
  return new Proxy(function codeyunLazyExport() {}, {
    apply: (_target, self, args) => target().then(value => value.apply(self, args)),
    get: (_target, key) => key === 'then' ? undefined : (...args: unknown[]) => target().then(value => value[key](...args)),
  });
}

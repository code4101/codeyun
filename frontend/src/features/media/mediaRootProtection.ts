let protectedNames = new Set<string>();

export function configureProtectedMediaRoots(names: Iterable<string>) {
  protectedNames = new Set(names);
}

export function isProtectedMediaRoot(name: string) {
  return protectedNames.has(name);
}

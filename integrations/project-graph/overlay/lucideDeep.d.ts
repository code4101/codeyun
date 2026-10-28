/** The lucide subset and lazy loader import package files by path (bypassing the
 * `lucide-react` alias); they carry the package's own types. */
declare module 'lucide-react/dist/esm/lucide-react.mjs' {
  export * from 'lucide-react';
}
declare module 'lucide-react/dist/esm/icons/*' {
  const icon: import('lucide-react').LucideIcon;
  export default icon;
}
declare module 'lucide-react/dist/esm/createLucideIcon.mjs' {
  export { createLucideIcon as default } from 'lucide-react';
}
declare module 'lucide-react/dist/esm/Icon.mjs' {
  export { Icon as default } from 'lucide-react';
}
declare module 'lucide-react/dist/esm/context.mjs' {
  export { LucideProvider, useLucideContext } from 'lucide-react';
}
declare module 'codeyun-lowlight/lib/index.js' {
  export { createLowlight } from 'lowlight';
}
declare module 'codeyun-lowlight/lib/common.js' {
  export { common as grammars } from 'lowlight';
}
declare module 'codeyun-lowlight/lib/all.js' {
  export { all as grammars } from 'lowlight';
}

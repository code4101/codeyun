import { createRoot } from 'react-dom/client';
import { useLayoutEffect, type ReactNode } from 'react';
import { Provider } from 'jotai';
import i18next from 'i18next';
import { initReactI18next } from 'react-i18next';
import type { Value } from 'platejs';
import { store } from '@/state';
import PlateDocumentEditor from './PlateDocumentEditor';
import { connectConversationHost, publishAgentCapability, publishConversationStatuses } from './plateConversationKit';
import { setImageUploader } from './plateImageKit';
import { setHostImagePreviews } from './plateImageUploads';
import '@/css/index.css';

const channel = 'codeyun.plate';
const session = new URLSearchParams(location.search).get('session');
const send = (type: string, payload?: unknown) => parent.postMessage({ channel, version: 1, session, type, payload }, location.origin);
const root = createRoot(document.getElementById('root')!);
let generation = 0;
let flushValue: (() => void) | undefined;
let organizeValue: ((identity: { contentKey?: string; loadId?: number }) => { changed: boolean; organized: number; skipped: number }) | undefined;
let readSnapshot: (() => PlateSnapshot | null) | undefined;
let waitForImages: (() => Promise<void>) | undefined;
let identity: { contentKey: string; loadId: number; readonly: boolean } | undefined;
/** Explicit draft submissions awaiting the host's correlated 'submit-result'. */
const submissions = new Map<string, { resolve: (result: { notice?: string }) => void; reject: (error: Error) => void; timer: ReturnType<typeof setTimeout> }>();
connectConversationHost({
  requestCapability: () => send('agent-capability-request'),
  submit: draft => new Promise<{ notice?: string }>((resolve, reject) => {
    if (!identity || identity.readonly) { reject(new Error('当前正文为只读')); return; }
    // Publish the value first so the host saves exactly what is submitted.
    flushValue?.();
    const id = crypto.randomUUID();
    // Not a failure verdict: the server may still finish; resubmitting reuses the draft id key.
    const timer = setTimeout(() => { submissions.delete(id); reject(new Error('提交结果未知；草稿已保留，可再次提交（不会重复创建）')); }, 90000);
    submissions.set(id, { resolve, reject, timer });
    parent.postMessage({ channel, version: 1, session, type: 'submit-draft', id,
      payload: { ...draft, contentKey: identity.contentKey, loadId: identity.loadId } }, location.origin);
  }),
});
/** Image uploads awaiting the host's correlated 'image-uploaded'. */
const uploads = new Map<string, { resolve: (url: string) => void; reject: (error: Error) => void; timer: ReturnType<typeof setTimeout> }>();
setImageUploader(dataUrl => new Promise<string>((resolve, reject) => {
  const id = crypto.randomUUID();
  const timer = setTimeout(() => { uploads.delete(id); reject(new Error('图片上传超时')); }, 120000);
  uploads.set(id, { resolve, reject, timer });
  parent.postMessage({ channel, version: 1, session, type: 'upload-image', id, payload: { dataUrl } }, location.origin);
}), reason => send('image-upload-failed', { reason }));
/** Synchronous same-origin snapshot contract for the shared Plate frame controller.
 * Unload handlers cannot wait for postMessage, so the host calls
 * `window.codeyunPlateSnapshot(session)` and gets the full current Plate tree
 * with the load identity it belongs to; a wrong session or a read-only load
 * yields null. The value is a JSON copy, never a live editor object. */
interface PlateSnapshot { value: unknown[]; contentKey: string; loadId: number; markdown?: string }
const frameApi = window as Window & {
  codeyunPlateSnapshot?: (requestSession: string) => PlateSnapshot | null;
  codeyunPlateWaitForImages?: (requestSession: string) => Promise<void> | undefined;
};
frameApi.codeyunPlateSnapshot = requestSession => requestSession === session ? readSnapshot?.() ?? null : null;
frameApi.codeyunPlateWaitForImages = requestSession => requestSession === session ? waitForImages?.() : undefined;
// A ready bridge is not a painted editor. Reveal only after the themed content
// commits, so a freshly mounted iframe cannot expose its default light surface.
function Presented({ children, loadId }: { children: ReactNode; loadId: number }) {
  useLayoutEffect(() => { send('presented', { loadId }); }, [loadId]);
  return children;
}
async function boot() {
  if (parent === window || !session) throw new Error('请从文档编辑器打开');
  await i18next.use(initReactI18next).init({ lng: 'zh_CN', defaultNS: '', resources: { zh_CN: (await import('@/locales/zh_CN.yml')).default } });
  // No canvas services, workspace, keyboard bindings or filesystem are started here.
  document.documentElement.style.colorScheme = 'light';
  window.addEventListener('message', event => {
    const message = event.data;
    if (event.source !== parent || event.origin !== location.origin || message?.channel !== channel || message.version !== 1 || message.session !== session) return;
    if (message.type === 'theme') {
      const theme = message.payload;
      document.documentElement.style.colorScheme = theme.dark ? 'dark' : 'light';
      document.documentElement.classList.toggle('dark', Boolean(theme.dark));
      // This entry does not start upstream Themes. Supply the interaction tokens
      // used by Plate selection, caret and focus rings as well as surface colors.
      for (const [name, color] of Object.entries({ background: theme.background, foreground: theme.text,
        primary: theme.text, 'primary-foreground': theme.background, ring: theme.text, brand: theme.text,
        card: theme.panel, 'card-foreground': theme.text, popover: theme.panel, 'popover-foreground': theme.text,
        muted: theme.panel, accent: theme.panel, 'accent-foreground': theme.text, border: theme.border, input: theme.border })) document.documentElement.style.setProperty(`--${name}`, String(color));
      return;
    }
    if (message.type === 'gai-status') {
      publishConversationStatuses(Array.isArray(message.payload) ? message.payload : []);
      return;
    }
    if (message.type === 'image-previews') {
      setHostImagePreviews(message.payload ?? {});
      return;
    }
    if (message.type === 'agent-capability') {
      // null: the host could not determine it (offer retry); otherwise a server answer.
      const value = message.payload?.canSubmit;
      publishAgentCapability(value === null || value === undefined ? null : Boolean(value));
      return;
    }
    if (message.type === 'submit-result') {
      const pending = submissions.get(message.id);
      if (!pending) return;
      clearTimeout(pending.timer); submissions.delete(message.id);
      if (message.payload?.error) pending.reject(new Error(String(message.payload.error)));
      else pending.resolve({ notice: message.payload?.notice ? String(message.payload.notice) : undefined });
      return;
    }
    if (message.type === 'image-uploaded') {
      const pending = uploads.get(message.id);
      if (!pending) return;
      clearTimeout(pending.timer); uploads.delete(message.id);
      if (message.payload?.url) pending.resolve(String(message.payload.url));
      else pending.reject(new Error(String(message.payload?.error || '图片上传失败')));
      return;
    }
    if (message.type === 'organize') {
      try {
        if (!organizeValue) throw new Error('正文编辑器尚未就绪');
        const result = organizeValue(message.payload || {});
        flushValue?.();
        parent.postMessage({ channel, version: 1, session, type: 'organized', id: message.id, payload: result }, location.origin);
      } catch (error) {
        parent.postMessage({ channel, version: 1, session, type: 'organized', id: message.id, payload: { error: String(error) } }, location.origin);
      }
      return;
    }
    if (message.type === 'flush') {
      // Slate callbacks can lag the final keystroke. Send its current public
      // value before acknowledging a mode switch or document save.
      flushValue?.();
      parent.postMessage({ channel, version: 1, session, type: 'flushed', id: message.id }, location.origin);
      return;
    }
    if (message.type === 'focus') { focusStart(generation); return; }
    if (message.type !== 'load') return;
    try {
      const { value, markdown, readOnly, contentKey, loadId, focus, baseUrl, hideToolbar } = message.payload;
      const markdownMode = typeof markdown === 'string';
      // Resolve Markdown links and images as they would on the host's document page.
      document.querySelector('base')?.remove();
      if (markdownMode && typeof baseUrl === 'string' && new URL(baseUrl).origin === location.origin) {
        const base = document.createElement('base');
        base.href = baseUrl;
        document.head.prepend(base);
      }
      document.documentElement.classList.toggle('codeyun-markdown-body', markdownMode);
      if (!markdownMode && (!Array.isArray(value) || !value.length)) throw new Error('Plate 正文格式无效');
      const readonly = Boolean(readOnly);
      let lastValue = JSON.stringify(value);
      let serializeMarkdown: (() => string) | undefined;
      const currentGeneration = ++generation;
      flushValue = undefined;
      organizeValue = undefined;
      readSnapshot = undefined;
      waitForImages = undefined;
      identity = { contentKey, loadId, readonly };
      const emitValue = (next: Value) => {
        if (readonly || currentGeneration !== generation) return;
        const serialized = JSON.stringify(next);
        if (serialized === lastValue) return;
        lastValue = serialized;
        send('change', { ...(markdownMode ? { markdown: serializeMarkdown?.() } : { value: next }), contentKey, loadId });
      };
      root.render(<Provider store={store}><Presented key={currentGeneration} loadId={loadId}><PlateDocumentEditor value={markdownMode ? markdown : value as Value} markdown={markdownMode} readOnly={readonly} hideToolbar={hideToolbar === true}
        onReady={(getValue, organize, getMarkdown, waitForImageUploads) => {
          if (!readonly) waitForImages = waitForImageUploads;
          const baseline = markdownMode ? getMarkdown() : undefined;
          if (markdownMode) {
            lastValue = JSON.stringify(getValue());
            serializeMarkdown = () => {
              const current = getMarkdown();
              return current === baseline ? markdown : current;
            };
          }
          organizeValue = identity => {
            if (currentGeneration !== generation || readonly || identity.contentKey !== contentKey || identity.loadId !== loadId) throw new Error('正文已切换或不可编辑');
            return organize();
          };
          flushValue = () => emitValue(getValue());
          readSnapshot = () => {
            if (currentGeneration !== generation || readonly) return null;
            return { value: markdownMode ? [] : JSON.parse(JSON.stringify(getValue())), contentKey, loadId,
              markdown: serializeMarkdown?.() };
          };
        }} onChange={emitValue} /></Presented></Provider>);
      // Host asked for the caret (entering edit mode): focus the editor at its first block start.
      if (focus && !readonly) focusStart(currentGeneration);
    } catch (error) { send('error', { message: String(error) }); }
  });
  // Plate's value callback can lag native text input until the next editor
  // event. Publish shortly after input (deduplicated by emitValue) so normal
  // autosave sees it; timers, not animation frames, because hidden or
  // background frames may never paint. Unloads use the synchronous snapshot.
  let inputTimer: ReturnType<typeof setTimeout> | undefined;
  document.addEventListener('keydown', event => {
    if (!document.documentElement.classList.contains('codeyun-markdown-body') || event.isComposing) return;
    if (event.key === 'Escape' && !event.defaultPrevented) send('cancel-markdown');
    if ((event.ctrlKey || event.metaKey) && (event.key === 'Enter' || event.key.toLowerCase() === 's')) {
      event.preventDefault();
      send('save-markdown');
    }
  });
  const publishInput = () => {
    clearTimeout(inputTimer);
    inputTimer = setTimeout(() => flushValue?.(), 30);
  };
  // Slate handles most edits in beforeinput (preventing the native input event).
  for (const type of ['beforeinput', 'input', 'keyup', 'compositionend', 'paste', 'cut', 'drop']) document.addEventListener(type, publishInput, true);
  window.addEventListener('pagehide', () => flushValue?.());
  send('ready');
  /** Caret at the first block start of the editable editor rendered for `target`. */
  function focusStart(target: number) {
    setTimeout(() => {
      const element = document.querySelector<HTMLElement>('[contenteditable="true"]');
      if (!element || target !== generation) return;
      element.focus();
      const range = document.createRange(); range.setStart(element.querySelector('[data-slate-node="text"]') ?? element, 0); range.collapse(true);
      const selection = getSelection(); selection?.removeAllRanges(); selection?.addRange(range);
    }, 0);
  }
}
boot().catch(error => send('error', { message: String(error) }));

import { defineAsyncComponent, defineComponent, h, type AsyncComponentLoader } from 'vue';

/** 子视图的下载、超时与错误留在自身区域，避免祖先 Suspense 遮住整个工作台。 */
export function asyncWorkspaceComponent(loader: AsyncComponentLoader, label: string) {
  return defineAsyncComponent({
    loader,
    suspensible: false,
    delay: 0,
    timeout: 30_000,
    loadingComponent: defineComponent(() => () => h('div', { role: 'status' }, `正在加载${label}…`)),
    errorComponent: defineComponent(() => () => h('div', { role: 'alert' }, [
      `${label}加载失败 `,
      h('button', { type: 'button', onClick: () => window.location.reload() }, '重新加载'),
    ])),
  });
}

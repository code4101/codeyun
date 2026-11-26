import React, { useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import { ImageGalleryWorkspace } from '@/features/media/components/ImageGalleryWorkspace';
import { showGalleryMessage } from '@/features/media/galleryMessage';
import type { ReactRouteServices } from '@/router/reactRoute';
import { createDeviceBrowser } from './deviceBrowserController';
import { DeviceDirectoryBrowser } from './DeviceDirectoryBrowser';
import { DeviceFilePreview } from './DeviceFilePreview';
import styles from './deviceBrowserView.module.css';

type Browser = ReturnType<typeof createDeviceBrowser>;
export type BrowserScope = ReturnType<Browser['getSnapshot']>['scope'];
type BrowserOptions = Parameters<typeof createDeviceBrowser>[0];

interface Extensions {
  attach?: (browser: Browser | null) => void;
  onScope?: (scope: BrowserScope) => void;
  toolbarAfter?: (scope: BrowserScope) => ReactNode;
  directoryAfter?: (scope: BrowserScope) => ReactNode;
}

export default function DeviceBrowserView(props: BrowserOptions & Extensions & {
  account: ReactRouteServices['account'];
}) {
  const { account, external, route, fixedDeviceId, fixedRootPath } = props;
  const latest = useRef(props);
  latest.current = props;
  const [browser, setBrowser] = useState<Browser | null>(null);
  const current = useRef<Browser | null>(null);
  const externallyControlled = Boolean(external);

  useLayoutEffect(() => {
    const generation = account.getGeneration();
    const session = createDeviceBrowser(latest.current);
    current.current = session;
    latest.current.attach?.(session);
    setBrowser(session);
    void session.start();

    const stop = () => {
      if (current.current !== session) return;
      current.current = null;
      latest.current.attach?.(null);
      session.dispose();
    };
    const unsubscribe = account.subscribe(() => {
      if (account.getGeneration() !== generation) stop();
    });
    return () => { unsubscribe(); stop(); };
  }, [account, externallyControlled, fixedDeviceId, fixedRootPath]);

  useLayoutEffect(() => {
    if (external) current.current?.update(external.state);
    if (route) current.current?.setRoute(route);
  }, [external, route]);

  return browser && <BrowserSession browser={browser} onScope={props.onScope} toolbarAfter={props.toolbarAfter}
    directoryAfter={props.directoryAfter} />;
}

function BrowserSession({ browser, onScope, toolbarAfter, directoryAfter }: Extensions & { browser: Browser }) {
  const view = useSyncExternalStore(browser.subscribe, browser.getSnapshot);
  useLayoutEffect(() => { onScope?.(view.scope); }, [view.scope, onScope]);
  const directory = view.directory && <DeviceDirectoryBrowser model={view.directory} directoryAfter={directoryAfter?.(view.scope)} />;
  const galleryInput = view.gallery && {
    ...view.gallery,
    controlsAfter: toolbarAfter?.(view.scope),
  };

  return <div className={`device-file-page ${styles.page}`}>
    {view.empty ? <section className={styles.empty}>
      <div className={styles.badge}>{view.empty.badge}</div>
      <h2>{view.empty.title}</h2>
      <p>{view.empty.description}</p>
      <div className={styles.emptyActions}>
        <button type="button" disabled={view.empty.loading} onClick={browser.handleEmptyAction}>{view.empty.action}</button>
      </div>
    </section> : <section className={`${styles.browser}${view.emptyDirectory ? ` ${styles.emptyDirectory}` : ''}`}
      aria-busy={view.loading || undefined}>
      {view.browser && <section className={styles.media}>
        {directory && galleryInput && <div className={styles.actions}>
          <button type="button" className={styles.toggle} onClick={() => browser.updateSidebar(!view.sidebar)}>
            {view.sidebar ? '收起边栏和目录' : '展开边栏和目录'}
          </button>
        </div>}
        {galleryInput ? <ImageGalleryWorkspace input={galleryInput} attach={browser.attachGallery}
          top={galleryInput.showGalleryTop ? directory : null}
          output={{ setSidebar: browser.updateSidebar, setSortProgram: () => {}, updateMediaMetadata: browser.updateMediaMetadata,
            notify: showGalleryMessage }} />
          : directory && <section className={styles.directory}>
            {directory}
            <div className={styles.emptyMedia}>{view.emptyText}</div>
          </section>}
      </section>}
      {view.loading && <div className={styles.loading} role="status" aria-label="正在读取目录" />}
    </section>}
    {view.preview && <DeviceFilePreview {...view.preview} close={browser.closePreview} />}
  </div>;
}

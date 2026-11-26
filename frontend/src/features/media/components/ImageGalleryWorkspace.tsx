import React, { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createGalleryWorkspace, type GalleryWorkspaceInput } from './galleryWorkspaceController';
import { GalleryWorkspaceView, type GalleryWorkspaceViewProps } from './galleryWorkspaceViews';

export type ImageGalleryHandle = Pick<ReturnType<typeof createGalleryWorkspace>, 'openMediaClip'>;
type GalleryOutput = Parameters<typeof createGalleryWorkspace>[1];

export function ImageGalleryWorkspace({ input, output, top, attach }: {
  input: GalleryWorkspaceInput;
  output: Omit<GalleryOutput, 'render'>;
  top?: ReactNode;
  attach: (handle: ImageGalleryHandle | null) => void;
}) {
  const latest = useRef({ input, output, attach });
  latest.current = { input, output, attach };
  const [view, setView] = useState<GalleryWorkspaceViewProps | null>(null);
  const controller = useRef<ReturnType<typeof createGalleryWorkspace> | null>(null);

  useLayoutEffect(() => {
    const current = createGalleryWorkspace(latest.current.input, {
      render: setView,
      setSidebar: value => latest.current.output.setSidebar(value),
      setSortProgram: value => latest.current.output.setSortProgram(value),
      updateMediaMetadata: (id, metadata) => latest.current.output.updateMediaMetadata(id, metadata),
      notify: (type, message) => latest.current.output.notify(type, message),
    });
    controller.current = current;
    latest.current.attach(current);
    return () => {
      latest.current.attach(null);
      controller.current = null;
      current.dispose();
    };
  }, []);

  useLayoutEffect(() => { controller.current?.update(input); }, [input]);
  return <div className="workspace-views-host" style={{ display: 'contents' }}>
    {view && <GalleryWorkspaceView {...view} top={top} />}
  </div>;
}

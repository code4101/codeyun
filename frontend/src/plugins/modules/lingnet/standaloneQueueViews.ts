function missingReactQueueView(): never {
  throw new Error('CodeYun 的队列视图需要由 React 会话宿主提供')
}

// The standalone Lingnet package supplies its own Vue views for this import.
// CodeYun keeps a failing boundary so a missing React slot cannot hide in a legacy fallback.
export {
  missingReactQueueView as standaloneQueuedMessage,
  missingReactQueueView as standaloneSessionQueue,
}

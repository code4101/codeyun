function missingMessageImageView(): never {
  throw new Error('CodeYun 的消息图片需要由 React 会话宿主提供')
}

export { missingMessageImageView as standaloneMessageImagePreview, missingMessageImageView as standaloneMessageImageViewer }

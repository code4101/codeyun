function missingMessageMetric(): never {
  throw new Error('CodeYun 的消息用量明细需要由 React 会话宿主提供')
}

export { missingMessageMetric as standaloneMessagePrice, missingMessageMetric as standaloneQuestionSize }

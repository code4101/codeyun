export function standaloneMessageFeedback(): never {
  throw new Error('CodeYun 的消息反馈栏需要由 React 会话宿主提供')
}

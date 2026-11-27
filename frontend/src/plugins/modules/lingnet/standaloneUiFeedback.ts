export function standaloneUiFeedback(): never {
  throw new Error('CodeYun 的会话提示需要由 React 会话宿主提供')
}

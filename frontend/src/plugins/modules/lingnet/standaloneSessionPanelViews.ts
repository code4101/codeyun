function missingSessionPanel(): never {
  throw new Error('CodeYun 的会话面板需要由 React 会话宿主提供')
}

export {
  missingSessionPanel as standaloneSessionDocuments,
  missingSessionPanel as standaloneSkills,
  missingSessionPanel as standaloneMemory,
  missingSessionPanel as standaloneSessionMemos,
  missingSessionPanel as standaloneSessionExcerpts,
  missingSessionPanel as standaloneSessionContext,
  missingSessionPanel as standaloneSessionAgents,
  missingSessionPanel as standaloneSideQuestions,
  missingSessionPanel as standaloneDeviceMessages,
}

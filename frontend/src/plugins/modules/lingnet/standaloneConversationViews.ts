function missingConversationView(): never {
  throw new Error('CodeYun 的会话控件需要由 React 会话宿主提供')
}

export {
  missingConversationView as standaloneAttachmentAction,
  missingConversationView as standaloneQueueAction,
  missingConversationView as standalonePermissionMode,
  missingConversationView as standaloneSendAction,
  missingConversationView as standaloneGoalStatus,
  missingConversationView as standaloneHistoryEarlier,
  missingConversationView as standaloneHistoryLoading,
  missingConversationView as standaloneMessageFailure,
  missingConversationView as standaloneTerminalComposer,
  missingConversationView as standaloneSidebarMenu,
  missingConversationView as standaloneNewSessionButton,
  missingConversationView as standaloneFolderDirectory,
  missingConversationView as standaloneFolderPermissions,
  missingConversationView as standaloneSessionPlacement,
  missingConversationView as standaloneSidebarSettings,
  missingConversationView as standaloneSessionTriggers,
  missingConversationView as standaloneTurnStyle,
  missingConversationView as standalonePermissionCard,
  missingConversationView as standaloneConversationDirectory,
  missingConversationView as standaloneContextMeter,
  missingConversationView as standaloneModelConfiguration,
  missingConversationView as standaloneExecutionStep,
  missingConversationView as standaloneTranscriptNavigation,
  missingConversationView as standaloneDraftImagePreview,
}

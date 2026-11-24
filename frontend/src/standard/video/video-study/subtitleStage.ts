export type SubtitleStage = 'unprocessed' | 'provisional' | 'complete'

export const subtitleStageLabels: Record<SubtitleStage, string> = {
  unprocessed: '字幕尚未分析',
  provisional: '画面字幕待校验',
  complete: '字幕工作已完成',
}

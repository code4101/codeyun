export type SubtitleStage = 'unprocessed' | 'provisional' | 'complete'

export const subtitleStageLabels: Record<SubtitleStage, string> = {
  unprocessed: '字幕尚未分析',
  provisional: '画面字幕校验中',
  complete: '字幕工作已完成',
}

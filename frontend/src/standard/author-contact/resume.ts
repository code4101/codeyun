export interface ResumeEntry {
  id: string
  time: number
  date: string
  tick: string
  title: string
  context: string
  paragraphs: string[]
  highlights?: string[]
  tags: string[]
}

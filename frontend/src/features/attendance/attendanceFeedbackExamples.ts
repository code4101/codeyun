/**
 * 考勤问卷“修正需求”的填写示例，按所选课程体系给出。
 *
 * 示例只示范如何写清课次/周次、数据项和实际情况，不代表学员完成事实，
 * 也不预填输入框；学员仍可自由表达。课程体系按课程名关键词识别，
 * 与考勤后端的 A/B/C 分类一致：禅宗/修道班为 B 类按周统计，
 * 念住闯关为 C 类，觉观/念住月课为 A 类，梵呗为每日课。
 */
export type AttendanceFeedbackCourseKind = 'a' | 'b' | 'c' | 'fanbei' | 'unknown'

export function resolveAttendanceFeedbackCourseKind(courseName: unknown): AttendanceFeedbackCourseKind {
  const name = String(courseName ?? '').trim()
  if (!name) {
    return 'unknown'
  }
  if (name.includes('禅宗') || name.includes('修道班')) {
    return 'b'
  }
  if (name.includes('闯关')) {
    return 'c'
  }
  if (name.includes('梵呗')) {
    return 'fanbei'
  }
  if (name.includes('觉观') || name.includes('念住')) {
    return 'a'
  }
  return 'unknown'
}

const EXAMPLES: Record<AttendanceFeedbackCourseKind, string> = {
  // B 类按周统计，各阶每周课数不同、新课首周共学通常1次：写明周次和共学次数，
  // 并区分“已成功打卡但未统计”与“已参加但漏点打卡”。
  b: '例如“第1周视频已准时看完；共学打卡已满1次，但未统计”，或“第1周参加了共学但漏点打卡，咨询能否补打”',
  a: '例如“第3课当堂看完，但显示未完成”，或“前3天打卡都已成功提交，但只统计2次”',
  fanbei: '例如“第2课当堂看完，但显示未完成”，或“前3天打卡都已成功提交，但只统计2次”',
  c: '例如“第2课已看完回放，但显示未完成”，或“打卡已成功提交，但没有统计”',
  unknown: '请先选择课程，再写清课次或周次、哪项数据（视频或打卡）以及实际情况',
}

export function attendanceFeedbackCorrectionExample(courseName: unknown): string {
  return EXAMPLES[resolveAttendanceFeedbackCourseKind(courseName)]
}

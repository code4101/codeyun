import { onBeforeUnmount, ref, watch, type Ref } from 'vue'

/** 页面自带 AI 会话（如读论文）时收起全站反馈气泡，免得两个右下角按钮叠在一起。 */
export const feedbackHidden = ref(false)

export function useHideFeedback(when: Ref<boolean>) {
  watch(when, v => { feedbackHidden.value = v }, { immediate: true })
  onBeforeUnmount(() => { feedbackHidden.value = false })
}

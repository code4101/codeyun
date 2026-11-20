import { ref } from 'vue'

// 全站共用一个联系弹窗，首页与用户菜单只负责触发，不复制联系方式。
export const authorContactVisible = ref(false)
export function openAuthorContact() { authorContactVisible.value = true }

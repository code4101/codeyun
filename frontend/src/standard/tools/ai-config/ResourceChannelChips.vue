<script setup lang="ts">
import { ref } from 'vue'
import { useSortableList } from '@/utils/useSortableList'

interface ChannelChip {
  providerId: string
  label: string
  available: boolean
}

const props = defineProps<{
  channels: ChannelChip[]
  sortable: boolean
}>()

const emit = defineEmits<{
  select: [providerId: string]
  reorder: [providerIds: string[]]
}>()

const listRef = ref<HTMLElement | null>(null)

// 行内拖动即该模型的渠道优先级，松手由父组件保存
useSortableList({
  listRef,
  getDeps: () => [props.sortable, props.channels.map(channel => channel.providerId).join('|')] as const,
  isEnabled: () => props.sortable && props.channels.length > 1,
  handle: '.resource-channel-chip',
  draggable: '.resource-channel-chip',
  ghostClass: 'resource-channel-ghost',
  onReorder: (oldIndex, newIndex) => {
    const ids = props.channels.map(channel => channel.providerId)
    const [moved] = ids.splice(oldIndex, 1)
    ids.splice(newIndex, 0, moved)
    emit('reorder', ids)
  },
})
</script>

<template>
  <div ref="listRef" class="resource-channel-chips">
    <button
      v-for="channel in channels"
      :key="channel.providerId"
      type="button"
      class="resource-channel-chip"
      :class="{ 'is-unavailable': !channel.available }"
      :title="channel.available ? channel.label : `${channel.label}（不可用）`"
      @click="emit('select', channel.providerId)"
    >{{ channel.label }}</button>
  </div>
</template>

<style scoped>
.resource-channel-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  width: max-content;
  max-width: 100%;
}

.resource-channel-chip {
  padding: 1px 7px;
  border: 1px solid rgba(203, 213, 225, 0.95);
  border-radius: 999px;
  background: #f8fafc;
  font: inherit;
  font-size: 12px;
  line-height: 18px;
  color: #334155;
  cursor: pointer;
  white-space: nowrap;
}

.resource-channel-chip:hover {
  border-color: rgba(14, 116, 144, 0.6);
  color: #0e7490;
}

.resource-channel-chip.is-unavailable {
  opacity: 0.4;
}

.resource-channel-ghost {
  opacity: 0.3;
}
</style>

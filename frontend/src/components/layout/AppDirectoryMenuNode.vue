<script setup lang="ts">
import { computed, type Component } from 'vue'
import {
  Box,
  Calendar,
  ChatDotRound,
  Document,
  Reading,
  MagicStick,
  Menu as IconMenu,
  Message,
  Monitor,
} from '@element-plus/icons-vue'
import systemSettingsIcon from './icons/system-settings.svg'

import type { AppDirectoryNode } from '@/features/access/appDirectory'
import { getDirectoryNodeEntryPath, isDirectorySubmenu } from '@/features/access/appDirectory'
import type { FeatureDirectoryMenuIcon } from '@/features/access/permissionRegistryTypes'

defineOptions({ name: 'AppDirectoryMenuNode' })

const props = defineProps<{
  node: AppDirectoryNode
}>()

const emit = defineEmits<{
  titleNavigate: [path: string, event: MouseEvent]
}>()

const iconComponents: Record<FeatureDirectoryMenuIcon, Component | string> = {
  home: IconMenu,
  tools: Box,
  ai: ChatDotRound,
  attendance: Calendar,
  game: MagicStick,
  notes: Document,
  research: Reading,
  cluster: Monitor,
  admin: systemSettingsIcon,
  contact: Message,
}

// 系统图标作为独立图片绘制，不再与相邻子菜单折叠动画共享内联 SVG 绘制状态。
// 旧权限缓存可能缺少 icon 元数据，因此继续按稳定的目录 key 兜底。
const menuIcon = computed(() => props.node.key === 'admin-tools'
  ? systemSettingsIcon
  : props.node.icon ? iconComponents[props.node.icon] : undefined)
const staticIconStyle = computed(() => typeof menuIcon.value === 'string'
  ? { maskImage: `url("${menuIcon.value}")`, WebkitMaskImage: `url("${menuIcon.value}")` }
  : undefined)

const handleTitleClick = (event: MouseEvent) => {
  if (props.node.disabled) return
  const path = getDirectoryNodeEntryPath(props.node)
  if (path) {
    emit('titleNavigate', path, event)
  }
}
</script>

<template>
  <template v-if="node.menuItemsInline">
    <el-menu-item :disabled="node.disabled"
      v-for="item in node.menuItems"
      :key="item.path"
      :index="item.path"
    >
      <el-icon v-if="menuIcon" class="directory-menu-icon" aria-hidden="true"><i v-if="typeof menuIcon === 'string'" class="directory-menu-static-icon" :style="staticIconStyle" /><component v-else :is="menuIcon" /></el-icon>
      <template #title>{{ item.title }}</template>
    </el-menu-item>
    <AppDirectoryMenuNode
      v-for="child in node.children"
      :key="child.key"
      :node="child"
      @title-navigate="(path, event) => emit('titleNavigate', path, event)"
    />
  </template>

  <el-sub-menu :disabled="node.disabled" v-else-if="isDirectorySubmenu(node)" :index="node.key">
    <template #title>
      <el-icon v-if="menuIcon" class="directory-menu-icon" aria-hidden="true"><i v-if="typeof menuIcon === 'string'" class="directory-menu-static-icon" :style="staticIconStyle" /><component v-else :is="menuIcon" /></el-icon>
      <span
        v-if="getDirectoryNodeEntryPath(node)"
        class="menu-submenu-route-title"
        @click.stop="handleTitleClick"
      >
        {{ node.title }}
      </span>
      <span v-else>{{ node.title }}</span>
    </template>
    <el-menu-item :disabled="node.disabled"
      v-for="item in node.menuItems.length > 1 ? node.menuItems : []"
      :key="item.path"
      :index="item.path"
    >
      {{ item.title }}
    </el-menu-item>
    <AppDirectoryMenuNode
      v-for="child in node.children"
      :key="child.key"
      :node="child"
      @title-navigate="(path, event) => emit('titleNavigate', path, event)"
    />
  </el-sub-menu>

  <el-menu-item :disabled="node.disabled" v-else-if="node.menuItems[0]" :index="node.menuItems[0].path">
    <el-icon v-if="menuIcon" class="directory-menu-icon" aria-hidden="true"><i v-if="typeof menuIcon === 'string'" class="directory-menu-static-icon" :style="staticIconStyle" /><component v-else :is="menuIcon" /></el-icon>
    <template #title>{{ node.menuItems[0].title }}</template>
  </el-menu-item>
</template>


<style scoped>
.directory-menu-icon { flex-shrink: 0; }
.directory-menu-static-icon { display: block; flex: 0 0 18px; width: 18px; height: 18px; background-color: currentColor; mask-size: contain; mask-repeat: no-repeat; mask-position: center; -webkit-mask-size: contain; -webkit-mask-repeat: no-repeat; -webkit-mask-position: center; }
</style>

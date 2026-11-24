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
  Setting,
} from '@element-plus/icons-vue'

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

const iconComponents: Record<FeatureDirectoryMenuIcon, Component> = {
  home: IconMenu,
  tools: Box,
  ai: ChatDotRound,
  attendance: Calendar,
  game: MagicStick,
  notes: Document,
  research: Reading,
  cluster: Monitor,
  admin: Setting,
  contact: Message,
}

const menuIcon = computed(() => props.node.icon ? iconComponents[props.node.icon] : undefined)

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
      :data-personal-nav-key="`path:${item.path}`" :data-personal-nav-title="item.title"
    >
      <el-icon v-if="menuIcon" class="directory-menu-icon" aria-hidden="true"><component :is="menuIcon" /></el-icon>
      <template #title>{{ item.title }}</template>
    </el-menu-item>
    <AppDirectoryMenuNode
      v-for="child in node.children"
      :key="child.key"
      :node="child"
      @title-navigate="(path, event) => emit('titleNavigate', path, event)"
    />
  </template>

  <el-sub-menu :disabled="node.disabled" v-else-if="isDirectorySubmenu(node)" :index="node.key"
    :data-personal-nav-key="`node:${node.key}`" :data-personal-nav-title="node.title">
    <template #title>
      <el-icon v-if="menuIcon" class="directory-menu-icon" aria-hidden="true"><component :is="menuIcon" /></el-icon>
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
      :data-personal-nav-key="`path:${item.path}`" :data-personal-nav-title="item.title"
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

  <el-menu-item :disabled="node.disabled" v-else-if="node.menuItems[0]" :index="node.menuItems[0].path"
    :data-personal-nav-key="`path:${node.menuItems[0].path}`" :data-personal-nav-title="node.menuItems[0].title">
    <el-icon v-if="menuIcon" class="directory-menu-icon" aria-hidden="true"><component :is="menuIcon" /></el-icon>
    <template #title>{{ node.menuItems[0].title }}</template>
  </el-menu-item>
</template>


<style scoped>
.directory-menu-icon { flex-shrink: 0; }
</style>

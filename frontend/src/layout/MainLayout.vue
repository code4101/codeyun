<script setup lang="ts">
import { ref, computed, nextTick, onBeforeUnmount, onMounted, watch } from 'vue';
import type { ComponentPublicInstance } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { useUiPresentation } from '@/router/useUiPresentation';
import { pendingNavigation } from '@/router/navigationPending';
import {
  buildVisibleAppDirectory,
  findDirectoryNodeByMenuPath,
  getDirectoryOpenKeys,
  isDirectorySubmenu,
} from '@/features/access/appDirectory';
import AppDirectoryMenuNode from '@/layout/components/AppDirectoryMenuNode.vue';
import {
  getMatchedMenuPath,
} from '@/router/pageRegistry';
import { useFeatureAccessStore } from '@/store/featureAccessStore';
import { startAccessContextRecovery } from '@/features/access/accessContextRecovery';
import { useUserStore } from '@/store/userStore';
import WorkbenchShell from '@/layout/components/WorkbenchShell.vue';
import WorkbenchPane from '@/layout/components/WorkbenchPane.vue';
import UserAvatar from '@/components/UserAvatar.vue';
import AuthorContactDialog from '@/features/author-contact/AuthorContactDialog.vue';
import { openAuthorContact } from '@/features/author-contact/useAuthorContact';
import { measureMenuEntryWidth } from './measureMenuEntryWidth';
import { accountMenuPath, filterPersonalNavigation, useNavigationPreferences } from './navigationPreferences';
import { ElMessage } from 'element-plus';
import { ArrowRight, Expand, Fold, SwitchButton, User, Message, Setting } from '@element-plus/icons-vue';

const route = useRoute();
const { showAppNavigation, ui } = useUiPresentation();
const router = useRouter();
const preferences = useNavigationPreferences();
const navigationMenu = ref<{ x: number; y: number; item?: { key: string; title: string } } | null>(null);
const navigationMenuRef = ref<HTMLElement>();
const menuScrollRef = ref<HTMLElement>();
const mainMenuRef = ref<ComponentPublicInstance>();
const menuOverflows = ref(false);

watch([menuScrollRef, mainMenuRef], ([viewport, menu], _previous, onCleanup) => {
  const content = menu?.$el;
  menuOverflows.value = false;
  if (!viewport || !(content instanceof HTMLElement)) return;
  const measure = () => { menuOverflows.value = content.offsetHeight > viewport.clientHeight; };
  const observer = new ResizeObserver(measure);
  observer.observe(viewport);
  observer.observe(content);
  measure();
  onCleanup(() => observer.disconnect());
}, { flush: 'post' });

const closeNavigationMenu = () => { navigationMenu.value = null; };
async function openNavigationMenu(event: MouseEvent) {
  if (!showAppNavigation.value || event.defaultPrevented) return;
  closeNavigationMenu();
  const target = event.target instanceof Element ? event.target : null;
  if (!target) return;
  const row = target.closest<HTMLElement>('.el-menu-item, .el-sub-menu__title');
  const entry = row?.matches('.el-sub-menu__title') ? row.parentElement : row;
  const key = entry?.dataset.personalNavKey;
  const title = entry?.dataset.personalNavTitle;
  const item = key && title && key !== `path:${accountMenuPath}` && userStore.isAuthenticated ? { key, title } : undefined;
  const isBackground = target === menuScrollRef.value || target === mainMenuRef.value?.$el || target === getAsideElement();
  if (row ? !item : !isBackground) return;
  if (item && preferences.error && !preferences.loaded) void preferences.request();
  event.preventDefault();
  navigationMenu.value = {
    x: event.clientX,
    y: event.clientY,
    item,
  };
  await nextTick();
  const menu = navigationMenuRef.value;
  if (!menu || !navigationMenu.value) return;
  navigationMenu.value.x = Math.max(4, Math.min(event.clientX, window.innerWidth - menu.offsetWidth - 4));
  navigationMenu.value.y = Math.max(4, Math.min(event.clientY, window.innerHeight - menu.offsetHeight - 4));
  menu.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus();
}
async function hidePersonalNavigation() {
  const item = navigationMenu.value?.item;
  if (!item || !preferences.loaded || preferences.busy) return;
  closeNavigationMenu();
  await preferences.request({ ...item, hidden: true });
  if (preferences.error) ElMessage.error(preferences.error);
}
function dismissNavigationMenu(event: PointerEvent) {
  if (!navigationMenuRef.value?.contains(event.target as Node)) closeNavigationMenu();
}
function hideNavigation() {
  closeNavigationMenu();
  // 只修改展示参数，保留当前资源和锚点；业务页面不重建。
  void router.replace({ path: route.path, query: { ...route.query, ui: '1' }, hash: route.hash });
}
watch(() => route.fullPath, closeNavigationMenu);
const featureAccessStore = useFeatureAccessStore();
const userStore = useUserStore();
let stopAccessRecovery: (() => void) | undefined;
watch(() => !featureAccessStore.isReady || Boolean(featureAccessStore.error), (needsRecovery) => {
  if (!needsRecovery) {
    stopAccessRecovery?.();
    stopAccessRecovery = undefined;
  } else if (!stopAccessRecovery && typeof window !== 'undefined') {
    stopAccessRecovery = startAccessContextRecovery({
      needsRecovery: () => !featureAccessStore.isReady || Boolean(featureAccessStore.error),
      reload: () => featureAccessStore.refreshContext(),
    });
  }
}, { immediate: true });
onBeforeUnmount(() => stopAccessRecovery?.());
const isCollapse = ref(false);
const isCompactViewport = ref(false);
const collapseForcedByCompactViewport = ref(false);
const isResizingAside = ref(false);
const asideRef = ref<HTMLElement | ComponentPublicInstance | null>(null);
const COLLAPSED_ASIDE_WIDTH = 64;
const MIN_EXPANDED_ASIDE_WIDTH = 200;
const MAX_EXPANDED_ASIDE_WIDTH = 420;
const COMPACT_VIEWPORT_MAX_WIDTH = 900;
const ASIDE_WIDTH_STORAGE_KEY = 'layout.mainAsideWidthPx';
const expandedAsideWidthPx = ref(MIN_EXPANDED_ASIDE_WIDTH);
const manualExpandedAsideWidthPx = ref<number | null>(null);
const asideWidth = computed(() => (
  isCollapse.value
    ? `${COLLAPSED_ASIDE_WIDTH}px`
    : `${(manualExpandedAsideWidthPx.value ?? expandedAsideWidthPx.value)}px`
));
let pendingAsideMeasureFrame = 0;
const menuRenderKey = ref(0);
const lastMenuPointerIntent = ref<{
  modified: boolean;
  time: number;
} | null>(null);

const toggleCollapse = () => {
  collapseForcedByCompactViewport.value = false;
  isCollapse.value = !isCollapse.value;
};

const syncCollapseForViewport = () => {
  const compact = window.innerWidth <= COMPACT_VIEWPORT_MAX_WIDTH;
  if (compact === isCompactViewport.value) {
    return;
  }

  isCompactViewport.value = compact;

  if (compact) {
    if (!isCollapse.value) {
      isCollapse.value = true;
      collapseForcedByCompactViewport.value = true;
    }
    return;
  }

  if (collapseForcedByCompactViewport.value) {
    isCollapse.value = false;
    collapseForcedByCompactViewport.value = false;
  }
};

const getExpandedAsideViewportMaxWidth = () => Math.min(
  MAX_EXPANDED_ASIDE_WIDTH,
  Math.max(MIN_EXPANDED_ASIDE_WIDTH, Math.floor(window.innerWidth * 0.72)),
);

const clampExpandedAsideWidth = (width: number) => Math.min(
  Math.max(Math.round(width), MIN_EXPANDED_ASIDE_WIDTH),
  getExpandedAsideViewportMaxWidth(),
);

const persistManualAsideWidth = (width: number | null) => {
  if (typeof window === 'undefined') {
    return;
  }

  if (width == null) {
    window.localStorage.removeItem(ASIDE_WIDTH_STORAGE_KEY);
    return;
  }

  window.localStorage.setItem(ASIDE_WIDTH_STORAGE_KEY, String(width));
};

const applyManualAsideWidth = (width: number) => {
  const nextWidth = clampExpandedAsideWidth(width);
  manualExpandedAsideWidthPx.value = nextWidth;
  persistManualAsideWidth(nextWidth);
};

const getAsideElement = () => {
  const rawAside = asideRef.value;
  if (!rawAside) {
    return null;
  }

  if (rawAside instanceof HTMLElement) {
    return rawAside;
  }

  const componentRoot = (rawAside as ComponentPublicInstance).$el;
  return componentRoot instanceof HTMLElement ? componentRoot : null;
};

const measureExpandedAsideWidth = () => {
  if (isCollapse.value || manualExpandedAsideWidthPx.value != null) {
    return;
  }

  const asideElement = getAsideElement();
  if (!asideElement) {
    return;
  }

  const menuEntries = Array.from(
    asideElement.querySelectorAll<HTMLElement>('.el-menu-item, .el-sub-menu__title'),
  ).filter((element) => element.offsetParent !== null);

  if (!menuEntries.length) {
    expandedAsideWidthPx.value = MIN_EXPANDED_ASIDE_WIDTH;
    return;
  }

  const contentWidth = menuEntries.reduce(
    (maxWidth, element) => Math.max(maxWidth, measureMenuEntryWidth(element)),
    0,
  );
  const nextWidth = Math.min(
    Math.max(contentWidth + 12, MIN_EXPANDED_ASIDE_WIDTH),
    getExpandedAsideViewportMaxWidth(),
  );

  expandedAsideWidthPx.value = nextWidth;
};

const scheduleAsideWidthMeasure = () => {
  if (typeof window === 'undefined') {
    return;
  }

  if (pendingAsideMeasureFrame) {
    window.cancelAnimationFrame(pendingAsideMeasureFrame);
  }

  pendingAsideMeasureFrame = window.requestAnimationFrame(() => {
    pendingAsideMeasureFrame = 0;
    void nextTick(() => {
      measureExpandedAsideWidth();
    });
  });
};

const visibleDirectory = computed(() => filterPersonalNavigation(buildVisibleAppDirectory({
  layout: featureAccessStore.flatItems,
  isAllowed: (permissionKey) => featureAccessStore.isAllowed(permissionKey),
  isAuthenticated: userStore.isAuthenticated,
  isAdmin: userStore.isAdmin,
}), preferences.hidden));

const mainDirectoryNodes = computed(() =>
  visibleDirectory.value.filter((node) => node.slot === 'main'),
);

const footerDirectoryNodes = computed(() =>
  visibleDirectory.value.filter((node) => node.slot === 'footer'),
);

const activeMenu = computed(() => {
  const matchedMenuPath = getMatchedMenuPath(route) ?? route.path;
  const matchedNode = findDirectoryNodeByMenuPath(visibleDirectory.value, matchedMenuPath);
  if (
    matchedNode
    && isDirectorySubmenu(matchedNode)
    && matchedNode.menuItems.some((item) => item.path === matchedMenuPath)
  ) {
    return matchedNode.key;
  }
  return matchedMenuPath;
});

const defaultOpeneds = computed(() => {
  const matchedMenuPath = getMatchedMenuPath(route) ?? route.path;
  return getDirectoryOpenKeys(mainDirectoryNodes.value, matchedMenuPath);
});
const handleLogout = () => {
  userStore.logout();
  router.push('/login');
};

const handleLogin = () => {
  router.push('/login');
};

function handleAccountCommand(command: string) {
  if (command === 'contact-author') openAuthorContact();
  else if (command === 'settings') void router.push('/system/my-account');
  else if (command === 'login') handleLogin();
  else if (command === 'logout') handleLogout();
}

// 兼容旧联系页链接：落到首页后打开弹窗，关闭不会留下空白页面。
watch(() => route.query.contact, (contact) => {
  if (contact !== 'author') return;
  openAuthorContact();
  const { contact: _, ...query } = route.query;
  void router.replace({ path: route.path, query, hash: route.hash });
}, { immediate: true });

const buildMenuRouteLocation = (path: string) => {
  const currentEntryId = Array.isArray(route.query.entry_id) ? route.query.entry_id[0] : route.query.entry_id;
  if (!path.startsWith('/cluster/')) {
    return { path };
  }
  return {
    path,
    query: currentEntryId ? { entry_id: currentEntryId } : {},
  };
};

const openMenuPathInNewTab = (path: string) => {
  window.open(router.resolve(buildMenuRouteLocation(path)).href, '_blank', 'noopener,noreferrer');
};

const navigateMenuPath = (path: string) => {
  const target = buildMenuRouteLocation(path);
  if (route.fullPath !== router.resolve(target).fullPath) {
    void router.push(target);
  }
};

const restoreMenuActiveState = () => {
  void nextTick(() => {
    menuRenderKey.value += 1;
  });
};

const recordMenuPointerIntent = (event: MouseEvent) => {
  if (!(event.target instanceof Element) || !event.target.closest('.el-menu-item')) {
    return;
  }
  lastMenuPointerIntent.value = {
    modified: event.ctrlKey || event.metaKey,
    time: Date.now(),
  };
};

const consumeMenuPointerIntent = () => {
  const intent = lastMenuPointerIntent.value;
  lastMenuPointerIntent.value = null;
  if (!intent || Date.now() - intent.time > 1500) {
    return null;
  }
  return intent;
};

const handleMenuSelect = (index: string) => {
  const intent = consumeMenuPointerIntent();
  if (intent?.modified) {
    openMenuPathInNewTab(index);
    restoreMenuActiveState();
    return;
  }
  navigateMenuPath(index);
};

const handleMenuTitleNavigate = (path: string, event?: MouseEvent) => {
  if (event?.ctrlKey || event?.metaKey) {
    openMenuPathInNewTab(path);
    return;
  }
  navigateMenuPath(path);
};

const resetAsideWidth = () => {
  manualExpandedAsideWidthPx.value = null;
  persistManualAsideWidth(null);
  scheduleAsideWidthMeasure();
};

const handleAsideResizeMove = (event: MouseEvent) => {
  applyManualAsideWidth(event.clientX);
};

const stopAsideResize = () => {
  if (!isResizingAside.value) {
    return;
  }
  isResizingAside.value = false;
  document.body.style.userSelect = '';
  window.removeEventListener('mousemove', handleAsideResizeMove);
  window.removeEventListener('mouseup', stopAsideResize);
};

const startAsideResize = (event: MouseEvent) => {
  if (isCollapse.value) {
    return;
  }

  event.preventDefault();
  isResizingAside.value = true;
  document.body.style.userSelect = 'none';
  window.addEventListener('mousemove', handleAsideResizeMove);
  window.addEventListener('mouseup', stopAsideResize);
};

const handleMenuStructureChange = () => {
  scheduleAsideWidthMeasure();
};

const handleWindowResize = () => {
  syncCollapseForViewport();
  if (manualExpandedAsideWidthPx.value != null) {
    manualExpandedAsideWidthPx.value = clampExpandedAsideWidth(manualExpandedAsideWidthPx.value);
    persistManualAsideWidth(manualExpandedAsideWidthPx.value);
    return;
  }
  scheduleAsideWidthMeasure();
};

onMounted(() => {
  syncCollapseForViewport();
  const rawStoredWidth = window.localStorage.getItem(ASIDE_WIDTH_STORAGE_KEY);
  if (rawStoredWidth) {
    const parsedWidth = Number(rawStoredWidth);
    if (Number.isFinite(parsedWidth)) {
      manualExpandedAsideWidthPx.value = clampExpandedAsideWidth(parsedWidth);
      persistManualAsideWidth(manualExpandedAsideWidthPx.value);
    } else {
      persistManualAsideWidth(null);
    }
  }
  scheduleAsideWidthMeasure();
  window.addEventListener('resize', handleWindowResize);
  window.addEventListener('pointerdown', dismissNavigationMenu);
  window.addEventListener('contextmenu', openNavigationMenu);
  window.addEventListener('resize', closeNavigationMenu);
  window.addEventListener('blur', closeNavigationMenu);
  window.addEventListener('scroll', closeNavigationMenu, true);
});

onBeforeUnmount(() => {
  stopAsideResize();
  if (pendingAsideMeasureFrame) {
    window.cancelAnimationFrame(pendingAsideMeasureFrame);
  }
  window.removeEventListener('resize', handleWindowResize);
  window.removeEventListener('pointerdown', dismissNavigationMenu);
  window.removeEventListener('contextmenu', openNavigationMenu);
  window.removeEventListener('resize', closeNavigationMenu);
  window.removeEventListener('blur', closeNavigationMenu);
  window.removeEventListener('scroll', closeNavigationMenu, true);
});

watch(
  [
    activeMenu,
    defaultOpeneds,
    isCollapse,
    showAppNavigation,
    () => featureAccessStore.loaded,
    () => userStore.isAuthenticated,
    () => userStore.isAdmin,
  ],
  () => {
    scheduleAsideWidthMeasure();
  },
  { flush: 'post', immediate: true },
);

watch(
  () => isCollapse.value,
  (collapsed) => {
    if (!collapsed && manualExpandedAsideWidthPx.value != null) {
      manualExpandedAsideWidthPx.value = clampExpandedAsideWidth(manualExpandedAsideWidthPx.value);
      persistManualAsideWidth(manualExpandedAsideWidthPx.value);
    }
  },
);

watch(
  () => route.path,
  () => {
    if (manualExpandedAsideWidthPx.value == null) {
      scheduleAsideWidthMeasure();
    }
  },
);
</script>

<template>
  <div class="common-layout" :data-ui="ui">
    <WorkbenchShell>
      <template #left>
      <el-aside
        v-show="showAppNavigation"
        ref="asideRef"
        :width="asideWidth"
        class="main-aside"
        :class="{ 'is-resizing': isResizingAside }"
      >
        <div class="aside-toolbar" :class="{ 'collapsed': isCollapse }">
            <button class="toggle-button" type="button" :aria-label="isCollapse ? '展开侧栏' : '收起侧栏'" :aria-expanded="!isCollapse" @click="toggleCollapse">
              <el-icon v-if="isCollapse"><Expand /></el-icon>
              <el-icon v-else><Fold /></el-icon>
            </button>
        </div>
        <div v-if="!featureAccessStore.isReady" class="navigation-loading" role="status">
          {{ featureAccessStore.error ? '导航加载失败，正在自动重试…' : '正在加载导航…' }}
        </div>
        <div ref="menuScrollRef" class="main-menu-scroll" :class="{ 'has-overflow': menuOverflows }">
          <el-menu
            ref="mainMenuRef"
            :key="menuRenderKey"
            :default-active="activeMenu"
            :default-openeds="defaultOpeneds"
            class="main-menu el-menu-vertical-demo"
            :collapse="isCollapse"
            @click.capture="recordMenuPointerIntent"
            @select="handleMenuSelect"
            @open="handleMenuStructureChange"
            @close="handleMenuStructureChange"
          >
            <AppDirectoryMenuNode
              v-for="node in mainDirectoryNodes"
              :key="node.key"
              :node="node"
              @title-navigate="handleMenuTitleNavigate"
            />
          </el-menu>
        </div>

        <el-menu
          v-if="footerDirectoryNodes.length"
          :key="`bottom-${menuRenderKey}`"
          :default-active="activeMenu"
          class="aside-bottom-menu el-menu-vertical-demo"
          :collapse="isCollapse"
          @click.capture="recordMenuPointerIntent"
          @select="handleMenuSelect"
        >
          <AppDirectoryMenuNode
            v-for="node in footerDirectoryNodes"
            :key="node.key"
            :node="node"
            @title-navigate="handleMenuTitleNavigate"
          />
        </el-menu>
        
        <div class="aside-account" :class="{ 'collapsed': isCollapse }">
          <el-dropdown trigger="click" placement="right-end" @command="handleAccountCommand">
            <button type="button" class="account-button" :aria-label="userStore.isAuthenticated ? `账号：${userStore.user?.username || '用户'}` : '用户菜单'">
              <UserAvatar v-if="userStore.isAuthenticated" :user="userStore.user" :size="28" />
              <span v-else class="account-avatar"><el-icon><User /></el-icon></span>
              <span v-if="!isCollapse" class="account-name">{{ userStore.isAuthenticated ? userStore.user?.username || '用户' : '用户' }}</span>
              <el-icon v-if="!isCollapse" class="account-chevron"><ArrowRight /></el-icon>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-if="userStore.isAuthenticated" command="settings" :icon="Setting">我的账号</el-dropdown-item>
                <el-dropdown-item v-else command="login" :icon="User">登录</el-dropdown-item>
                <el-dropdown-item command="contact-author" :icon="Message">联系作者</el-dropdown-item>
                <el-dropdown-item v-if="userStore.isAuthenticated" command="logout" divided :icon="SwitchButton">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
        <div
          v-if="!isCollapse"
          class="aside-resize-handle"
          title="拖拽调整侧边栏宽度，双击恢复自动宽度"
          @mousedown="startAsideResize"
          @dblclick.stop="resetAsideWidth"
        />
      </el-aside>
      </template>
      <WorkbenchPane class="page-shell-main" :scroll="route.meta.pageLayout === 'workspace' ? 'hidden' : 'auto'">
        <router-view v-slot="{ Component }">
          <Suspense :timeout="0">
            <component :is="Component" />
            <template #fallback>
              <div class="page-navigation-loading" role="status">
                <span class="page-navigation-spinner" aria-hidden="true"></span>
                <span>正在加载页面内容…</span>
              </div>
            </template>
          </Suspense>
        </router-view>
        <div v-if="pendingNavigation" class="page-navigation-loading" role="status" aria-live="polite">
          <span class="page-navigation-spinner" aria-hidden="true"></span>
          <span>正在加载页面…</span>
        </div>
      </WorkbenchPane>
    </WorkbenchShell>
    <AuthorContactDialog />
    <Teleport to="body">
      <div v-if="navigationMenu" ref="navigationMenuRef" class="navigation-context-menu"
        role="menu" aria-label="导航栏菜单"
        :style="{ left: `${navigationMenu.x}px`, top: `${navigationMenu.y}px` }"
        @contextmenu.prevent @keydown.esc.stop.prevent="closeNavigationMenu"
        @keydown.tab="closeNavigationMenu">
        <button v-if="navigationMenu.item" type="button" role="menuitem"
          :disabled="!preferences.loaded || preferences.busy" @click="hidePersonalNavigation">隐藏「{{ navigationMenu.item.title }}」</button>
        <button v-else type="button" role="menuitem" @click="hideNavigation">隐藏整个导航栏</button>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.page-shell-main { position: relative; }
.page-navigation-loading { position: absolute; inset: 0; z-index: 10; display: flex; align-items: center; justify-content: center; gap: 10px; background: var(--el-bg-color, #fff); color: var(--el-text-color-secondary, #606266); font-size: 14px; }
.page-navigation-spinner { width: 20px; height: 20px; border: 2px solid #d7dee8; border-top-color: var(--el-color-primary, #409eff); border-radius: 50%; animation: page-navigation-spin .9s linear infinite; }
@keyframes page-navigation-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .page-navigation-spinner { animation: none; } }
.navigation-loading { padding: 16px 12px; color: var(--el-text-color-secondary); font-size: 13px; line-height: 1.6; }
.navigation-context-menu { position: fixed; z-index: 10000; box-sizing: border-box; width: max-content; max-width: calc(100vw - 8px); padding: 4px; border: 1px solid #e4e7ed; border-radius: 6px; background: #fff; box-shadow: 0 4px 16px #0002; }
.navigation-context-menu button { width: 100%; padding: 8px 12px; border: 0; border-radius: 3px; background: transparent; color: #303133; text-align: left; cursor: pointer; }
.navigation-context-menu button:hover, .navigation-context-menu button:focus-visible { background: #ecf5ff; color: #409eff; outline: none; }
.common-layout {
  /* 旧内核忽略 dvh 时，仍需用视口高度约束整个工作台。 */
  height: 100vh;
  height: 100dvh;
  min-height: 100vh;
  min-height: 100dvh;
  display: flex;
  width: 100%; /* Ensure full width */
  overflow: hidden;
}
.el-aside {
  background-color: #f5f7fa;
  border-right: 1px solid #e6e6e6;
  transition: width 0.3s;
  overflow: hidden;
  flex-shrink: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.main-aside {
  min-height: 0;
  position: relative;
}

.main-aside.is-resizing {
  transition: none;
}

.aside-toolbar {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 12px;
  flex-shrink: 0;
  border-bottom: 1px solid #e6e6e6;
}

.aside-toolbar.collapsed {
  flex-direction: column-reverse;
  padding: 4px 0;
}

.toggle-button,
.account-button {
  display: flex;
  align-items: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #606266;
  font: inherit;
  cursor: pointer;
  text-decoration: none;
}

.toggle-button {
  width: 32px;
  height: 32px;
  padding: 0;
  margin-left: auto;
  justify-content: center;
  font-size: 20px;
  flex-shrink: 0;
}



.collapsed .toggle-button {
  margin-left: 0;
}

/* Touch devices have no hover exit: collapse-button tooltips can remain over
   the navigation. Keep the button in its own row, with a full touch target. */
@media (hover: none), (pointer: coarse) {
  .toggle-button {
    width: 44px;
    height: 44px;
  }
  .aside-resize-handle {
    display: none;
  }
}


.toggle-button:hover,
.account-button:hover {
  background: #e9eef5;
  color: var(--el-color-primary);
}

.toggle-button:focus-visible,
.account-button:focus-visible {
  outline: 2px solid var(--el-color-primary);
  outline-offset: -2px;
}

.aside-account {
  padding: 8px 12px;
  border-top: 1px solid #e6e6e6;
  flex-shrink: 0;
}

.aside-account :deep(.el-dropdown) {
  display: flex;
  min-width: 0;
}

.account-button {
  width: 100%;
  min-width: 0;
  gap: 8px;
  padding: 6px 4px;
  font-size: 14px;
}

.account-avatar {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  border-radius: 50%;
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
  font-size: 18px;
}

.account-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: left;
}

.account-chevron {
  flex-shrink: 0;
  color: #909399;
}

.collapsed .account-button {
  justify-content: center;
}

.main-menu-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  overscroll-behavior: contain;
  background: var(--el-menu-bg-color, var(--el-bg-color));
}

.main-menu-scroll.has-overflow::after {
  content: '';
  display: block;
  height: 20%;
}

.main-menu {
  border-right: none;
}

.aside-bottom-menu {
  border-right: none;
  border-top: 1px solid #e6e6e6;
  flex: 0 0 auto;
  overflow: hidden;
}

:deep(.el-menu-vertical-demo:not(.el-menu--collapse) .el-menu-item),
:deep(.el-menu-vertical-demo:not(.el-menu--collapse) .el-sub-menu__title) {
  height: auto;
  min-height: 42px;
  padding-top: 10px;
  padding-bottom: 10px;
  box-sizing: border-box;
  line-height: 1.35;
  white-space: normal;
}

:deep(.el-menu-vertical-demo:not(.el-menu--collapse) .el-menu-item > span),
:deep(.el-menu-vertical-demo:not(.el-menu--collapse) .el-sub-menu__title > span) {
  min-width: 0;
  white-space: normal;
  overflow-wrap: anywhere;
  word-break: break-word;
  line-height: 1.35;
}

.menu-submenu-route-title {
  display: block;
  min-width: 0;
  width: 100%;
  cursor: pointer;
  white-space: normal;
  overflow-wrap: anywhere;
  word-break: break-word;
  line-height: 1.35;
}

.menu-submenu-route-title:hover {
  color: var(--el-menu-active-color);
}

.aside-resize-handle {
  position: absolute;
  top: 0;
  right: 0;
  width: 10px;
  height: 100%;
  cursor: col-resize;
  z-index: 4;
}

.aside-resize-handle::before {
  content: '';
  position: absolute;
  top: 0;
  right: 0;
  width: 2px;
  height: 100%;
  background: transparent;
  transition: background-color 0.18s ease;
}

.aside-resize-handle:hover::before,
.main-aside.is-resizing .aside-resize-handle::before {
  background: rgba(64, 158, 255, 0.7);
}
</style>

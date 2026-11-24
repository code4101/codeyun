import { createElement } from 'react';
import { computed, defineComponent, h, inject, onBeforeUnmount, ref, shallowRef, Suspense, Teleport, watch, watchEffect, type VNode } from 'vue';
import { RouterView, useRoute, useRouter } from 'vue-router';
import { useUiPresentation } from '@/router/useUiPresentation';
import { pendingNavigation } from '@/router/navigationPending';
import { buildVisibleAppDirectory } from '@/features/access/appDirectory';
import {
  findDirectoryNodeByMenuPath,
  isDirectorySubmenu,
} from '@/features/access/directoryTree';
import { AppFrame } from './AppFrame';
import { mainFrameHostKey } from './mainFrameHost';
import { getMatchedMenuPath } from '@/router/pageRegistry';
import { useFeatureAccessStore } from '@/store/featureAccessStore';
import { startAccessContextRecovery } from '@/features/access/accessContextRecovery';
import { useUserStore } from '@/store/userStore';
import { openAuthorContact } from '@/features/author-contact/useAuthorContact';
import { loadedReactRoute } from '@/router/reactRoute';
import { collectUrlCompatibility } from '@/router/urlCompatibility';
import { accountMenuPath, filterPersonalNavigation, useNavigationPreferences } from './navigationPreferences';
import { ElMessage } from 'element-plus';

export default defineComponent({
  name: 'MainLayout',
  setup() {
    const publish = inject(mainFrameHostKey);
    if (!publish) throw new Error('缺少主站外壳挂载点');
    const owner = Symbol('main-frame-owner');
    onBeforeUnmount(() => publish(owner, null));
    const route = useRoute();
    const { showAppNavigation, ui } = useUiPresentation();
    const router = useRouter();
    const preferences = useNavigationPreferences();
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

    const currentEntryId = computed(() => Array.isArray(route.query.entry_id) ? route.query.entry_id[0] : route.query.entry_id);
    const buildMenuRouteLocation = (path: string, entryId = currentEntryId.value) => {
      if (!path.startsWith('/cluster/')) {
        return { path };
      }
      return {
        path,
        query: entryId ? { entry_id: entryId } : {},
      };
    };

    const navigateMenuPath = (path: string) => {
      const target = buildMenuRouteLocation(path);
      if (route.fullPath !== router.resolve(target).fullPath) {
        void router.push(target);
      }
    };

    function preparePreferences() {
      if (preferences.error && !preferences.loaded) void preferences.request();
    }

    async function hideDirectoryItem(item: { key: string; title: string }) {
      if (!preferences.loaded || preferences.busy) return;
      await preferences.request({ ...item, hidden: true });
      if (preferences.error) ElMessage.error(preferences.error);
    }

    function hideSidebar() {
      void router.replace({ path: route.path, query: { ...route.query, ui: '1' }, hash: route.hash });
    }

    const pageTarget = shallowRef<HTMLDivElement | null>(null);
    const pagePending = ref(false);
    const setPageTarget = (target: HTMLDivElement | null) => {
      pageTarget.value = target;
      if (!target) pagePending.value = false;
    };
    const routeServices = { getRegisteredRedirects: () => collectUrlCompatibility(router) };
    const reactLoader = computed(() => route.meta.reactRoute);
    watchEffect(() => {
      const entryId = currentEntryId.value;
      const sidebar = {
        mainNodes: mainDirectoryNodes.value,
        footerNodes: footerDirectoryNodes.value,
        active: activeMenu.value,
        matchedPath: getMatchedMenuPath(route) ?? route.path,
        routePath: route.path,
        routeId: route.fullPath,
        visible: showAppNavigation.value,
        isAuthenticated: userStore.isAuthenticated,
        user: userStore.user,
        action: handleAccountCommand,
        navigationStatus: featureAccessStore.isReady ? null
          : featureAccessStore.error ? '导航加载失败，正在自动重试…' : '正在加载导航…',
        accountPath: accountMenuPath,
        preferencesReady: preferences.loaded && !preferences.busy,
        preparePreferences,
        hideItem: hideDirectoryItem,
        hideSidebar,
        resolveHref: (path: string) => router.resolve(buildMenuRouteLocation(path, entryId)).href,
        navigate: navigateMenuPath,
      };
      publish(owner, createElement(AppFrame, {
        sidebar,
        ui: ui.value,
        workspace: route.meta.pageLayout === 'workspace',
        loading: pendingNavigation.value ? 'navigation' : !reactLoader.value && pagePending.value ? 'page' : null,
        setPageTarget,
        reactPage: reactLoader.value ? {
          View: loadedReactRoute(reactLoader.value),
          key: String(route.name ?? route.path),
          services: routeServices,
        } : null,
      }));
    });

    // Preserve the router and Pinia scope for Vue pages mounted into the React pane.
    return () => pageTarget.value && !reactLoader.value ? h(Teleport, { to: pageTarget.value }, [
      h(RouterView, null, {
        default: ({ Component }: { Component?: VNode }) => h(Suspense, {
          timeout: 0,
          onFallback: () => { pagePending.value = true; },
          onResolve: () => { pagePending.value = false; },
        }, {
          default: () => Component ?? null,
          fallback: () => h('span', { hidden: true }),
        }),
      }),
    ]) : null;
  },
});

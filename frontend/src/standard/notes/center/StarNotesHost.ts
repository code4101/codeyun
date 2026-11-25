import { useVueNoteTypePalette } from '@/features/notes/useVueNoteTypePalette'
import { computed, defineComponent, h, nextTick, onBeforeUnmount, onMounted, onUnmounted, ref, shallowRef, watch, watchEffect, type PropType } from 'vue';
import { ElMessage } from 'element-plus';
import { EdgeChangeset, NodeChangeset, MarkerType, type Connection } from '@xyflow/react';
import {
  useNoteStore,
  type NoteEdge,
  type NoteRef,
  type NoteNode,
  type NoteProgramChannel,
  type NoteProgramRequest,
  type NoteProgramResponse,
  applyNoteProgramChannelLocally,
  buildScanNoteProgramRequest,
  cloneNoteProgramChannel,
  createDefaultRecentMonthProgram,
  createIncludeAllProgram,
  areNoteRequestsEquivalent,
  noteProgramChannelNeedsCustomFieldsLocally,
  noteKey,
  normalizeNoteProgramChannel,
} from '@/api/notes';
import { useLayout } from '@/features/notes/graph/useLayout';
import { buildOrthogonalSegments, routeOrthogonalEdge } from '@/features/notes/graph/orthogonalEdgeRouter';
import { getNodeStyle, getOrderedNodeTypes, getOrderedNoteForms } from '@/features/notes/nodeConfig';
import { getNoteWeightScaleFactor } from '@/features/notes/noteWeight';
import { parseNoteProgress } from '@/features/notes/noteProgress';
import { isBootPerfEnabled, markBootPerf } from '@/utils/bootPerf';
import { useNoteDetailsSource } from './noteDetailsWorkspace';
import { mountStarGraphCanvas, type StarFlowNode, type StarFlowEdge } from './StarGraphCanvas';

const NOTES_STAR_GRAPH_QUERY_CACHE_KEY = 'codeyun:notes:star-graph-query-cache:v1';
const NOTES_STAR_GRAPH_SHARED_QUERY_CACHE_KEY = 'codeyun:notes:star-graph-query-cache-shared:v1';
const NOTES_STAR_GRAPH_QUERY_CACHE_TTL_MS = 5 * 60 * 1000;

type GraphMode = 'global' | 'planetary' | 'satellite';
type GraphEdgeRecord = Pick<NoteEdge, 'id' | 'label' | 'source_handle' | 'target_handle'> & {
  source_id: NoteRef;
  target_id: NoteRef;
};

/** Adapts the workspace's Pinia session and note detail tool to the React graph view. */
export default defineComponent({
  props: {
    tabId: { type: String, required: true },
    active: { type: Boolean, default: true },
    lifecycleSignal: Object as PropType<AbortSignal>,
    filterTarget: Object as PropType<HTMLElement | null>,
    targetNoteId: String,
    graphMode: String as PropType<GraphMode>,
  },
  setup(props) {
    const palette = useVueNoteTypePalette();
    const noteStore = useNoteStore();
    const session = computed(() => noteStore.getTabSession(props.tabId));

    // Computed source of truth for graph data
    const sourceNotes = computed(() => {
        return noteStore.getTabNotes(props.tabId);
    });

    const sourceEdges = computed(() => {
        return noteStore.getTabEdges(props.tabId);
    });

    const sourceNotesVersion = computed(() => `${session.value?.noteDataVersion ?? 0}:${noteStore.noteRevision}`);
    const sourceEdgesVersion = computed(() => `${session.value?.edgeDataVersion ?? 0}:${noteStore.edgeRevision}`);
    const starPerfEnabled = isBootPerfEnabled();
    const getPerfNow = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());
    let lastGraphReadyPerfVersion = '';


    // Graph state
    const nodes = shallowRef<StarFlowNode[]>([]);
    const edges = shallowRef<StarFlowEdge[]>([]);
    const graphCanvas = ref<HTMLElement | null>(null);
    const nodesInitialized = ref(false);
    let canvas: ReturnType<typeof mountStarGraphCanvas> | undefined;

    const selectedEdgeId = ref<string | null>(null);
    const nodePositionCache = ref<Record<string, { x: number; y: number }>>({});
    const edgeHandleCache = ref<Record<string, { sourceHandle?: string; targetHandle?: string }>>({});
    const edgeRouteCache = ref<Record<string, any[]>>({});
    const edgeLocalRouteCache = ref<Record<string, Array<{ x: number; y: number }>>>({});
    let suppressNodePositionWatch = false;
    let dragRerouteFrame: number | null = null;
    let pendingDragEdgeIds = new Set<string>();

    // Editor state
    const currentNoteId = ref<string>('');
    const isRefreshing = ref(false);
    const isGraphUpdating = ref(false);
    let graphFilterQueued = false;
    let graphRelayoutQueued = false;
    let inactiveGraphRefreshPending = false;
    let initialGraphMountPending = true;
    let graphFilterTimer: ReturnType<typeof setTimeout> | null = null;
    let deferredInitialRelayoutTimer: ReturnType<typeof setTimeout> | null = null;
    const isGlobalGraph = computed(() => !props.graphMode || props.graphMode === 'global');
    const isActive = computed(() => props.active !== false);
    const shouldOnlyRenderVisibleElements = computed(() => (
      isGlobalGraph.value
      && edges.value.length === 0
      && nodes.value.length > 120
    ));
    const getAppliedDataProgram = () => normalizeNoteProgramChannel(
      session.value?.viewState.dataProgram ?? createDefaultRecentMonthProgram('start_at')
    );
    const getViewProgram = () => normalizeNoteProgramChannel(
      session.value?.viewState.viewProgram ?? createIncludeAllProgram()
    );
    const dataProgram = ref(normalizeNoteProgramChannel(getAppliedDataProgram()));
    const viewProgram = ref(normalizeNoteProgramChannel(getViewProgram()));
    const filterFields = computed(() => {
      void palette.value;
      return {
        categories: getOrderedNodeTypes().map(({ id, label }) => ({ value: id, label })),
        forms: getOrderedNoteForms().map(({ id, label }) => ({ value: id, label })),
      };
    });
    const graphViewNeedsCustomFields = computed(() => noteProgramChannelNeedsCustomFieldsLocally(viewProgram.value));
    const AUTO_LAYOUT_NODE_LIMIT = 300;
    const AUTO_LAYOUT_EDGE_LIMIT = 600;
    const DETAILED_EDGE_ROUTING_NODE_LIMIT = 600;
    const DETAILED_EDGE_ROUTING_EDGE_LIMIT = 1000;
    const GLOBAL_GRAPH_CACHE_TTL_MS = 60_000;
    const VERTICAL_HANDLE_THRESHOLD = 60;
    const HORIZONTAL_HANDLE_THRESHOLD = 60;

    type StarGraphQueryCachePayload = {
      savedAt: number;
      request: NoteProgramRequest;
      data: NoteProgramResponse;
    };

    const hashStarGraphCacheToken = (value: string | null) => {
      if (!value) {
        return 'anonymous';
      }
      let hash = 2166136261;
      for (let index = 0; index < value.length; index += 1) {
        hash ^= value.charCodeAt(index);
        hash = Math.imul(hash, 16777619);
      }
      return `token:${(hash >>> 0).toString(36)}:${value.length}`;
    };

    const resolveRelativeEdgeHandles = (
      sourceNode?: { position?: { x?: number; y?: number } } | null,
      targetNode?: { position?: { x?: number; y?: number } } | null
    ) => {
      if (!sourceNode || !targetNode) {
        return {
          sourceHandle: undefined,
          targetHandle: undefined
        };
      }

      const dx = (Number(targetNode.position?.x) || 0) - (Number(sourceNode.position?.x) || 0);
      const dy = (Number(targetNode.position?.y) || 0) - (Number(sourceNode.position?.y) || 0);

      if (dy >= VERTICAL_HANDLE_THRESHOLD) {
        return { sourceHandle: 'b-s', targetHandle: 't-t' };
      }

      if (dy <= -VERTICAL_HANDLE_THRESHOLD) {
        return { sourceHandle: 't-s', targetHandle: 'b-t' };
      }

      if (dx >= HORIZONTAL_HANDLE_THRESHOLD) {
        return { sourceHandle: 'r-s', targetHandle: 'l-t' };
      }

      if (dx <= -HORIZONTAL_HANDLE_THRESHOLD) {
        return { sourceHandle: 'l-s', targetHandle: 'r-t' };
      }

      if (Math.abs(dy) >= Math.abs(dx)) {
        return dy >= 0
          ? { sourceHandle: 'b-s', targetHandle: 't-t' }
          : { sourceHandle: 't-s', targetHandle: 'b-t' };
      }

      return dx >= 0
        ? { sourceHandle: 'r-s', targetHandle: 'l-t' }
        : { sourceHandle: 'l-s', targetHandle: 'r-t' };
    };

    const resolveGraphEdgeHandles = (
      edge: GraphEdgeRecord,
      options?: {
        nodeLookup?: Map<string, any>;
        preferDynamicHandles?: boolean;
      }
    ) => {
      let sourceHandle = edge.source_handle;
      let targetHandle = edge.target_handle;

      const relativeHandles = options?.nodeLookup
        ? resolveRelativeEdgeHandles(
            options.nodeLookup.get(noteKey(edge.source_id)),
            options.nodeLookup.get(noteKey(edge.target_id))
          )
        : { sourceHandle: undefined, targetHandle: undefined };

      const cachedHandles = edgeHandleCache.value[edge.id];

      if (options?.preferDynamicHandles) {
        sourceHandle = sourceHandle ?? relativeHandles.sourceHandle ?? cachedHandles?.sourceHandle;
        targetHandle = targetHandle ?? relativeHandles.targetHandle ?? cachedHandles?.targetHandle;
      }

      sourceHandle = sourceHandle ?? cachedHandles?.sourceHandle ?? relativeHandles.sourceHandle;
      targetHandle = targetHandle ?? cachedHandles?.targetHandle ?? relativeHandles.targetHandle;

      return {
        sourceHandle,
        targetHandle
      };
    };

    const buildGraphEdge = (
      edge: GraphEdgeRecord,
      options?: {
        nodeLookup?: Map<string, any>;
        preferDynamicHandles?: boolean;
        includeLocalRoute?: boolean;
      }
    ): StarFlowEdge => ({
      ...resolveGraphEdgeHandles(edge, options),
      id: edge.id,
      source: noteKey(edge.source_id),
      target: noteKey(edge.target_id),
      label: edge.label,
      type: 'elk',
      data:
        edgeRouteCache.value[edge.id] || edgeLocalRouteCache.value[edge.id]
          ? {
              elkSections: edgeRouteCache.value[edge.id],
              routePoints: options?.includeLocalRoute === false ? undefined : edgeLocalRouteCache.value[edge.id]
            }
          : undefined,
      markerEnd: {
        type: MarkerType.ArrowClosed,
        width: 20,
        height: 20,
        color: '#909399'
      },
      style: { stroke: '#909399', strokeWidth: 1.5 }
    });

    const applyDataProgram = async () => {
      await refreshGraph(dataProgram.value, true);
    };

    const resetDataProgram = () => {
      dataProgram.value = createDefaultRecentMonthProgram('start_at');
    };

    const applyViewProgram = () => {
      viewProgram.value = cloneNoteProgramChannel(viewProgram.value);
    };

    const resetViewProgram = () => {
      viewProgram.value = createIncludeAllProgram();
    };

    const buildGlobalGraphRequest = (program = getAppliedDataProgram()) => (
      buildScanNoteProgramRequest(normalizeNoteProgramChannel(program), {
        include_custom_fields: graphViewNeedsCustomFields.value,
        limit: 5000,
        include_edges: true
      })
    );

    const getStarGraphQueryCacheStorageKey = () => `${NOTES_STAR_GRAPH_QUERY_CACHE_KEY}:${props.tabId}`;
    const getSharedStarGraphQueryCacheStorageKey = () => {
      if (typeof window === 'undefined') {
        return `${NOTES_STAR_GRAPH_SHARED_QUERY_CACHE_KEY}:anonymous:${props.tabId}`;
      }
      return `${NOTES_STAR_GRAPH_SHARED_QUERY_CACHE_KEY}:${hashStarGraphCacheToken(window.localStorage.getItem('token'))}:${props.tabId}`;
    };

    const parseStarGraphQueryCachePayload = (raw: string | null, request: NoteProgramRequest): StarGraphQueryCachePayload | null => {
      if (!raw) {
        return null;
      }
      try {
        const payload = JSON.parse(raw) as Partial<StarGraphQueryCachePayload>;
        if (
          typeof payload.savedAt !== 'number'
          || !payload.request
          || !payload.data
          || Date.now() - payload.savedAt > NOTES_STAR_GRAPH_QUERY_CACHE_TTL_MS
          || JSON.stringify(payload.request) !== JSON.stringify(request)
        ) {
          return null;
        }
        return payload as StarGraphQueryCachePayload;
      } catch {
        return null;
      }
    };

    const readStarGraphQueryCache = (request: NoteProgramRequest): StarGraphQueryCachePayload | null => {
      if (typeof window === 'undefined') {
        return null;
      }
      const sessionPayload = parseStarGraphQueryCachePayload(
        window.sessionStorage.getItem(getStarGraphQueryCacheStorageKey()),
        request,
      );
      if (sessionPayload) {
        return sessionPayload;
      }
      const sharedPayload = parseStarGraphQueryCachePayload(
        window.localStorage.getItem(getSharedStarGraphQueryCacheStorageKey()),
        request,
      );
      if (sharedPayload) {
        try {
          window.sessionStorage.setItem(getStarGraphQueryCacheStorageKey(), JSON.stringify(sharedPayload));
        } catch {
          // Ignore sessionStorage write failures and keep using the shared cache payload.
        }
      }
      return sharedPayload;
    };

    const writeStarGraphQueryCache = (request: NoteProgramRequest, data: NoteProgramResponse) => {
      if (typeof window === 'undefined') {
        return;
      }
      try {
        const payload: StarGraphQueryCachePayload = {
          savedAt: Date.now(),
          request,
          data,
        };
        const serialized = JSON.stringify(payload);
        window.sessionStorage.setItem(getStarGraphQueryCacheStorageKey(), serialized);
        window.localStorage.setItem(getSharedStarGraphQueryCacheStorageKey(), serialized);
      } catch {
        // Storage may be unavailable or full; the live query result remains the source of truth.
      }
    };

    const hydrateStarGraphQueryCache = (request: NoteProgramRequest) => {
      const cached = readStarGraphQueryCache(request);
      if (!cached) {
        return false;
      }
      noteStore.applyQueryResponseToTab(props.tabId, cached.request, cached.data, {
        loadedAt: cached.savedAt,
      });
      if (starPerfEnabled) {
        markBootPerf('notes-star.cacheHydrated', {
          noteCount: cached.data.nodes.length,
          edgeCount: cached.data.edges.length,
          ageMs: Date.now() - cached.savedAt,
        });
      }
      return true;
    };

    const currentGlobalGraphIncludesCustomFields = () => {
      const lastQuery = session.value?.lastQuery as { result?: { include_custom_fields?: boolean } } | null | undefined;
      return Boolean(lastQuery?.result?.include_custom_fields);
    };

    const canUseCachedGlobalGraph = (program = getAppliedDataProgram()) => {
      if (!isGlobalGraph.value) return false;
      const currentSession = session.value;
      if (!currentSession || currentSession.noteIds.length === 0) return false;
      return areNoteRequestsEquivalent(currentSession.lastQuery, buildGlobalGraphRequest(program));
    };

    const isCachedGlobalGraphFresh = () => {
      const loadedAt = session.value?.lastLoadedAt || 0;
      return loadedAt > 0 && Date.now() - loadedAt <= GLOBAL_GRAPH_CACHE_TTL_MS;
    };

    const scheduleGraphFilterApply = (delay: number = 120) => {
      if (graphFilterTimer) {
        clearTimeout(graphFilterTimer);
      }
      graphFilterTimer = setTimeout(() => {
        graphFilterTimer = null;
        void applyGraphFilters(false, false);
      }, delay);
    };

    const clearDeferredInitialRelayout = () => {
      if (deferredInitialRelayoutTimer) {
        clearTimeout(deferredInitialRelayoutTimer);
        deferredInitialRelayoutTimer = null;
      }
    };

    const hasCachedNodePositions = () => Object.keys(nodePositionCache.value).length > 0;

    const shouldDeferAutoRelayout = (hadCachedNodePositions: boolean = hasCachedNodePositions()) => (
      isGlobalGraph.value
      && shouldAutoRelayoutGraph()
      && sourceEdges.value.length > 0
      && !hadCachedNodePositions
    );

    const scheduleDeferredInitialRelayout = () => {
      clearDeferredInitialRelayout();
      deferredInitialRelayoutTimer = setTimeout(() => {
        deferredInitialRelayoutTimer = null;
        if (!isActive.value || isRefreshing.value || isGraphUpdating.value) {
          scheduleDeferredInitialRelayout();
          return;
        }
        void applyGraphFilters(true, true);
      }, 0);
    };

    const waitForAnimationFrame = () =>
      new Promise<void>(resolve => {
        window.requestAnimationFrame(() => resolve());
      });

    const waitForNodesReady = async () => {
      if (nodes.value.length === 0) {
        return;
      }

      if (nodesInitialized.value) {
        return;
      }

      await new Promise<void>(resolve => {
        const stop = watch(
          nodesInitialized,
          value => {
            if (value) {
              stop();
              resolve();
            }
          },
          { immediate: true }
        );

        window.setTimeout(() => {
          stop();
          resolve();
        }, 500);
      });
    };

    const refreshNodeInternals = async (nodeIds?: string[]) => {
      await nextTick();
      await waitForAnimationFrame();
      canvas?.updateHandles(nodeIds ?? nodes.value.map(node => node.id));
      await nextTick();
      await waitForNodesReady();
    };

    const refreshRenderedEdges = (graphEdges = edges.value) => {
      edges.value = graphEdges.map(edge => ({
        ...edge,
        data: edge.data ? { ...edge.data } : edge.data
      }));
    };

    const cacheNodePositions = (graphNodes = nodes.value) => {
      const nextCache = { ...nodePositionCache.value };
      graphNodes.forEach(node => {
        const id = String(node.id);
        nextCache[id] = {
          x: Number(node.position?.x) || 0,
          y: Number(node.position?.y) || 0
        };
      });
      nodePositionCache.value = nextCache;
    };

    const cacheDraggedNodePositions = (graphNodes: Array<{ id: string; position?: { x?: number; y?: number } }> = []) => {
      if (graphNodes.length === 0) return;

      const nextCache = { ...nodePositionCache.value };
      graphNodes.forEach(node => {
        const id = String(node.id);
        nextCache[id] = {
          x: Number(node.position?.x) || 0,
          y: Number(node.position?.y) || 0
        };
      });
      nodePositionCache.value = nextCache;
    };

    const buildNodeLookup = (
      graphNodes = nodes.value,
      options: {
        useCachedPositions?: boolean;
      } = {}
    ) => {
      const useCachedPositions = options.useCachedPositions ?? false;

      return new Map(graphNodes.map(node => {
        const id = String(node.id);
        const cachedPosition = useCachedPositions ? nodePositionCache.value[id] : null;

        if (!cachedPosition) {
          return [id, node];
        }

        return [id, {
          ...node,
          position: {
            ...(node.position ?? {}),
            x: cachedPosition.x,
            y: cachedPosition.y
          }
        }];
      }));
    };

    const cacheEdgeHandles = (graphEdges = edges.value) => {
      const nextCache = { ...edgeHandleCache.value };
      graphEdges.forEach(edge => {
        nextCache[String(edge.id)] = {
          sourceHandle: edge.sourceHandle ?? undefined,
          targetHandle: edge.targetHandle ?? undefined
        };
      });
      edgeHandleCache.value = nextCache;
    };

    const cacheEdgeRoutes = (graphEdges = edges.value) => {
      const nextCache = { ...edgeRouteCache.value };
      graphEdges.forEach(edge => {
        if (Array.isArray(edge.data?.elkSections) && edge.data.elkSections.length > 0) {
          nextCache[String(edge.id)] = edge.data.elkSections;
        }
      });
      edgeRouteCache.value = nextCache;
    };

    const cacheLocalEdgeRoutes = (graphEdges = edges.value) => {
      const nextCache = { ...edgeLocalRouteCache.value };
      graphEdges.forEach(edge => {
        if (Array.isArray(edge.data?.routePoints) && edge.data.routePoints.length > 1) {
          nextCache[String(edge.id)] = edge.data.routePoints;
        }
      });
      edgeLocalRouteCache.value = nextCache;
    };

    const clearLocalEdgeRoutes = (edgeIds: string[]) => {
      if (edgeIds.length === 0) return;
      const nextCache = { ...edgeLocalRouteCache.value };
      edgeIds.forEach(edgeId => {
        delete nextCache[edgeId];
      });
      edgeLocalRouteCache.value = nextCache;
    };

    const removeEdgeCaches = (edgeIds: string[]) => {
      if (edgeIds.length === 0) return;

      const nextHandleCache = { ...edgeHandleCache.value };
      const nextElkRouteCache = { ...edgeRouteCache.value };
      const nextLocalRouteCache = { ...edgeLocalRouteCache.value };

      edgeIds.forEach(edgeId => {
        delete nextHandleCache[edgeId];
        delete nextElkRouteCache[edgeId];
        delete nextLocalRouteCache[edgeId];
      });

      edgeHandleCache.value = nextHandleCache;
      edgeRouteCache.value = nextElkRouteCache;
      edgeLocalRouteCache.value = nextLocalRouteCache;
    };

    const extractHintPointsFromSections = (sections: any[] | undefined) => {
      if (!Array.isArray(sections) || sections.length === 0) return [] as Array<{ x: number; y: number }>;

      const points: Array<{ x: number; y: number }> = [];
      sections.forEach(section => {
        if (section?.startPoint) {
          points.push({ x: section.startPoint.x, y: section.startPoint.y });
        }
        if (Array.isArray(section?.bendPoints)) {
          section.bendPoints.forEach((point: any) => {
            points.push({ x: point.x, y: point.y });
          });
        }
        if (section?.endPoint) {
          points.push({ x: section.endPoint.x, y: section.endPoint.y });
        }
      });
      return points;
    };

    const getEdgeHintPoints = (edgeId: string) => {
      const localRoute = edgeLocalRouteCache.value[edgeId];
      if (Array.isArray(localRoute) && localRoute.length > 1) {
        return localRoute;
      }
      return extractHintPointsFromSections(edgeRouteCache.value[edgeId]);
    };

    const withRoutePointsFromElk = (graphEdges: any[]) =>
      graphEdges.map(edge => {
        const routePoints = extractHintPointsFromSections(edge.data?.elkSections);
        if (routePoints.length <= 1) {
          return edge;
        }

        return {
          ...edge,
          data: {
            ...(edge.data ?? {}),
            routePoints
          }
        };
      });

    const getStoredRoutePoints = (edge: any, routeCache: Record<string, Array<{ x: number; y: number }>>) => {
      const edgeId = String(edge.id);
      const cachedRoute = routeCache[edgeId];
      if (Array.isArray(cachedRoute) && cachedRoute.length > 1) {
        return cachedRoute;
      }

      const routePoints = edge.data?.routePoints;
      if (Array.isArray(routePoints) && routePoints.length > 1) {
        return routePoints;
      }

      const hintPoints = getEdgeHintPoints(edgeId);
      return hintPoints.length > 1 ? hintPoints : null;
    };

    const getRenderedEdgeRoutePoints = (edge: any) => {
      const routePoints = edge.data?.routePoints;
      if (Array.isArray(routePoints) && routePoints.length > 1) {
        return routePoints;
      }

      const elkRoutePoints = extractHintPointsFromSections(edge.data?.elkSections);
      return elkRoutePoints.length > 1 ? elkRoutePoints : null;
    };

    const compareEdgesForRouting = (edgeA: any, edgeB: any, nodeLookup: Map<string, any>) => {
      const sourceA = nodeLookup.get(String(edgeA.source));
      const sourceB = nodeLookup.get(String(edgeB.source));
      const targetA = nodeLookup.get(String(edgeA.target));
      const targetB = nodeLookup.get(String(edgeB.target));

      const sourceAY = Number(sourceA?.position?.y) || 0;
      const sourceBY = Number(sourceB?.position?.y) || 0;
      if (sourceAY !== sourceBY) return sourceAY - sourceBY;

      const sourceAX = Number(sourceA?.position?.x) || 0;
      const sourceBX = Number(sourceB?.position?.x) || 0;
      if (sourceAX !== sourceBX) return sourceAX - sourceBX;

      const targetAY = Number(targetA?.position?.y) || 0;
      const targetBY = Number(targetB?.position?.y) || 0;
      if (targetAY !== targetBY) return targetAY - targetBY;

      const targetAX = Number(targetA?.position?.x) || 0;
      const targetBX = Number(targetB?.position?.x) || 0;
      if (targetAX !== targetBX) return targetAX - targetBX;

      return String(edgeA.id).localeCompare(String(edgeB.id));
    };

    const routeGraphEdges = (
      graphNodes: any[],
      graphEdges: any[],
      options: {
        rerouteEdgeIds?: Set<string>;
        rerouteAll?: boolean;
      } = {}
    ) => {
      const visibleNodeLookup = new Map(graphNodes.map(node => [String(node.id), node]));
      const nextLocalRouteCache = { ...edgeLocalRouteCache.value };
      const edgeIdsToRoute = options.rerouteAll
        ? new Set(graphEdges.map(edge => String(edge.id)))
        : options.rerouteEdgeIds
          ? options.rerouteEdgeIds
          : new Set(
              graphEdges
                .filter(edge =>
                  (!Array.isArray(nextLocalRouteCache[String(edge.id)]) || nextLocalRouteCache[String(edge.id)].length <= 1) &&
                  !Array.isArray(edge.data?.elkSections)
                )
                .map(edge => String(edge.id))
            );
      const occupiedSegments: ReturnType<typeof buildOrthogonalSegments> = [];
      const routedEdgeMap = new Map<string, any>();
      const routingQueue = [...graphEdges].sort((edgeA, edgeB) => compareEdgesForRouting(edgeA, edgeB, visibleNodeLookup));

      routingQueue.forEach(edge => {
        const edgeId = String(edge.id);
        if (!edgeIdsToRoute.has(edgeId)) {
          const routePoints = getStoredRoutePoints(edge, nextLocalRouteCache);
          if (routePoints) {
            occupiedSegments.push(...buildOrthogonalSegments(routePoints));
            routedEdgeMap.set(edgeId, {
              ...edge,
              data: {
                ...(edge.data ?? {}),
                routePoints
              }
            });
            return;
          }

          routedEdgeMap.set(edgeId, edge);
          return;
        }

        const routePoints = routeOrthogonalEdge(visibleNodeLookup, edge, {
          hintPoints: getEdgeHintPoints(edgeId),
          occupiedSegments
        });

        if (routePoints && routePoints.length > 1) {
          nextLocalRouteCache[edgeId] = routePoints;
          occupiedSegments.push(...buildOrthogonalSegments(routePoints));
          routedEdgeMap.set(edgeId, {
            ...edge,
            data: {
              ...(edge.data ?? {}),
              routePoints
            }
          });
          return;
        }

        delete nextLocalRouteCache[edgeId];
        routedEdgeMap.set(edgeId, edge);
      });

      const routedEdges = graphEdges.map(edge => routedEdgeMap.get(String(edge.id)) ?? edge);

      edgeLocalRouteCache.value = nextLocalRouteCache;
      return routedEdges;
    };

    const shouldUseDetailedEdgeRouting = (graphNodes: any[], graphEdges: any[]) => (
      graphNodes.length <= DETAILED_EDGE_ROUTING_NODE_LIMIT
      && graphEdges.length <= DETAILED_EDGE_ROUTING_EDGE_LIMIT
    );

    const rerouteVisibleEdgeSubset = (
      rerouteEdgeIds: Set<string>
    ) => {
      if (rerouteEdgeIds.size === 0) {
        return;
      }

      const nodeLookup = buildNodeLookup(nodes.value, {
        useCachedPositions: true
      });
      const currentEdges = edges.value;
      const currentEdgeIds = new Set(currentEdges.map(edge => String(edge.id)));
      const nextLocalRouteCache = { ...edgeLocalRouteCache.value };
      const occupiedSegments: ReturnType<typeof buildOrthogonalSegments> = [];
      const edgeIndexMap = new Map(currentEdges.map((edge, index) => [String(edge.id), index]));

      const affectedEdges = sourceEdges.value
        .filter(edge =>
          rerouteEdgeIds.has(String(edge.id)) &&
          currentEdgeIds.has(String(edge.id)) &&
          nodeLookup.has(noteKey(edge.source_id)) &&
          nodeLookup.has(noteKey(edge.target_id))
        )
        .map(edge => buildGraphEdge(edge, {
          nodeLookup,
          preferDynamicHandles: true
        }))
        .sort((edgeA, edgeB) => compareEdgesForRouting(edgeA, edgeB, nodeLookup));

      const reroutedEdgeMap = new Map<string, any>();

      affectedEdges.forEach(edge => {
        const edgeId = String(edge.id);
        const routePoints = routeOrthogonalEdge(nodeLookup, edge, {
          hintPoints: getEdgeHintPoints(edgeId),
          occupiedSegments,
          includeOccupiedCoordinates: false
        });

        if (routePoints && routePoints.length > 1) {
          nextLocalRouteCache[edgeId] = routePoints;
          reroutedEdgeMap.set(edgeId, {
            ...edge,
            data: {
              ...(edge.data ?? {}),
              routePoints
            }
          });
          return;
        }

        delete nextLocalRouteCache[edgeId];
        reroutedEdgeMap.set(edgeId, edge);
      });

      if (reroutedEdgeMap.size === 0) {
        return;
      }

      const nextEdges = currentEdges.slice();

      reroutedEdgeMap.forEach((edge, edgeId) => {
        const index = edgeIndexMap.get(edgeId);
        if (index === undefined) {
          return;
        }
        nextEdges[index] = edge;
      });

      edges.value = nextEdges;
      edgeLocalRouteCache.value = nextLocalRouteCache;
      cacheEdgeHandles(nextEdges);
      cacheLocalEdgeRoutes(nextEdges);
    };

    const rebuildVisibleEdges = (rerouteEdgeIds?: Set<string>) => {
      const nodeIds = new Set(nodes.value.map(node => String(node.id)));
      const nodeLookup = new Map(nodes.value.map(node => [String(node.id), node]));
      const graphEdges = sourceEdges.value
        .filter(edge => nodeIds.has(noteKey(edge.source_id)) && nodeIds.has(noteKey(edge.target_id)))
        .map(edge => buildGraphEdge(edge, {
          nodeLookup,
          preferDynamicHandles: true
        }));

      const nextEdges = shouldUseDetailedEdgeRouting(nodes.value, graphEdges)
        ? routeGraphEdges(nodes.value, graphEdges, { rerouteEdgeIds })
        : graphEdges;
      edges.value = nextEdges;
      cacheEdgeHandles(nextEdges);
      cacheLocalEdgeRoutes(nextEdges);
    };

    const rebuildVisibleEdgesWithOptions = (options: {
      rerouteEdgeIds?: Set<string>;
      rerouteAll?: boolean;
    } = {}) => {
      const nodeIds = new Set(nodes.value.map(node => String(node.id)));
      const nodeLookup = new Map(nodes.value.map(node => [String(node.id), node]));
      const graphEdges = sourceEdges.value
        .filter(edge => nodeIds.has(noteKey(edge.source_id)) && nodeIds.has(noteKey(edge.target_id)))
        .map(edge => buildGraphEdge(edge, {
          nodeLookup,
          preferDynamicHandles: true
        }));

      const nextEdges = shouldUseDetailedEdgeRouting(nodes.value, graphEdges)
        ? routeGraphEdges(nodes.value, graphEdges, options)
        : graphEdges;
      edges.value = nextEdges;
      cacheEdgeHandles(nextEdges);
      cacheLocalEdgeRoutes(nextEdges);
    };

    const getAffectedEdgeIdsForNodes = (nodeIds: Iterable<string>) => {
      const draggedNodeIds = new Set(Array.from(nodeIds, nodeId => String(nodeId)));
      return new Set(
        sourceEdges.value
          .filter(edge => draggedNodeIds.has(noteKey(edge.source_id)) || draggedNodeIds.has(noteKey(edge.target_id)))
          .map(edge => String(edge.id))
      );
    };

    const flushScheduledDragReroute = () => {
      if (dragRerouteFrame !== null) {
        window.cancelAnimationFrame(dragRerouteFrame);
        dragRerouteFrame = null;
      }

      if (isRefreshing.value || isGraphUpdating.value) {
        pendingDragEdgeIds = new Set<string>();
        return;
      }

      const rerouteEdgeIds = pendingDragEdgeIds;
      pendingDragEdgeIds = new Set<string>();

      if (rerouteEdgeIds.size === 0) {
        return;
      }

      rerouteVisibleEdgeSubset(rerouteEdgeIds);
    };

    const scheduleDragReroute = (edgeIds?: Set<string>) => {
      if (edgeIds) {
        edgeIds.forEach(edgeId => pendingDragEdgeIds.add(edgeId));
      }

      if (dragRerouteFrame !== null) {
        return;
      }

      dragRerouteFrame = window.requestAnimationFrame(() => {
        flushScheduledDragReroute();
      });
    };

    const getGraphDataForRender = () => {
      const filteredNotes = isGlobalGraph.value
        ? applyNoteProgramChannelLocally(sourceNotes.value, viewProgram.value)
        : sourceNotes.value;
      const visibleNodeIds = new Set(filteredNotes.map(note => noteKey(note.id)));
      const filteredEdges = sourceEdges.value.filter(edge =>
        visibleNodeIds.has(noteKey(edge.source_id)) && visibleNodeIds.has(noteKey(edge.target_id))
      );

      return {
        filteredNotes,
        filteredEdges,
        visibleNodeIds
      };
    };

    const shouldAutoRelayoutGraph = () => {
      const noteCount = sourceNotes.value.length;
      const edgeCount = sourceEdges.value.length;
      return noteCount <= AUTO_LAYOUT_NODE_LIMIT && edgeCount <= AUTO_LAYOUT_EDGE_LIMIT;
    };

    const getFallbackNodePosition = (index: number) => {
      const cachedPositions = Object.values(nodePositionCache.value);
      if (cachedPositions.length > 0) {
        const xs = cachedPositions.map(position => position.x);
        const ys = cachedPositions.map(position => position.y);
        return {
          x: Math.max(...xs) + 180 + (index % 3) * 30,
          y: Math.min(...ys) + (index % 4) * 70
        };
      }

      return {
        x: (index % 5) * 220,
        y: Math.floor(index / 5) * 120
      };
    };

    const BASE_WIDTH = 150;
    const BASE_HEIGHT = 50;

    const buildGraphNodeVisualData = (note: NoteNode) => {
      const progress = parseNoteProgress(note.completion_progress_expr);
      const displayStyle = getNodeStyle(note.primary_category ?? note.node_type, note.color, note.note_categories ?? note.note_types);
      const scale = getNoteWeightScaleFactor(note.weight, note.node_type, note.weight_mode);
      return {
        progress,
        nodeStyle: {
          width: `${Math.round(BASE_WIDTH * scale)}px`,
          height: `${Math.round(BASE_HEIGHT * scale)}px`,
          borderColor: displayStyle.borderColor,
          backgroundColor: displayStyle.backgroundColor,
        },
        titleStyle: {
          fontSize: `${Math.min(24, Math.max(10, Math.round(14 * scale)))}px`,
          color: displayStyle.color,
          textDecoration: progress.discarded ? 'line-through' : 'none',
        },
      };
    };

    const buildGraphNodeData = (note: NoteNode) => ({
      title: note.title,
      note_form: note.note_form,
      weight: note.weight,
      node_type: note.node_type,
      weight_mode: note.weight_mode,
      start_at: note.start_at,
      ...buildGraphNodeVisualData(note),
    });

    const buildGraphNode = (note: NoteNode, index: number, useCachedPosition: boolean): StarFlowNode => {
      const key = noteKey(note.id);
      const cachedPosition = useCachedPosition ? nodePositionCache.value[key] : null;
      return {
        id: key,
        deletable: false,
        position: cachedPosition ? { ...cachedPosition } : getFallbackNodePosition(index),
        data: buildGraphNodeData(note),
        type: 'custom'
      };
    };

    const applyGraphFilters = async (force: boolean = false, relayout: boolean = false) => {
      if (!force && isRefreshing.value) return;
      if (isGraphUpdating.value) {
        graphFilterQueued = true;
        graphRelayoutQueued = graphRelayoutQueued || relayout;
        return;
      }
      const startedAt = starPerfEnabled ? getPerfNow() : 0;
      isGraphUpdating.value = true;
      suppressNodePositionWatch = true;
      try {
        const { filteredNotes, filteredEdges, visibleNodeIds } = getGraphDataForRender();

        let nextNodes: any[] = [];
        let nextEdges: any[] = [];

        if (relayout) {
          const graphEdges = filteredEdges.map(edge => buildGraphEdge(edge, {
            includeLocalRoute: false
          }));
          const graphNodes = filteredNotes.map(note => buildGraphNode(note, 0, false));
          const layoutSeedNodes = graphNodes.map(node => ({
            ...node,
            position: { x: 0, y: 0 }
          }));
          const layouted = await useLayout(layoutSeedNodes, graphEdges);
          nextNodes = layouted.nodes;
          const finalNodeIds = new Set(nextNodes.map(node => String(node.id)));
          clearLocalEdgeRoutes(graphEdges.map(edge => String(edge.id)));
          const layoutedEdges = layouted.edges.filter(edge =>
            finalNodeIds.has(String(edge.source)) && finalNodeIds.has(String(edge.target))
          );
          nextEdges = withRoutePointsFromElk(layoutedEdges);
        } else {
          nextNodes = filteredNotes.map((note, index) => buildGraphNode(note, index, true));
          const nodeLookup = new Map(nextNodes.map(node => [String(node.id), node]));
          const graphEdges = filteredEdges.map(edge => buildGraphEdge(edge, {
            nodeLookup,
            preferDynamicHandles: true
          }));
          const finalNodeIds = new Set(nextNodes.map(node => String(node.id)));
          const visibleGraphEdges = graphEdges.filter(edge =>
            finalNodeIds.has(String(edge.source)) && finalNodeIds.has(String(edge.target))
          );
          nextEdges = shouldUseDetailedEdgeRouting(nextNodes, visibleGraphEdges)
            ? routeGraphEdges(nextNodes, visibleGraphEdges)
            : visibleGraphEdges;
        }

        const hasVisibleEdges = nextEdges.length > 0;
        const detailedRenderRefresh = hasVisibleEdges && (relayout || shouldUseDetailedEdgeRouting(nextNodes, nextEdges));
        edges.value = [];
        nodes.value = nextNodes;
        if (hasVisibleEdges) {
          await refreshNodeInternals(nextNodes.map(node => String(node.id)));
        } else {
          await nextTick();
        }
        edges.value = nextEdges;
        if (detailedRenderRefresh) {
          await refreshNodeInternals(nextNodes.map(node => String(node.id)));
          refreshRenderedEdges(nextEdges);
        }
        cacheNodePositions(nextNodes);
        cacheEdgeHandles(nextEdges);
        cacheEdgeRoutes(nextEdges);
        cacheLocalEdgeRoutes(nextEdges);

        if (starPerfEnabled) {
          const perfVersion = `${session.value?.noteDataVersion ?? 0}:${session.value?.edgeDataVersion ?? 0}:${nextNodes.length}:${nextEdges.length}:${relayout ? 1 : 0}`;
          if (perfVersion !== lastGraphReadyPerfVersion) {
            lastGraphReadyPerfVersion = perfVersion;
            markBootPerf('notes-star.graph.ready', {
              relayout,
              nodeCount: nextNodes.length,
              edgeCount: nextEdges.length,
              duration: Math.round((getPerfNow() - startedAt) * 10) / 10,
            });
          }
        }

        if (currentNoteId.value && !visibleNodeIds.has(currentNoteId.value)) {
          currentNoteId.value = '';
        }
      } finally {
        suppressNodePositionWatch = false;
        isGraphUpdating.value = false;
        if (graphFilterQueued) {
          const queuedRelayout = graphRelayoutQueued;
          graphFilterQueued = false;
          graphRelayoutQueued = false;
          void applyGraphFilters(true, queuedRelayout);
        }
      }
    };

    const syncEdgesFromStore = async () => {
        if (isRefreshing.value) return;
        if (isGraphUpdating.value) {
            await nextTick();
            if (isGraphUpdating.value) return;
        }
        rebuildVisibleEdges();
    };

    const selectNote = async (noteId: string) => {
      currentNoteId.value = noteId;
      detailsTool.open();
    };

    const handleNoteUpdate = (note: NoteNode) => {
        // Update graph node data
        const key = noteKey(note.id);
        const node = nodes.value.find(n => n.id === key);
        if (node) {
            nodes.value = nodes.value.map(item => item.id === key
              ? { ...item, data: { ...item.data, ...buildGraphNodeData(note) } }
              : item);
            void refreshNodeInternals([key]).then(() => {
              const affectedEdgeIds = getAffectedEdgeIdsForNodes([key]);
              if (affectedEdgeIds.size > 0) {
                rebuildVisibleEdgesWithOptions({ rerouteEdgeIds: affectedEdgeIds });
              }
            });
        }
    };

    const handleNoteCreate = (note: NoteNode) => {
        const key = noteKey(note.id);
        let pos = { x: Math.random() * 500, y: Math.random() * 300 };

        // Try to place near source node if possible
        if (currentNoteId.value) {
            const sourceNode = nodes.value.find(n => n.id === currentNoteId.value);
            if (sourceNode) {
                pos = {
                    x: sourceNode.position.x + 50,
                    y: sourceNode.position.y + 50
                };
            }
        }

        const newNode: StarFlowNode = {
          id: key,
          deletable: false,
          position: pos,
          data: buildGraphNodeData(note),
          type: 'custom'
        };
        nodePositionCache.value = {
          ...nodePositionCache.value,
          [key]: { ...pos }
        };
        nodes.value = [...nodes.value, newNode];
        noteStore.addNoteToTab(props.tabId, note.id);
        selectNote(key);
    };

    const handleNoteDelete = (noteId: string) => {
        nodes.value = nodes.value.filter(n => n.id !== noteId);
        const { [noteId]: _removedNodePosition, ...restNodePositions } = nodePositionCache.value;
        nodePositionCache.value = restNodePositions;
        if (currentNoteId.value === noteId) {
            currentNoteId.value = '';
        }
    };

    const detailsTool = useNoteDetailsSource(props.tabId, {
      noteId: currentNoteId,
      update: handleNoteUpdate, remove: handleNoteDelete, create: handleNoteCreate,
    });

    watch(sourceEdgesVersion, async () => {
        if (!isActive.value) {
            inactiveGraphRefreshPending = true;
            return;
        }
        await syncEdgesFromStore();
    });

    watch(sourceNotesVersion, async () => {
        if (!isActive.value) {
            inactiveGraphRefreshPending = true;
            return;
        }
        if (initialGraphMountPending) return;
        if (!isRefreshing.value) {
            await applyGraphFilters(true, false);
        }
    });

    watch(viewProgram, async (value) => {
        noteStore.updateTabViewState(props.tabId, {
            viewProgram: normalizeNoteProgramChannel(value)
        });

        if (isGlobalGraph.value && isActive.value && !isRefreshing.value) {
            if (graphViewNeedsCustomFields.value && !currentGlobalGraphIncludesCustomFields()) {
                void refreshGraph(getAppliedDataProgram(), false);
                return;
            }
            scheduleGraphFilterApply();
        } else if (isGlobalGraph.value) {
            inactiveGraphRefreshPending = true;
        }
    }, { deep: true });

    onMounted(async () => {
        const hydratedFromQueryCache = (
          isGlobalGraph.value
          && noteStore.getTabNotes(props.tabId).length === 0
          && hydrateStarGraphQueryCache(buildGlobalGraphRequest())
        );
        if (starPerfEnabled) {
          markBootPerf('notes-star.mounted', {
            hasCachedNotes: noteStore.getTabNotes(props.tabId).length > 0,
            hydratedFromQueryCache,
            isGlobalGraph: isGlobalGraph.value,
          });
        }
        if (canUseCachedGlobalGraph()) {
            const shouldDeferRelayout = shouldDeferAutoRelayout(hasCachedNodePositions());
            await applyGraphFilters(true, false);
            if (shouldDeferRelayout) {
              scheduleDeferredInitialRelayout();
            }
            if (!isCachedGlobalGraphFresh()) {
              void nextTick(() => refreshGraph(getAppliedDataProgram(), false, { background: true }));
            }
            initialGraphMountPending = false;
            return;
        }
        await refreshGraph();
        initialGraphMountPending = false;
    });

    watch(isActive, async (active) => {
        if (!active) return;
        if (canUseCachedGlobalGraph()) {
            const shouldDeferRelayout = inactiveGraphRefreshPending && shouldDeferAutoRelayout(hasCachedNodePositions());
            await applyGraphFilters(true, false);
            inactiveGraphRefreshPending = false;
            if (shouldDeferRelayout) {
                scheduleDeferredInitialRelayout();
            }
            if (!isCachedGlobalGraphFresh()) {
                void nextTick(() => refreshGraph(getAppliedDataProgram(), false, { background: true }));
            }
            return;
        }
        inactiveGraphRefreshPending = false;
        await refreshGraph();
    });

    onUnmounted(() => {
        if (graphFilterTimer) {
            clearTimeout(graphFilterTimer);
            graphFilterTimer = null;
        }
        clearDeferredInitialRelayout();
        if (dragRerouteFrame !== null) {
            window.cancelAnimationFrame(dragRerouteFrame);
            dragRerouteFrame = null;
        }
    });

    const refreshGraph = async (
      program = getAppliedDataProgram(),
      persist: boolean = false,
      options: { background?: boolean } = {}
    ) => {
      if (isRefreshing.value) return;
      isRefreshing.value = true;
      try {
        let deferredStoreRefresh = false;
        const hadCachedNodePositions = hasCachedNodePositions();
        if (isGlobalGraph.value) {
          const normalizedProgram = normalizeNoteProgramChannel(program);
          const request = buildGlobalGraphRequest(normalizedProgram);
          const requestOptions = { signal: props.lifecycleSignal };
          if (options.background && canUseCachedGlobalGraph(normalizedProgram)) {
            void noteStore.queryNoteProgramForTab(props.tabId, request, requestOptions).then(result => {
              if (result?.data) {
                writeStarGraphQueryCache(request, result.data);
              }
            });
            deferredStoreRefresh = true;
          } else {
            const result = await noteStore.queryNoteProgramForTab(props.tabId, request, requestOptions);
            if (result?.data) {
              writeStarGraphQueryCache(request, result.data);
            }
          }
          if (persist) {
            noteStore.updateTabViewState(props.tabId, {
              dataProgram: normalizedProgram
            });
          }
        } else if (props.targetNoteId) {
          await noteStore.fetchConnectedComponentForTab(
              props.tabId,
              props.targetNoteId,
              props.graphMode === 'satellite' ? 'satellite' : 'planetary'
          );
        }

        if (!deferredStoreRefresh) {
          await applyGraphFilters(true, false);
          if (shouldDeferAutoRelayout(hadCachedNodePositions)) {
            scheduleDeferredInitialRelayout();
          }
        }
      } finally {
          isRefreshing.value = false;
      }
    };

    const relayoutGraph = async () => {
      await applyGraphFilters(true, true);
    };

    const onGraphDrag = (draggedNodes: StarFlowNode[], finished: boolean) => {
      cacheDraggedNodePositions(draggedNodes);
      const affectedEdgeIds = getAffectedEdgeIdsForNodes(draggedNodes.map(item => item.id));
      if (affectedEdgeIds.size > 0) scheduleDragReroute(affectedEdgeIds);
      if (finished) flushScheduledDragReroute();
    };

    // Handle Connection
    const onConnect = async (params: Connection) => {
        if (!ensureNoteWritable()) return;
        const tempEdge = buildGraphEdge({
            id: `e-${params.source}-${params.target}-${Date.now()}`,
            source_id: params.source,
            target_id: params.target,
            source_handle: params.sourceHandle ?? undefined,
            target_handle: params.targetHandle ?? undefined,
        });

        edges.value = [...edges.value, tempEdge];

        const persistedEdge = await noteStore.createEdge(
            params.source,
            params.target,
            params.sourceHandle ?? undefined,
            params.targetHandle ?? undefined
        );

        if (!persistedEdge) {
            edges.value = edges.value.filter(edge => edge.id !== tempEdge.id);
            ElMessage.error('创建边失败，已回滚');
            return;
        }

        edges.value = edges.value.map(edge => (
            edge.id === tempEdge.id
                ? buildGraphEdge(persistedEdge)
                : edge
        ));
        rebuildVisibleEdges(new Set([String(persistedEdge.id)]));
    };

    const deleteGraphEdge = async (id: string) => {
      if (!ensureNoteWritable()) return;
      const edge = edges.value.find(item => item.id === id);
      if (!edge) return;
      edges.value = edges.value.filter(item => item.id !== id);
      if (selectedEdgeId.value === id) selectedEdgeId.value = null;
      if (await noteStore.deleteEdge(edge.source, edge.target)) {
        removeEdgeCaches([id]);
        ElMessage.success('边已删除');
        return;
      }
      if (!edges.value.some(item => item.id === id)) edges.value = [...edges.value, edge];
      ElMessage.error('删除边失败，已恢复');
    };

    const deleteSelectedEdge = () => {
      if (selectedEdgeId.value) void deleteGraphEdge(selectedEdgeId.value);
    };

    const onGraphEdgesChange = (changeset: EdgeChangeset<StarFlowEdge>) => {
      const changes = changeset.toArray();
      for (const change of changes) {
        if (change.type === 'remove') void deleteGraphEdge(change.id);
        if (change.type === 'select') {
          if (change.selected) selectedEdgeId.value = change.id;
          else if (selectedEdgeId.value === change.id) selectedEdgeId.value = null;
        }
      }
      edges.value = new EdgeChangeset(changes.filter(change => change.type !== 'remove')).applyTo(edges.value);
    };

    const generateDefaultTitle = () => {
        const now = new Date();
        const yy = String(now.getFullYear()).slice(-2);
        const mm = String(now.getMonth() + 1).padStart(2, '0');
        const dd = String(now.getDate()).padStart(2, '0');
        const weekDays = ['日', '一', '二', '三', '四', '五', '六'];
        const weekDay = weekDays[now.getDay()];
        const hh = String(now.getHours()).padStart(2, '0');
        const min = String(now.getMinutes()).padStart(2, '0');

        return `${yy}${mm}${dd}周${weekDay}_${hh}${min}`;
    };

    // The store and API still enforce note/edge write permissions.
    const ensureNoteWritable = () => isActive.value && !props.lifecycleSignal?.aborted;

    const createNewNote = async (targetPosition?: { x: number, y: number }, format: 'html' | 'plate' = 'html') => {
      if (!ensureNoteWritable()) return;

      // If called from button click, targetPosition is MouseEvent
      let pos = targetPosition;
      if (pos && ((pos as any).preventDefault || (pos as any).type)) {
          pos = undefined;
      }

      if (!pos) {
           pos = { x: Math.random() * 500, y: Math.random() * 300 };
      }

      const defaultTitle = generateDefaultTitle();
      // Calculate center position or random
      const newNote = await noteStore.createDocument({ title: defaultTitle, format });
      if (newNote) {
        const key = noteKey(newNote.id);
        // Add to graph
        const newNode: StarFlowNode = {
          id: key,
          deletable: false,
          position: pos,
          data: buildGraphNodeData(newNote),
          type: 'custom'
        };
        nodePositionCache.value = {
          ...nodePositionCache.value,
          [key]: { ...pos }
        };
        nodes.value = [...nodes.value, newNode];
        noteStore.addNoteToTab(props.tabId, newNote.id);

        selectNote(key);
      }
    };

    onMounted(() => {
      if (!graphCanvas.value) return;
      canvas = mountStarGraphCanvas(graphCanvas.value);
      const onInitialized = (value: boolean) => { nodesInitialized.value = value; };
      watchEffect(() => {
        canvas?.render({
          nodes: nodes.value, edges: edges.value, onlyVisible: shouldOnlyRenderVisibleElements.value,
          active: isActive.value, onInitialized,
          busy: isGraphUpdating.value || isRefreshing.value,
          hasSelectedEdge: selectedEdgeId.value !== null, mode: props.graphMode,
          filters: props.filterTarget && isGlobalGraph.value ? {
            target: props.filterTarget, active: isActive.value, loading: isRefreshing.value,
            fields: filterFields.value,
            data: { value: dataProgram.value, change: value => { dataProgram.value = value; }, apply: applyDataProgram, reset: resetDataProgram },
            view: { value: viewProgram.value, change: value => { viewProgram.value = value; }, apply: applyViewProgram, reset: resetViewProgram },
          } : undefined,
          onDeleteEdge: deleteSelectedEdge, onRelayout: () => { void relayoutGraph(); },
          onCreate: format => { void createNewNote(undefined, format); },
          onRefresh: () => { void refreshGraph(); },
          onNodesChange: changes => {
            nodes.value = new NodeChangeset(changes.toArray().filter(change => change.type !== 'remove')).applyTo(nodes.value);
          },
          onEdgesChange: onGraphEdgesChange, onNodeClick: selectNote,
          onEdgeClick: id => { selectedEdgeId.value = id; },
          onPaneClick: () => { selectedEdgeId.value = null; currentNoteId.value = ''; },
          onPaneDoubleClick: position => { void createNewNote(position); },
          onDrag: onGraphDrag, onConnect,
        });
      }, { flush: 'post' });
    });
    onBeforeUnmount(() => {
      const mountedCanvas = canvas;
      canvas = undefined;
      // The route may be removed while its enclosing React root commits.
      queueMicrotask(() => mountedCanvas?.unmount());
    });

    watch(
      () => nodes.value.map(node => `${node.id}:${Math.round(node.position?.x ?? 0)}:${Math.round(node.position?.y ?? 0)}`).join('|'),
      () => {
        if (suppressNodePositionWatch) return;
        cacheNodePositions();
      },
      { flush: 'post' }
    );

    return () => h('div', { ref: graphCanvas, class: 'star-graph-host' });
  },
});

import { subscribeNoteTypePalette } from '@/features/notes/noteTypePaletteState';
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor';
import { EdgeChangeset, NodeChangeset, MarkerType, type Connection } from '@xyflow/react';
import {
  type NoteRepository,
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
} from '@/api/noteRepository';
import { useLayout } from '@/features/notes/graph/useLayout';
import { buildOrthogonalSegments, routeOrthogonalEdge } from '@/features/notes/graph/orthogonalEdgeRouter';
import { getNodeStyle, getOrderedNodeTypes, getOrderedNoteForms } from '@/features/notes/nodeConfig';
import { getNoteWeightScaleFactor } from '@/features/notes/noteWeight';
import { parseNoteProgress } from '@/features/notes/noteProgress';
import { isBootPerfEnabled, markBootPerf } from '@/utils/bootPerf';
import { createNoteSelection, type NoteDetailsState } from './noteDetailsState';
import type { StarFlowNode, StarFlowEdge } from './StarGraphCanvas';
import type { StarGraphViewState } from './starGraphOutlet';

const NOTES_STAR_GRAPH_QUERY_CACHE_KEY = 'codeyun:notes:star-graph-query-cache:v2';
const NOTES_STAR_GRAPH_QUERY_CACHE_TTL_MS = 5 * 60 * 1000;

type GraphMode = 'global' | 'planetary' | 'satellite';
type GraphEdgeRecord = Pick<NoteEdge, 'id' | 'label' | 'source_handle' | 'target_handle'> & {
  source_id: NoteRef;
  target_id: NoteRef;
};

export interface StarGraphViewport {
  active: boolean;
  filterTarget: HTMLElement | null;
}

export interface StarGraphControllerOptions extends StarGraphViewport {
  tabId: string;
  workspaceSignal: AbortSignal;
  owner: string;
  token: string | null;
  targetNoteId?: string;
  graphMode?: GraphMode;
  repository: NoteRepository;
  details: NoteDetailsState;
  notice: (notice: HtmlEditorNotice) => void;
}

/** Owns query, layout and editing for one open graph tab. */
export function mountStarGraphController(props: StarGraphControllerOptions, canvas: StarGraphViewState) {
    const { tabId, repository: noteStore, graphMode, details, notice } = props;
    const lifetime = new AbortController();
    const signal = AbortSignal.any([lifetime.signal, props.workspaceSignal]);
    let { active, filterTarget } = props;
    const session = () => noteStore.getTabSession(tabId);
    const sourceNotes = () => noteStore.getTabNotes(tabId);
    const sourceEdges = () => noteStore.getTabEdges(tabId);
    const sourceNotesVersion = () => `${session()?.noteDataVersion ?? 0}:${noteStore.noteRevision}`;
    const sourceEdgesVersion = () => `${session()?.edgeDataVersion ?? 0}:${noteStore.edgeRevision}`;
    const starPerfEnabled = isBootPerfEnabled();
    const getPerfNow = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());
    let lastGraphReadyPerfVersion = '';


    let nodesInitialized = false;
    const nodeReadyListeners = new Set<() => void>();
    let nodePositionCache: Record<string, { x: number; y: number }> = {};
    let edgeHandleCache: Record<string, { sourceHandle?: string; targetHandle?: string }> = {};
    let edgeRouteCache: Record<string, any[]> = {};
    let edgeLocalRouteCache: Record<string, Array<{ x: number; y: number }>> = {};
    let suppressNodePositionWatch = false;
    let dragRerouteFrame: number | null = null;
    let pendingDragEdgeIds = new Set<string>();

    const selection = createNoteSelection();
    let graphFilterQueued = false;
    let graphRelayoutQueued = false;
    let inactiveGraphRefreshPending = false;
    let initialGraphMountPending = true;
    let graphFilterTimer: ReturnType<typeof setTimeout> | null = null;
    let deferredInitialRelayoutTimer: ReturnType<typeof setTimeout> | null = null;
    const isGlobalGraph = !graphMode || graphMode === 'global';
    const getAppliedDataProgram = () => normalizeNoteProgramChannel(
      session()?.viewState.dataProgram ?? createDefaultRecentMonthProgram('start_at')
    );
    const getViewProgram = () => normalizeNoteProgramChannel(
      session()?.viewState.viewProgram ?? createIncludeAllProgram()
    );
    const state = {
      nodes: [] as StarFlowNode[], edges: [] as StarFlowEdge[], selectedEdgeId: null as string | null,
      isRefreshing: false, isGraphUpdating: false,
      dataProgram: getAppliedDataProgram(), viewProgram: getViewProgram(),
    };
    const getFilterFields = () => ({
        categories: getOrderedNodeTypes().map(({ id, label }) => ({ value: id, label })),
        forms: getOrderedNoteForms().map(({ id, label }) => ({ value: id, label })),
    });
    let filterFields = getFilterFields();
    const graphViewNeedsCustomFields = () => noteProgramChannelNeedsCustomFieldsLocally(state.viewProgram);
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

    const hashStarGraphCacheToken = (value: string) => {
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

      const cachedHandles = edgeHandleCache[edge.id];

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
        edgeRouteCache[edge.id] || edgeLocalRouteCache[edge.id]
          ? {
              elkSections: edgeRouteCache[edge.id],
              routePoints: options?.includeLocalRoute === false ? undefined : edgeLocalRouteCache[edge.id]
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
      await refreshGraph(state.dataProgram, true);
    };

    const resetDataProgram = () => {
      updateView({ dataProgram: createDefaultRecentMonthProgram('start_at') });
    };

    const applyViewProgram = () => {
      setViewProgram(cloneNoteProgramChannel(state.viewProgram));
    };

    const resetViewProgram = () => {
      setViewProgram(createIncludeAllProgram());
    };

    const buildGlobalGraphRequest = (program = getAppliedDataProgram()) => (
      buildScanNoteProgramRequest(normalizeNoteProgramChannel(program), {
        include_custom_fields: graphViewNeedsCustomFields(),
        limit: 5000,
        include_edges: true
      })
    );

    // Query results may contain private notes. Both storage tiers use the mounting account's scope.
    const queryCacheKey = props.token && props.owner !== 'local'
      ? `${NOTES_STAR_GRAPH_QUERY_CACHE_KEY}:${props.owner}:${hashStarGraphCacheToken(props.token)}:${tabId}`
      : undefined;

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
      if (!queryCacheKey || typeof window === 'undefined') {
        return null;
      }
      try {
        return parseStarGraphQueryCachePayload(window.localStorage.getItem(queryCacheKey), request);
      } catch {
        return null;
      }
    };

    const writeStarGraphQueryCache = (request: NoteProgramRequest, data: NoteProgramResponse) => {
      if (!queryCacheKey || typeof window === 'undefined') {
        return;
      }
      try {
        const payload: StarGraphQueryCachePayload = {
          savedAt: Date.now(),
          request,
          data,
        };
        window.localStorage.setItem(queryCacheKey, JSON.stringify(payload));
      } catch {
        // Storage may be unavailable or full; the live query result remains the source of truth.
      }
    };

    const hydrateStarGraphQueryCache = (request: NoteProgramRequest) => {
      const cached = readStarGraphQueryCache(request);
      if (!cached) {
        return false;
      }
      noteStore.applyQueryResponseToTab(tabId, cached.request, cached.data, {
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
      const lastQuery = session()?.lastQuery as { result?: { include_custom_fields?: boolean } } | null | undefined;
      return Boolean(lastQuery?.result?.include_custom_fields);
    };

    const canUseCachedGlobalGraph = (program = getAppliedDataProgram()) => {
      if (!isGlobalGraph) return false;
      const currentSession = session();
      if (!currentSession || currentSession.noteIds.length === 0) return false;
      return areNoteRequestsEquivalent(currentSession.lastQuery, buildGlobalGraphRequest(program));
    };

    const isCachedGlobalGraphFresh = () => {
      const loadedAt = session()?.lastLoadedAt || 0;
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

    const hasCachedNodePositions = () => Object.keys(nodePositionCache).length > 0;

    const shouldDeferAutoRelayout = (hadCachedNodePositions: boolean = hasCachedNodePositions()) => (
      isGlobalGraph
      && shouldAutoRelayoutGraph()
      && sourceEdges().length > 0
      && !hadCachedNodePositions
    );

    const scheduleDeferredInitialRelayout = () => {
      if (signal.aborted) return;
      clearDeferredInitialRelayout();
      deferredInitialRelayoutTimer = setTimeout(() => {
        deferredInitialRelayoutTimer = null;
        if (!active) {
          inactiveGraphRefreshPending = true;
          return;
        }
        if (state.isRefreshing || state.isGraphUpdating) {
          scheduleDeferredInitialRelayout();
          return;
        }
        void applyGraphFilters(true, true);
      }, 16);
    };

    const waitForAnimationFrame = () =>
      new Promise<void>(resolve => {
        window.requestAnimationFrame(() => resolve());
      });

    const waitForNodesReady = async () => {
      if (state.nodes.length === 0) {
        return;
      }

      if (nodesInitialized || signal.aborted) {
        return;
      }

      await new Promise<void>(resolve => {
        const finish = () => {
          nodeReadyListeners.delete(finish);
          window.clearTimeout(timer);
          resolve();
        };
        const timer = window.setTimeout(finish, 500);
        nodeReadyListeners.add(finish);
      });
    };

    const refreshNodeInternals = async (nodeIds?: string[]) => {
      await waitForAnimationFrame();
      if (signal.aborted) return;
      canvas.updateHandles(nodeIds ?? state.nodes.map(node => node.id));
      await waitForNodesReady();
    };

    const refreshRenderedEdges = (graphEdges = state.edges) => {
      updateView({ edges: graphEdges.map(edge => ({
        ...edge,
        data: edge.data ? { ...edge.data } : edge.data
      })) });
    };

    const cacheNodePositions = (graphNodes = state.nodes) => {
      const nextCache = { ...nodePositionCache };
      graphNodes.forEach(node => {
        const id = String(node.id);
        nextCache[id] = {
          x: Number(node.position?.x) || 0,
          y: Number(node.position?.y) || 0
        };
      });
      nodePositionCache = nextCache;
    };

    const cacheDraggedNodePositions = (graphNodes: Array<{ id: string; position?: { x?: number; y?: number } }> = []) => {
      if (graphNodes.length === 0) return;

      const nextCache = { ...nodePositionCache };
      graphNodes.forEach(node => {
        const id = String(node.id);
        nextCache[id] = {
          x: Number(node.position?.x) || 0,
          y: Number(node.position?.y) || 0
        };
      });
      nodePositionCache = nextCache;
    };

    const buildNodeLookup = (
      graphNodes = state.nodes,
      options: {
        useCachedPositions?: boolean;
      } = {}
    ) => {
      const useCachedPositions = options.useCachedPositions ?? false;

      return new Map(graphNodes.map(node => {
        const id = String(node.id);
        const cachedPosition = useCachedPositions ? nodePositionCache[id] : null;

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

    const cacheEdgeHandles = (graphEdges = state.edges) => {
      const nextCache = { ...edgeHandleCache };
      graphEdges.forEach(edge => {
        nextCache[String(edge.id)] = {
          sourceHandle: edge.sourceHandle ?? undefined,
          targetHandle: edge.targetHandle ?? undefined
        };
      });
      edgeHandleCache = nextCache;
    };

    const cacheEdgeRoutes = (graphEdges = state.edges) => {
      const nextCache = { ...edgeRouteCache };
      graphEdges.forEach(edge => {
        if (Array.isArray(edge.data?.elkSections) && edge.data.elkSections.length > 0) {
          nextCache[String(edge.id)] = edge.data.elkSections;
        }
      });
      edgeRouteCache = nextCache;
    };

    const cacheLocalEdgeRoutes = (graphEdges = state.edges) => {
      const nextCache = { ...edgeLocalRouteCache };
      graphEdges.forEach(edge => {
        if (Array.isArray(edge.data?.routePoints) && edge.data.routePoints.length > 1) {
          nextCache[String(edge.id)] = edge.data.routePoints;
        }
      });
      edgeLocalRouteCache = nextCache;
    };

    const clearLocalEdgeRoutes = (edgeIds: string[]) => {
      if (edgeIds.length === 0) return;
      const nextCache = { ...edgeLocalRouteCache };
      edgeIds.forEach(edgeId => {
        delete nextCache[edgeId];
      });
      edgeLocalRouteCache = nextCache;
    };

    const removeEdgeCaches = (edgeIds: string[]) => {
      if (edgeIds.length === 0) return;

      const nextHandleCache = { ...edgeHandleCache };
      const nextElkRouteCache = { ...edgeRouteCache };
      const nextLocalRouteCache = { ...edgeLocalRouteCache };

      edgeIds.forEach(edgeId => {
        delete nextHandleCache[edgeId];
        delete nextElkRouteCache[edgeId];
        delete nextLocalRouteCache[edgeId];
      });

      edgeHandleCache = nextHandleCache;
      edgeRouteCache = nextElkRouteCache;
      edgeLocalRouteCache = nextLocalRouteCache;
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
      const localRoute = edgeLocalRouteCache[edgeId];
      if (Array.isArray(localRoute) && localRoute.length > 1) {
        return localRoute;
      }
      return extractHintPointsFromSections(edgeRouteCache[edgeId]);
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
      const nextLocalRouteCache = { ...edgeLocalRouteCache };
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

      edgeLocalRouteCache = nextLocalRouteCache;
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

      const nodeLookup = buildNodeLookup(state.nodes, {
        useCachedPositions: true
      });
      const currentEdges = state.edges;
      const currentEdgeIds = new Set(currentEdges.map(edge => String(edge.id)));
      const nextLocalRouteCache = { ...edgeLocalRouteCache };
      const occupiedSegments: ReturnType<typeof buildOrthogonalSegments> = [];
      const edgeIndexMap = new Map(currentEdges.map((edge, index) => [String(edge.id), index]));

      const affectedEdges = sourceEdges()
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

      updateView({ edges: nextEdges });
      edgeLocalRouteCache = nextLocalRouteCache;
      cacheEdgeHandles(nextEdges);
      cacheLocalEdgeRoutes(nextEdges);
    };

    const rebuildVisibleEdges = (rerouteEdgeIds?: Set<string>) => {
      const nodeIds = new Set(state.nodes.map(node => String(node.id)));
      const nodeLookup = new Map(state.nodes.map(node => [String(node.id), node]));
      const graphEdges = sourceEdges()
        .filter(edge => nodeIds.has(noteKey(edge.source_id)) && nodeIds.has(noteKey(edge.target_id)))
        .map(edge => buildGraphEdge(edge, {
          nodeLookup,
          preferDynamicHandles: true
        }));

      const nextEdges = shouldUseDetailedEdgeRouting(state.nodes, graphEdges)
        ? routeGraphEdges(state.nodes, graphEdges, { rerouteEdgeIds })
        : graphEdges;
      updateView({ edges: nextEdges });
      cacheEdgeHandles(nextEdges);
      cacheLocalEdgeRoutes(nextEdges);
    };

    const rebuildVisibleEdgesWithOptions = (options: {
      rerouteEdgeIds?: Set<string>;
      rerouteAll?: boolean;
    } = {}) => {
      const nodeIds = new Set(state.nodes.map(node => String(node.id)));
      const nodeLookup = new Map(state.nodes.map(node => [String(node.id), node]));
      const graphEdges = sourceEdges()
        .filter(edge => nodeIds.has(noteKey(edge.source_id)) && nodeIds.has(noteKey(edge.target_id)))
        .map(edge => buildGraphEdge(edge, {
          nodeLookup,
          preferDynamicHandles: true
        }));

      const nextEdges = shouldUseDetailedEdgeRouting(state.nodes, graphEdges)
        ? routeGraphEdges(state.nodes, graphEdges, options)
        : graphEdges;
      updateView({ edges: nextEdges });
      cacheEdgeHandles(nextEdges);
      cacheLocalEdgeRoutes(nextEdges);
    };

    const getAffectedEdgeIdsForNodes = (nodeIds: Iterable<string>) => {
      const draggedNodeIds = new Set(Array.from(nodeIds, nodeId => String(nodeId)));
      return new Set(
        sourceEdges()
          .filter(edge => draggedNodeIds.has(noteKey(edge.source_id)) || draggedNodeIds.has(noteKey(edge.target_id)))
          .map(edge => String(edge.id))
      );
    };

    const flushScheduledDragReroute = () => {
      if (dragRerouteFrame !== null) {
        window.cancelAnimationFrame(dragRerouteFrame);
        dragRerouteFrame = null;
      }

      if (state.isRefreshing || state.isGraphUpdating) {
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
      const filteredNotes = isGlobalGraph
        ? applyNoteProgramChannelLocally(sourceNotes(), state.viewProgram)
        : sourceNotes();
      const visibleNodeIds = new Set(filteredNotes.map(note => noteKey(note.id)));
      const filteredEdges = sourceEdges().filter(edge =>
        visibleNodeIds.has(noteKey(edge.source_id)) && visibleNodeIds.has(noteKey(edge.target_id))
      );

      return {
        filteredNotes,
        filteredEdges,
        visibleNodeIds
      };
    };

    const shouldAutoRelayoutGraph = () => {
      const noteCount = sourceNotes().length;
      const edgeCount = sourceEdges().length;
      return noteCount <= AUTO_LAYOUT_NODE_LIMIT && edgeCount <= AUTO_LAYOUT_EDGE_LIMIT;
    };

    const getFallbackNodePosition = (index: number) => {
      const cachedPositions = Object.values(nodePositionCache);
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
      const cachedPosition = useCachedPosition ? nodePositionCache[key] : null;
      return {
        id: key,
        deletable: false,
        position: cachedPosition ? { ...cachedPosition } : getFallbackNodePosition(index),
        data: buildGraphNodeData(note),
        type: 'custom'
      };
    };

    const applyGraphFilters = async (force: boolean = false, relayout: boolean = false) => {
      if (signal.aborted) return;
      if (!force && state.isRefreshing) return;
      if (state.isGraphUpdating) {
        graphFilterQueued = true;
        graphRelayoutQueued = graphRelayoutQueued || relayout;
        return;
      }
      const startedAt = starPerfEnabled ? getPerfNow() : 0;
      updateView({ isGraphUpdating: true });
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
          if (signal.aborted) return;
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
        updateView({ edges: [], nodes: nextNodes });
        if (hasVisibleEdges) {
          await refreshNodeInternals(nextNodes.map(node => String(node.id)));
        }
        if (signal.aborted) return;
        updateView({ edges: nextEdges });
        if (detailedRenderRefresh) {
          await refreshNodeInternals(nextNodes.map(node => String(node.id)));
          if (signal.aborted) return;
          refreshRenderedEdges(nextEdges);
        }
        cacheNodePositions(nextNodes);
        cacheEdgeHandles(nextEdges);
        cacheEdgeRoutes(nextEdges);
        cacheLocalEdgeRoutes(nextEdges);

        if (starPerfEnabled) {
          const perfVersion = `${session()?.noteDataVersion ?? 0}:${session()?.edgeDataVersion ?? 0}:${nextNodes.length}:${nextEdges.length}:${relayout ? 1 : 0}`;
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

        if (selection.getNoteId() && !visibleNodeIds.has(selection.getNoteId())) {
          selection.setNoteId('');
        }
      } finally {
        suppressNodePositionWatch = false;
        updateView({ isGraphUpdating: false });
        if (graphFilterQueued) {
          const queuedRelayout = graphRelayoutQueued;
          graphFilterQueued = false;
          graphRelayoutQueued = false;
          void applyGraphFilters(true, queuedRelayout);
        }
      }
    };

    const selectNote = (noteId: string) => {
      selection.setNoteId(noteId);
      details.open(tabId);
    };

    const handleNoteUpdate = (note: NoteNode) => {
        // Update graph node data
        const key = noteKey(note.id);
        const node = state.nodes.find(n => n.id === key);
        if (node) {
            updateView({ nodes: state.nodes.map(item => item.id === key
              ? { ...item, data: { ...item.data, ...buildGraphNodeData(note) } }
              : item) });
            void refreshNodeInternals([key]).then(() => {
              if (signal.aborted) return;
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
        if (selection.getNoteId()) {
            const sourceNode = state.nodes.find(n => n.id === selection.getNoteId());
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
        nodePositionCache = {
          ...nodePositionCache,
          [key]: { ...pos }
        };
        updateView({ nodes: [...state.nodes, newNode] });
        noteStore.addNoteToTab(tabId, note.id);
        selectNote(key);
    };

    const handleNoteDelete = (noteId: string) => {
        updateView({ nodes: state.nodes.filter(n => n.id !== noteId) });
        const { [noteId]: _removedNodePosition, ...restNodePositions } = nodePositionCache;
        nodePositionCache = restNodePositions;
        if (selection.getNoteId() === noteId) {
            selection.setNoteId('');
        }
    };

    let notesVersion = sourceNotesVersion();
    let edgesVersion = sourceEdgesVersion();
    const onTabData = () => {
        if (signal.aborted) return;
        const nextNotesVersion = sourceNotesVersion();
        const nextEdgesVersion = sourceEdgesVersion();
        const notesChanged = notesVersion !== nextNotesVersion;
        const edgesChanged = edgesVersion !== nextEdgesVersion;
        notesVersion = nextNotesVersion;
        edgesVersion = nextEdgesVersion;
        if (!notesChanged && !edgesChanged) return;
        if (!active) {
          inactiveGraphRefreshPending = true;
          return;
        }
        if ((initialGraphMountPending || state.isRefreshing) && !state.isGraphUpdating) return;
        if (notesChanged || state.isGraphUpdating) void applyGraphFilters(true, false);
        else rebuildVisibleEdges();
    };

    const setViewProgram = (value: NoteProgramChannel) => {
        if (signal.aborted) return;
        updateView({ viewProgram: value });
        noteStore.updateTabViewState(tabId, {
            viewProgram: normalizeNoteProgramChannel(value)
        });

        if (isGlobalGraph && active && !state.isRefreshing) {
            if (graphViewNeedsCustomFields() && !currentGlobalGraphIncludesCustomFields()) {
                void refreshGraph(getAppliedDataProgram(), false);
                return;
            }
            scheduleGraphFilterApply();
        } else if (isGlobalGraph) {
            inactiveGraphRefreshPending = true;
        }
    };

    const initializeGraph = async () => {
        const hydratedFromQueryCache = (
          isGlobalGraph
          && noteStore.getTabNotes(tabId).length === 0
          && hydrateStarGraphQueryCache(buildGlobalGraphRequest())
        );
        if (starPerfEnabled) {
          markBootPerf('notes-star.mounted', {
            hasCachedNotes: noteStore.getTabNotes(tabId).length > 0,
            hydratedFromQueryCache,
            isGlobalGraph: isGlobalGraph,
          });
        }
        if (canUseCachedGlobalGraph()) {
            const shouldDeferRelayout = shouldDeferAutoRelayout(hasCachedNodePositions());
            await applyGraphFilters(true, false);
            if (shouldDeferRelayout) {
              scheduleDeferredInitialRelayout();
            }
            if (!isCachedGlobalGraphFresh()) {
              void refreshGraph(getAppliedDataProgram(), false, { background: true });
            }
            initialGraphMountPending = false;
            return;
        }
        await refreshGraph();
        initialGraphMountPending = false;
    };

    const reactivateGraph = async () => {
        if (canUseCachedGlobalGraph()) {
            const shouldDeferRelayout = inactiveGraphRefreshPending && shouldDeferAutoRelayout(hasCachedNodePositions());
            await applyGraphFilters(true, false);
            inactiveGraphRefreshPending = false;
            if (shouldDeferRelayout) {
                scheduleDeferredInitialRelayout();
            }
            if (!isCachedGlobalGraphFresh()) {
                void refreshGraph(getAppliedDataProgram(), false, { background: true });
            }
            return;
        }
        inactiveGraphRefreshPending = false;
        await refreshGraph();
    };

    const dispose = () => {
        signal.removeEventListener('abort', dispose);
        if (lifetime.signal.aborted) return;
        lifetime.abort();
        stopDetails();
        stopTabData();
        stopPalette();
        for (const finish of nodeReadyListeners) finish();
        if (graphFilterTimer) {
            clearTimeout(graphFilterTimer);
            graphFilterTimer = null;
        }
        clearDeferredInitialRelayout();
        if (dragRerouteFrame !== null) {
            window.cancelAnimationFrame(dragRerouteFrame);
            dragRerouteFrame = null;
        }
    };

    const refreshGraph = async (
      program = getAppliedDataProgram(),
      persist: boolean = false,
      options: { background?: boolean } = {}
    ) => {
      if (signal.aborted || state.isRefreshing) return;
      updateView({ isRefreshing: true });
      try {
        let deferredStoreRefresh = false;
        const hadCachedNodePositions = hasCachedNodePositions();
        if (isGlobalGraph) {
          const normalizedProgram = normalizeNoteProgramChannel(program);
          const request = buildGlobalGraphRequest(normalizedProgram);
          const requestOptions = { signal };
          if (options.background && canUseCachedGlobalGraph(normalizedProgram)) {
            void noteStore.queryNoteProgramForTab(tabId, request, requestOptions).then(result => {
              if (!signal.aborted && result?.data) {
                writeStarGraphQueryCache(request, result.data);
              }
            });
            deferredStoreRefresh = true;
          } else {
            const result = await noteStore.queryNoteProgramForTab(tabId, request, requestOptions);
            if (signal.aborted) return;
            if (result?.data) {
              writeStarGraphQueryCache(request, result.data);
            }
          }
          if (persist) {
            noteStore.updateTabViewState(tabId, {
              dataProgram: normalizedProgram
            });
          }
        } else if (props.targetNoteId) {
          await noteStore.fetchConnectedComponentForTab(
              tabId,
              props.targetNoteId,
              graphMode === 'satellite' ? 'satellite' : 'planetary'
          );
        }

        if (!signal.aborted && !deferredStoreRefresh) {
          await applyGraphFilters(true, false);
          if (shouldDeferAutoRelayout(hadCachedNodePositions)) {
            scheduleDeferredInitialRelayout();
          }
        }
      } finally {
          updateView({ isRefreshing: false });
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

        updateView({ edges: [...state.edges, tempEdge] });

        const persistedEdge = await noteStore.createEdge(
            params.source,
            params.target,
            params.sourceHandle ?? undefined,
            params.targetHandle ?? undefined
        );

        if (signal.aborted) return;
        if (!persistedEdge) {
            updateView({ edges: state.edges.filter(edge => edge.id !== tempEdge.id) });
            notice({ kind: 'error', message: '创建边失败，已回滚' });
            return;
        }

        updateView({ edges: state.edges.map(edge => (
            edge.id === tempEdge.id
                ? buildGraphEdge(persistedEdge)
                : edge
        )) });
        rebuildVisibleEdges(new Set([String(persistedEdge.id)]));
    };

    const deleteGraphEdge = async (id: string) => {
      if (!ensureNoteWritable()) return;
      const edge = state.edges.find(item => item.id === id);
      if (!edge) return;
      updateView({ edges: state.edges.filter(item => item.id !== id) });
      if (state.selectedEdgeId === id) updateView({ selectedEdgeId: null });
      const deleted = await noteStore.deleteEdge(edge.source, edge.target);
      if (signal.aborted) return;
      if (deleted) {
        removeEdgeCaches([id]);
        notice({ kind: 'success', message: '边已删除' });
        return;
      }
      if (!state.edges.some(item => item.id === id)) updateView({ edges: [...state.edges, edge] });
      notice({ kind: 'error', message: '删除边失败，已恢复' });
    };

    const deleteSelectedEdge = () => {
      if (state.selectedEdgeId) void deleteGraphEdge(state.selectedEdgeId);
    };

    const onGraphEdgesChange = (changeset: EdgeChangeset<StarFlowEdge>) => {
      const changes = changeset.toArray();
      for (const change of changes) {
        if (change.type === 'remove') void deleteGraphEdge(change.id);
        if (change.type === 'select') {
          if (change.selected) updateView({ selectedEdgeId: change.id });
          else if (state.selectedEdgeId === change.id) updateView({ selectedEdgeId: null });
        }
      }
      updateView({ edges: new EdgeChangeset(changes.filter(change => change.type !== 'remove')).applyTo(state.edges) });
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
    const ensureNoteWritable = () => active && !signal.aborted;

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
      if (!signal.aborted && newNote) {
        const key = noteKey(newNote.id);
        // Add to graph
        const newNode: StarFlowNode = {
          id: key,
          deletable: false,
          position: pos,
          data: buildGraphNodeData(newNote),
          type: 'custom'
        };
        nodePositionCache = {
          ...nodePositionCache,
          [key]: { ...pos }
        };
        updateView({ nodes: [...state.nodes, newNode] });
        noteStore.addNoteToTab(tabId, newNote.id);

        selectNote(key);
      }
    };

    const onInitialized = (value: boolean) => {
        nodesInitialized = value;
        if (value) for (const finish of nodeReadyListeners) finish();
    };

    const publish = () => {
        canvas.publish({
          nodes: state.nodes, edges: state.edges,
          onlyVisible: isGlobalGraph && state.edges.length === 0 && state.nodes.length > 120,
          active, onInitialized,
          busy: state.isGraphUpdating || state.isRefreshing,
          hasSelectedEdge: state.selectedEdgeId !== null, mode: graphMode,
          filters: filterTarget && isGlobalGraph ? {
            target: filterTarget, active, loading: state.isRefreshing,
            fields: filterFields,
            data: { value: state.dataProgram, change: value => { updateView({ dataProgram: value }); }, apply: applyDataProgram, reset: resetDataProgram },
            view: { value: state.viewProgram, change: value => { setViewProgram(value); }, apply: applyViewProgram, reset: resetViewProgram },
          } : undefined,
          onDeleteEdge: deleteSelectedEdge, onRelayout: () => { void relayoutGraph(); },
          onCreate: format => { void createNewNote(undefined, format); },
          onRefresh: () => { void refreshGraph(); },
          onNodesChange: changes => {
            const applicable = changes.toArray().filter(change => change.type !== 'remove');
            if (!applicable.length) return;
            updateView({ nodes: new NodeChangeset(applicable).applyTo(state.nodes) });
            if (!suppressNodePositionWatch && applicable.some(change => change.type === 'position')) cacheNodePositions();
          },
          onEdgesChange: onGraphEdgesChange, onNodeClick: selectNote,
          onEdgeClick: id => { updateView({ selectedEdgeId: id }); },
          onPaneClick: () => { updateView({ selectedEdgeId: null }); selection.setNoteId(''); },
          onPaneDoubleClick: position => { void createNewNote(position); },
          onDrag: onGraphDrag, onConnect,
        });
    };
    let publishPending = false;
    const schedulePublish = () => {
        if (signal.aborted || publishPending) return;
        publishPending = true;
        queueMicrotask(() => {
            publishPending = false;
            if (!signal.aborted) publish();
        });
    };
    const updateView = (patch: Partial<typeof state>) => {
        if (signal.aborted) return;
        Object.assign(state, patch);
        schedulePublish();
    };

    signal.throwIfAborted();
    const stopDetails = details.register(tabId, {
        ...selection, update: handleNoteUpdate, remove: handleNoteDelete, create: handleNoteCreate,
    });
    const stopTabData = noteStore.subscribeTabData(onTabData);
    const stopPalette = subscribeNoteTypePalette(() => {
        filterFields = getFilterFields();
        schedulePublish();
    });
    signal.addEventListener('abort', dispose, { once: true });
    publish();
    void initializeGraph();
    return {
        setViewport(next: StarGraphViewport) {
            if (signal.aborted || (active === next.active && filterTarget === next.filterTarget)) return;
            const reactivated = !active && next.active;
            active = next.active;
            filterTarget = next.filterTarget;
            schedulePublish();
            if (reactivated && !initialGraphMountPending) void reactivateGraph();
        },
        dispose,
    };
}

import { Camera } from '@/core/stage/Camera';
import { Project } from '@/core/Project';
import { Vector } from '@graphif/data-structures';
import { createViewStateStore } from './viewState';

/** Restore on the first successful upstream reset, after canvas dimensions exist.
 * Subsequent user-requested resets retain their normal behavior. */
export class PersistentCamera extends Camera {
  static id = 'camera';
  private viewStore?: ReturnType<typeof createViewStateStore>;
  private initialized = false;
  private deferred = false;
  private nextSave = 0;
  constructor(private readonly graph: Project) { super(graph); }
  configure(key: string) { this.viewStore = createViewStateStore(key, localStorage); }
  /** Lazy open: the stage is empty until the snapshot; take the first view only after release(). */
  defer() { this.deferred = true; }
  release() { this.deferred = false; this.reset(); }
  private focusPoint?: Vector;
  /** Centre a `?node=` target now and keep it centred through the opening resets (the upstream
   * first-ticks reset, lazy-open release), which would otherwise frame the whole graph instead. */
  focus(point: Vector) {
    this.focusPoint = point.clone();
    this.location = point.clone(); this.targetLocationByScale = point.clone();
    this.speed = Vector.getZero(); this.accelerateCommander = Vector.getZero();
    this.readable();
  }
  /** A focused node is shown at a readable size: at least 1:1, never zoomed out to the whole graph. */
  private readable() { if (this.currentScale < 1) this.currentScale = this.targetScale = 1; }
  override reset() {
    super.reset();
    if (this.focusPoint) { this.location = this.focusPoint.clone(); this.targetLocationByScale = this.focusPoint.clone(); this.readable(); }
    if (this.deferred || this.initialized || !this.graph.renderer.w || !this.graph.renderer.h) return;
    this.initialized = true;
    const saved = this.viewStore?.read();
    if (saved) {
      this.currentScale = this.targetScale = saved.scale;
      this.location = new Vector(saved.x, saved.y);
      this.targetLocationByScale = this.location.clone();
    }
    if (this.focusPoint) { this.location = this.focusPoint.clone(); this.targetLocationByScale = this.focusPoint.clone(); this.readable(); }
  }
  /** Same fit and center as a first open, persisted immediately without a PRG edit. */
  resetView() {
    if (!this.initialized) return;
    super.reset();
    this.speed = Vector.getZero();
    this.accelerateCommander = Vector.getZero();
    this.saveView();
    this.graph.renderer.tick();
  }
  saveView() {
    if (this.initialized) this.viewStore?.write({ scale: this.currentScale, x: this.location.x, y: this.location.y });
  }
  override tick() {
    super.tick();
    if (performance.now() >= this.nextSave) { this.nextSave = performance.now() + 250; this.saveView(); }
  }
}

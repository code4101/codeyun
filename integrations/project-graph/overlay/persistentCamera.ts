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
  override reset() {
    super.reset();
    if (this.deferred || this.initialized || !this.graph.renderer.w || !this.graph.renderer.h) return;
    this.initialized = true;
    const saved = this.viewStore?.read();
    if (saved) {
      this.currentScale = this.targetScale = saved.scale;
      this.location = new Vector(saved.x, saved.y);
      this.targetLocationByScale = this.location.clone();
    }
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

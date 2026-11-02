import type { Value } from "platejs";
import type { Entity } from "@/core/stage/stageObject/abstract/StageEntity";

/** Upstream DetailsManager with its Plate/markdown stack (~1/3 of the editor bundle) loaded
 * after the canvas shows, not before. The API stays synchronous: until the stack is loaded
 * (normally a few seconds after open, see loadDetailsMarkdown) conversions use plain text,
 * which is never cached, so the exact markdown replaces it once available. */
type Converters = typeof import("./detailsMarkdown");
let converters: Converters | undefined;
let loading: Promise<Converters> | undefined;
export function loadDetailsMarkdown() {
  return loading ??= import("./detailsMarkdown").then(module => (converters = module), error => { loading = undefined; throw error; });
}

function plainText(details: Value): string {
  const block = (node: any): string => typeof node?.text === "string" ? node.text : Array.isArray(node?.children) ? node.children.map(block).join("") : "";
  return details.map(block).join("\n");
}
function plainDetails(md: string): Value {
  return md.split("\n").map(line => ({ type: "p", children: [{ text: line }] }));
}

export class DetailsManager {
  constructor(private entity: Entity) {}

  public isEmpty() {
    if (this.entity.details.length === 0) return true;
    const firstItem = this.entity.details[0];
    return firstItem.type === "p" && (firstItem.children[0] as { text?: string }).text === "";
  }

  public getBeSearchingText(): string {
    return this.isEmpty() ? "" : DetailsManager.detailsToMarkdown(this.entity.details);
  }

  private cacheMap: Map<Value, string> = new Map();
  public getRenderStageString(): string {
    if (this.isEmpty()) return "";
    const cached = this.cacheMap.get(this.entity.details);
    if (cached !== undefined) return cached;
    const markdown = DetailsManager.detailsToMarkdown(this.entity.details).replace("\n\n", "\n");
    if (converters) this.cacheMap.set(this.entity.details, markdown);
    return markdown;
  }

  public static detailsToMarkdown(details: Value) {
    if (converters) return converters.detailsToMarkdown(details);
    void loadDetailsMarkdown().catch(() => {});
    return plainText(details);
  }

  public static markdownToDetails(md: string): Value {
    if (converters) return converters.markdownToDetails(md);
    void loadDetailsMarkdown().catch(() => {});
    return plainDetails(md);
  }

  public static mergeDetails(detailsList: Value[]): Value {
    const mergedDetails: Value = [];
    for (const details of detailsList) mergedDetails.push(...details);
    return mergedDetails;
  }
}

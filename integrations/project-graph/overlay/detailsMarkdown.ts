// Upstream DetailsManager's Plate/markdown conversions, moved off the startup path
// (see lazyDetails.ts). Same plugin sets as upstream entityDetailsManager.tsx.
import { BasicBlocksKit } from "@/components/editor/plugins/basic-blocks-kit";
import { BasicMarksKit } from "@/components/editor/plugins/basic-marks-kit";
import { CodeBlockKit } from "@/components/editor/plugins/code-block-kit";
import { FixedToolbarKit } from "@/components/editor/plugins/fixed-toolbar-kit";
import { FloatingToolbarKit } from "@/components/editor/plugins/floating-toolbar-kit";
import { FontKit } from "@/components/editor/plugins/font-kit";
import { LinkKit } from "@/components/editor/plugins/link-kit";
import { ListKit } from "@/components/editor/plugins/list-kit";
import { MathKit } from "@/components/editor/plugins/math-kit";
import { TableKit } from "@/components/editor/plugins/table-kit";
import { MarkdownPlugin, remarkMdx, remarkMention } from "@platejs/markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import type { Value } from "platejs";
import { createPlateEditor } from "platejs/react";

const kits = () => [...FloatingToolbarKit, ...FixedToolbarKit, ...BasicMarksKit, ...BasicBlocksKit, ...FontKit,
  ...TableKit, ...MathKit, ...CodeBlockKit, ...ListKit, ...LinkKit];

export function detailsToMarkdown(details: Value) {
  try {
    const editor = createPlateEditor({ plugins: [...kits(), MarkdownPlugin.configure({ options: { remarkPlugins: [remarkMath, remarkGfm, remarkMdx, remarkMention] } })] });
    editor.children = details;
    return editor.api.markdown.serialize();
  } catch (error) {
    console.error(error);
    return JSON.stringify(details);
  }
}

export function markdownToDetails(md: string): Value {
  const editor = createPlateEditor({ plugins: [...kits(), MarkdownPlugin] });
  return editor.api.markdown.deserialize(md, { remarkPlugins: [remarkGfm, remarkMath, remarkBreaks] });
}

"use client";

import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";

import { cn } from "@/lib/utils";

/** Renders generated markdown with GFM tables/checklists and LaTeX math (KaTeX).
 * Raw HTML in the markdown is not rendered (react-markdown escapes it by default). */
export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cn("prose-studio", className)} dir="auto">
      <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: "ignore" }]]}>
        {children}
      </ReactMarkdown>
    </div>
  );
}

/** Inline text that may contain $...$ math (MCQ stems, options, flashcards). */
export function MathText({ children, className }: { children: string; className?: string }) {
  if (!children.includes("$") && !children.includes("\\(")) {
    return (
      <span className={className} dir="auto">
        {children}
      </span>
    );
  }
  return (
    <span className={cn("[&_p]:inline", className)} dir="auto">
      <ReactMarkdown
        remarkPlugins={[remarkMath]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: "ignore" }]]}
        components={{ p: ({ children: c }) => <>{c}</> }}
      >
        {children}
      </ReactMarkdown>
    </span>
  );
}

/** Renders FTS snippets where matches are wrapped in [[...]]. */
export function Snippet({ text }: { text: string }) {
  const parts = text.split(/(\[\[.*?\]\])/g);
  return (
    <span dir="auto">
      {parts.map((part, index) =>
        part.startsWith("[[") && part.endsWith("]]") ? (
          <mark key={index} className="hit">
            {part.slice(2, -2)}
          </mark>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
    </span>
  );
}

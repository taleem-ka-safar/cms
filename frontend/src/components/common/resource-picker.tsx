"use client";

import { CheckIcon, ChevronsUpDownIcon, SearchIcon, XIcon } from "lucide-react";
import { useDeferredValue, useState } from "react";

import { useResources } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/primitives";
import { FileKindIcon } from "./file-icon";

type Labels = Record<string, string>;

function Results({
  query,
  selected,
  onToggle,
  filters,
}: {
  query: string;
  selected: string[];
  onToggle: (id: string, title: string) => void;
  filters?: Record<string, string | undefined>;
}) {
  const { data, isLoading } = useResources({
    q: query || undefined,
    sort: query ? "relevance" : "updated",
    page_size: 30,
    ...filters,
  });
  if (isLoading || !data) return <p className="px-2 py-3 text-[12.5px] text-muted-foreground">Loading…</p>;
  if (data.items.length === 0) return <p className="px-2 py-3 text-[12.5px] text-muted-foreground">No matching resources.</p>;
  return (
    <ul className="grid gap-0.5" role="listbox">
      {data.items.map((resource) => {
        const active = selected.includes(resource.id);
        return (
          <li key={resource.id}>
            <button
              type="button"
              role="option"
              aria-selected={active}
              onClick={() => onToggle(resource.id, resource.title)}
              className={cn(
                "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-accent",
                active && "bg-primary-soft",
              )}
            >
              <FileKindIcon kind={resource.file_kind} />
              <span className="min-w-0 flex-1">
                <span className="block truncate">{resource.title}</span>
                <span className="block truncate text-[11.5px] text-muted-foreground">
                  {[resource.subject?.name, resource.class_level?.name, resource.page_count ? `${resource.page_count} pages` : null]
                    .filter(Boolean)
                    .join(" · ") || resource.original_filename}
                </span>
              </span>
              {active && <CheckIcon className="size-4 shrink-0 text-primary" />}
            </button>
          </li>
        );
      })}
      {data.total > data.items.length && (
        <li className="px-2 py-1.5 text-[11.5px] text-muted-foreground">
          Showing {data.items.length} of {data.total}. Type to narrow the list.
        </li>
      )}
    </ul>
  );
}

/** Searchable resource picker (single or multiple selection). */
export function ResourcePicker({
  value,
  onChange,
  multiple,
  placeholder = "Any resource",
  labels,
  filters,
  className,
}: {
  value: string[];
  onChange: (ids: string[]) => void;
  multiple?: boolean;
  placeholder?: string;
  /** Known titles for already-selected ids (e.g. from list data). */
  labels?: Labels;
  filters?: Record<string, string | undefined>;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [seen, setSeen] = useState<Labels>({});
  const deferred = useDeferredValue(query.trim());
  const names = { ...labels, ...seen };

  const toggle = (id: string, title: string) => {
    setSeen((current) => ({ ...current, [id]: title }));
    if (multiple) {
      onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
    } else {
      onChange(value[0] === id ? [] : [id]);
      setOpen(false);
    }
  };

  const summary = value.length === 0 ? placeholder : value.length === 1 ? (names[value[0]] ?? "1 resource") : `${value.length} resources`;

  return (
    <div className={cn("grid gap-1.5", className)}>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button variant="outline" className="w-full justify-between font-normal" aria-label="Choose resources">
            <span className={cn("truncate", value.length === 0 && "text-muted-foreground")}>{summary}</span>
            <ChevronsUpDownIcon className="text-faint-foreground" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-[420px] p-2">
          <div className="relative mb-2">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint-foreground" />
            <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search resources…" className="pl-8" autoFocus />
          </div>
          <div className="max-h-72 overflow-y-auto">
            <Results query={deferred} selected={value} onToggle={toggle} filters={filters} />
          </div>
          {multiple && value.length > 0 && (
            <div className="mt-2 flex items-center justify-between border-t pt-2 text-[12px]">
              <span className="text-muted-foreground">{value.length} selected</span>
              <button type="button" className="text-muted-foreground hover:text-foreground" onClick={() => onChange([])}>
                Clear
              </button>
            </div>
          )}
        </PopoverContent>
      </Popover>
      {multiple && value.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {value.map((id) => (
            <span key={id} className="inline-flex h-6 max-w-full items-center gap-1 rounded-md border bg-background pr-1 pl-2 text-[12px]">
              <span className="truncate">{names[id] ?? "Resource"}</span>
              <button
                type="button"
                onClick={() => onChange(value.filter((v) => v !== id))}
                className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                aria-label={`Remove ${names[id] ?? "resource"}`}
              >
                <XIcon className="size-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

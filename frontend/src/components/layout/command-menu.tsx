"use client";

import { Command } from "cmdk";
import { FileTextIcon } from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { useRouter } from "next/navigation";
import { useDeferredValue, useState } from "react";

import { useResources } from "@/lib/api/queries";

import { FileKindIcon } from "../common/file-icon";
import { ALL_NAV_ITEMS } from "./nav";

export function CommandMenu({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const deferred = useDeferredValue(query);
  const results = useResources({ q: deferred.trim().length >= 2 ? deferred.trim() : undefined, page_size: 8, sort: "relevance" });
  const go = (href: string) => {
    onOpenChange(false);
    setQuery("");
    router.push(href);
  };
  const resources = deferred.trim().length >= 2 ? (results.data?.items ?? []) : [];

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/25" />
        <DialogPrimitive.Content className="fixed top-[14vh] left-1/2 z-50 w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-xl border bg-background shadow-2xl">
          <DialogPrimitive.Title className="sr-only">Search</DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">Search resources and pages</DialogPrimitive.Description>
          <Command shouldFilter={false} className="flex flex-col">
            <Command.Input
              value={query}
              onValueChange={setQuery}
              placeholder="Search titles, extracted text, tags…"
              className="h-11 border-b px-4 text-[14px] outline-none placeholder:text-faint-foreground"
            />
            <Command.List className="max-h-[52vh] overflow-y-auto p-1.5">
              {resources.length > 0 && (
                <Command.Group
                  heading="Resources"
                  className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-faint-foreground [&_[cmdk-group-heading]]:uppercase"
                >
                  {resources.map((resource) => (
                    <Command.Item
                      key={resource.id}
                      value={`resource-${resource.id}`}
                      onSelect={() => go(`/resources/${resource.id}`)}
                      className="flex cursor-default items-start gap-2.5 rounded-md px-2 py-2 text-[13px] data-[selected=true]:bg-accent"
                    >
                      <FileKindIcon kind={resource.file_kind} className="mt-0.5" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium">{resource.title}</div>
                        {resource.matches?.[0] ? (
                          <div className="truncate text-[12px] text-muted-foreground">
                            p. {resource.matches[0].page}: {resource.matches[0].snippet.replace(/\[\[|\]\]/g, "")}
                          </div>
                        ) : (
                          <div className="truncate text-[12px] text-muted-foreground">{resource.original_filename}</div>
                        )}
                      </div>
                    </Command.Item>
                  ))}
                </Command.Group>
              )}
              <Command.Group
                heading="Go to"
                className="[&_[cmdk-group-heading]]:px-2 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[11px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-faint-foreground [&_[cmdk-group-heading]]:uppercase"
              >
                {ALL_NAV_ITEMS.filter((item) => !query || item.label.toLowerCase().includes(query.toLowerCase())).map((item) => (
                  <Command.Item
                    key={item.href}
                    value={item.href}
                    onSelect={() => go(item.href)}
                    className="flex cursor-default items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] data-[selected=true]:bg-accent"
                  >
                    <item.icon className="size-4 text-muted-foreground" />
                    {item.label}
                  </Command.Item>
                ))}
              </Command.Group>
              {query.trim().length >= 2 && (
                <Command.Item
                  value="search-library"
                  onSelect={() => go(`/library?q=${encodeURIComponent(query.trim())}`)}
                  className="flex cursor-default items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] data-[selected=true]:bg-accent"
                >
                  <FileTextIcon className="size-4 text-muted-foreground" />
                  Search the library for “{query.trim()}”
                </Command.Item>
              )}
            </Command.List>
          </Command>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

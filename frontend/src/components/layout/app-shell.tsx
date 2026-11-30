"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOutIcon, PanelLeftIcon, SearchIcon } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, UNAUTHORIZED_EVENT } from "@/lib/api/client";
import { useSystemInfo, useWorkers } from "@/lib/api/queries";
import { cn } from "@/lib/utils";

import { Button } from "../ui/button";
import { Kbd, Tooltip } from "../ui/primitives";
import { CommandMenu } from "./command-menu";
import { NAV } from "./nav";

function isActive(pathname: string, href: string, match?: string[]) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`) || (match ?? []).some((m) => pathname.startsWith(m));
}

function Sidebar({ collapsed }: { collapsed: boolean }) {
  const pathname = usePathname();
  return (
    <aside
      className={cn(
        "sticky top-0 flex h-screen shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200",
        collapsed ? "w-[52px]" : "w-[232px]",
      )}
    >
      <div className={cn("flex h-12 items-center gap-2.5 border-b border-sidebar-border", collapsed ? "justify-center px-0" : "px-4")}>
        <div className="flex size-6 shrink-0 items-center justify-center rounded-[5px] bg-primary text-[11px] font-bold text-white">TS</div>
        {!collapsed && (
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[13px] font-semibold">Taleem Ka Safar</div>
            <div className="truncate text-[11px] text-muted-foreground">Content Studio</div>
          </div>
        )}
      </div>
      <nav className="flex-1 overflow-y-auto px-2 py-3">
        {NAV.map((group) => (
          <div key={group.label} className="mb-4">
            {!collapsed && (
              <div className="px-2 pb-1 text-[11px] font-medium tracking-wide text-faint-foreground uppercase">{group.label}</div>
            )}
            <ul className="grid gap-px">
              {group.items.map((item) => {
                const active = isActive(pathname, item.href, item.match);
                const link = (
                  <Link
                    href={item.href}
                    className={cn(
                      "flex h-[30px] items-center gap-2.5 rounded-md px-2 text-[13px] transition-colors",
                      active
                        ? "bg-background font-medium text-foreground shadow-xs ring-1 ring-border"
                        : "text-muted-foreground hover:bg-accent hover:text-foreground",
                      collapsed && "justify-center px-0",
                    )}
                  >
                    <item.icon className={cn("size-4 shrink-0", active ? "text-primary" : "")} />
                    {!collapsed && <span className="truncate">{item.label}</span>}
                  </Link>
                );
                return (
                  <li key={item.href}>
                    {collapsed ? (
                      <Tooltip content={item.label} side="right">
                        {link}
                      </Tooltip>
                    ) : (
                      link
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <SidebarFooter collapsed={collapsed} />
    </aside>
  );
}

function SidebarFooter({ collapsed }: { collapsed: boolean }) {
  const { data: workers } = useWorkers();
  const { data: system } = useSystemInfo();
  const online = workers?.online ?? 0;
  const label =
    workers === undefined
      ? "Checking worker"
      : online > 0
        ? `${online} worker${online === 1 ? "" : "s"} online${workers.busy ? ` · ${workers.busy} busy` : ""}`
        : "No worker running";
  const dot = workers === undefined ? "bg-faint-foreground" : online > 0 ? "bg-success" : "bg-destructive";
  return (
    <div className={cn("border-t border-sidebar-border py-2.5", collapsed ? "px-0 text-center" : "px-4")}>
      <Tooltip content={online === 0 && workers ? "Start the worker: python -m app.worker" : label} side="right">
        <div className={cn("flex items-center gap-2 text-[12px] text-muted-foreground", collapsed && "justify-center")}>
          <span className={cn("size-2 shrink-0 rounded-full", dot)} />
          {!collapsed && <span className="truncate">{label}</span>}
        </div>
      </Tooltip>
      {!collapsed && system && (
        <div className="mt-1 truncate text-[11px] text-faint-foreground">
          v{system.version} · AI {system.ai.configured ? system.ai.provider : "off"}
        </div>
      )}
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const queryClient = useQueryClient();
  const [collapsed, setCollapsed] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api.get<{ authenticated: boolean; expires_at?: string }>("/auth/session"),
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
  });

  useEffect(() => {
    const onUnauthorized = () => {
      queryClient.clear();
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [pathname, queryClient, router]);

  useEffect(() => {
    if (session.data && !session.data.authenticated) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [session.data, pathname, router]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setCommandOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!session.data?.authenticated) {
    return (
      <div className="flex h-screen items-center justify-center text-[13px] text-muted-foreground">
        {session.isError ? "The Studio server is not reachable. Check that the backend is running." : "Loading Studio…"}
      </div>
    );
  }

  const logout = async () => {
    await api.post("/auth/logout");
    queryClient.clear();
    router.replace("/login");
  };

  return (
    <div className="flex min-h-screen">
      <Sidebar collapsed={collapsed} />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 border-b bg-background/95 px-4 backdrop-blur">
          <Button variant="ghost" size="icon-sm" onClick={() => setCollapsed((c) => !c)} aria-label="Toggle sidebar">
            <PanelLeftIcon />
          </Button>
          <button
            type="button"
            onClick={() => setCommandOpen(true)}
            className="flex h-7 w-full max-w-sm items-center gap-2 rounded-md border bg-surface px-2.5 text-[12.5px] text-faint-foreground transition-colors hover:border-border-strong"
          >
            <SearchIcon className="size-3.5" />
            <span className="flex-1 text-left">Search resources or jump to…</span>
            <Kbd>⌘K</Kbd>
          </button>
          <div className="ml-auto flex items-center gap-1">
            <Button variant="ghost" size="sm" asChild>
              <Link href="/upload">Upload</Link>
            </Button>
            <Tooltip content="Sign out">
              <Button variant="ghost" size="icon-sm" onClick={logout} aria-label="Sign out">
                <LogOutIcon />
              </Button>
            </Tooltip>
          </div>
        </header>
        <main className="min-w-0 flex-1">{children}</main>
      </div>
      <CommandMenu open={commandOpen} onOpenChange={setCommandOpen} />
    </div>
  );
}

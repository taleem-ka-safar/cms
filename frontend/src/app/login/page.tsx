import type { Metadata } from "next";
import { Suspense } from "react";

import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-surface px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-2.5">
          <div className="flex size-8 items-center justify-center rounded-md bg-primary text-[12px] font-bold text-white">TS</div>
          <div className="leading-tight">
            <div className="text-[14px] font-semibold">Taleem Ka Safar</div>
            <div className="text-[12px] text-muted-foreground">Content Intelligence Studio</div>
          </div>
        </div>
        <div className="rounded-lg border bg-background p-5 shadow-xs">
          <h1 className="text-[15px] font-semibold">Sign in</h1>
          <p className="mt-1 text-[12.5px] text-muted-foreground">
            This workspace is private. Enter the admin access secret configured on the server (ADMIN_ACCESS_SECRET).
          </p>
          <Suspense>
            <LoginForm />
          </Suspense>
        </div>
        <p className="mt-4 text-center text-[11.5px] text-faint-foreground">Internal tool · not for student access</p>
      </div>
    </div>
  );
}

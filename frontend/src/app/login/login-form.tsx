"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { LockIcon } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { api, errorMessage } from "@/lib/api/client";

const schema = z.object({ secret: z.string().min(1, "Enter the access secret") });
type Values = z.infer<typeof schema>;

function safeNext(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.startsWith("/login")) return "/";
  return value;
}

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const form = useForm<Values>({ resolver: zodResolver(schema), defaultValues: { secret: "" } });

  const onSubmit = form.handleSubmit(async (values) => {
    setError(null);
    try {
      await api.post("/auth/login", values);
      router.replace(safeNext(params.get("next")));
    } catch (err) {
      setError(errorMessage(err));
      form.setValue("secret", "");
    }
  });

  return (
    <form onSubmit={onSubmit} className="mt-4 grid gap-3">
      <Field label="Access secret" htmlFor="secret" error={form.formState.errors.secret?.message}>
        <Input id="secret" type="password" autoComplete="current-password" autoFocus {...form.register("secret")} />
      </Field>
      {error && <p className="rounded-md bg-destructive-soft px-2.5 py-1.5 text-[12.5px] text-destructive">{error}</p>}
      <Button type="submit" disabled={form.formState.isSubmitting} className="mt-1">
        <LockIcon />
        {form.formState.isSubmitting ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}

"use client";

import { SparklesIcon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation } from "@/lib/api/queries";
import type { Job, Section } from "@/lib/api/types";
import { pageRange } from "@/lib/format";
import { cn } from "@/lib/utils";

import { Button } from "../ui/button";
import { Field, Input, Select } from "../ui/input";
import { Checkbox, Switch } from "../ui/primitives";

const TASK_GROUPS: { label: string; tasks: { value: string; label: string }[] }[] = [
  {
    label: "Learning content",
    tasks: [
      { value: "chapter_summary", label: "Chapter summary" },
      { value: "study_notes", label: "Study notes" },
      { value: "topic_explanation", label: "Topic explanation" },
      { value: "learning_objectives", label: "Learning objectives" },
      { value: "revision_notes", label: "Revision notes" },
    ],
  },
  {
    label: "Knowledge",
    tasks: [
      { value: "definitions", label: "Definitions" },
      { value: "formulas", label: "Formula sheet" },
      { value: "concepts", label: "Concepts, laws & misconceptions" },
    ],
  },
  {
    label: "Practice",
    tasks: [
      { value: "mcqs", label: "MCQs" },
      { value: "flashcards", label: "Flashcards" },
    ],
  },
];

const QUESTION_TYPES = ["conceptual", "recall", "numerical", "application", "analytical", "assertion_reason"];
const LEVELS = ["remember", "understand", "apply", "analyze", "evaluate"];

export interface Target {
  section_id?: string;
  start_page?: number;
  end_page?: number;
}

export function GeneratePanel({
  resourceId,
  targets,
  sections,
  pageCount,
  disabled,
  onQueued,
}: {
  resourceId: string;
  targets: Target[];
  sections: Section[];
  pageCount: number;
  disabled?: boolean;
  onQueued?: (job: Job) => void;
}) {
  const [tasks, setTasks] = useState<string[]>(["chapter_summary", "mcqs"]);
  const [easy, setEasy] = useState(3);
  const [medium, setMedium] = useState(5);
  const [hard, setHard] = useState(2);
  const [types, setTypes] = useState<string[]>(["conceptual", "recall", "application", "numerical"]);
  const [levels, setLevels] = useState<string[]>(["remember", "understand", "apply", "analyze"]);
  const [options, setOptions] = useState(4);
  const [language, setLanguage] = useState<"en" | "ur">("en");
  const [crossCheck, setCrossCheck] = useState(false);
  const [flashcards, setFlashcards] = useState(12);

  const generate = useApiMutation(
    () =>
      api.post<Job>("/generation", {
        resource_id: resourceId,
        targets,
        tasks,
        mcq: tasks.includes("mcqs")
          ? { difficulty_counts: { easy, medium, hard }, types, cognitive_levels: levels, options, language, cross_check: crossCheck }
          : undefined,
        flashcards_count: flashcards,
        language,
      }),
    {
      onSuccess: (job) => {
        toast.success("Generation queued. New items will appear here for review.");
        onQueued?.(job);
      },
    },
  );

  const toggle = (list: string[], value: string, set: (v: string[]) => void) =>
    set(list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);
  const totalMcqs = easy + medium + hard;
  const targetLabel =
    targets.length === 0
      ? "Select sections on the left"
      : targets
          .map((t) => {
            if (t.section_id) return sections.find((s) => s.id === t.section_id)?.title ?? "Section";
            return pageRange(t.start_page ?? 1, t.end_page ?? pageCount);
          })
          .join(", ");
  const invalid = tasks.length === 0 || targets.length === 0 || (tasks.includes("mcqs") && (totalMcqs === 0 || types.length === 0));

  return (
    <div className="grid gap-4 p-4">
      <div>
        <div className="text-[12px] text-muted-foreground">Generate from</div>
        <div className="line-clamp-2 text-[13px] font-medium" title={targetLabel}>
          {targetLabel}
        </div>
      </div>
      {TASK_GROUPS.map((group) => (
        <fieldset key={group.label} className="grid gap-1.5">
          <legend className="mb-1 text-[11.5px] font-medium tracking-wide text-faint-foreground uppercase">{group.label}</legend>
          {group.tasks.map((task) => (
            <label key={task.value} className="flex items-center gap-2 text-[13px]">
              <Checkbox checked={tasks.includes(task.value)} onCheckedChange={() => toggle(tasks, task.value, setTasks)} />
              {task.label}
            </label>
          ))}
        </fieldset>
      ))}

      {tasks.includes("mcqs") && (
        <div className="grid gap-3 rounded-md border bg-surface p-3">
          <div className="text-[12.5px] font-medium">MCQs: {totalMcqs} per selected section</div>
          <div className="grid grid-cols-3 gap-2">
            <Field label="Easy">
              <Input type="number" min={0} max={100} value={easy} onChange={(e) => setEasy(Math.max(0, Number(e.target.value)))} />
            </Field>
            <Field label="Medium">
              <Input type="number" min={0} max={100} value={medium} onChange={(e) => setMedium(Math.max(0, Number(e.target.value)))} />
            </Field>
            <Field label="Hard">
              <Input type="number" min={0} max={100} value={hard} onChange={(e) => setHard(Math.max(0, Number(e.target.value)))} />
            </Field>
          </div>
          <Field label="Question types">
            <div className="flex flex-wrap gap-1.5">
              {QUESTION_TYPES.map((type) => (
                <button
                  key={type}
                  type="button"
                  onClick={() => toggle(types, type, setTypes)}
                  className={cn(
                    "rounded-[5px] border px-2 py-0.5 text-[12px]",
                    types.includes(type)
                      ? "border-primary bg-primary-soft font-medium text-primary"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {type.replace("_", "/")}
                </button>
              ))}
            </div>
          </Field>
          <Field label="Cognitive levels">
            <div className="flex flex-wrap gap-1.5">
              {LEVELS.map((level) => (
                <button
                  key={level}
                  type="button"
                  onClick={() => toggle(levels, level, setLevels)}
                  className={cn(
                    "rounded-[5px] border px-2 py-0.5 text-[12px]",
                    levels.includes(level)
                      ? "border-primary bg-primary-soft font-medium text-primary"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {level}
                </button>
              ))}
            </div>
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Options">
              <Select value={options} onChange={(e) => setOptions(Number(e.target.value))}>
                {[3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Language">
              <Select value={language} onChange={(e) => setLanguage(e.target.value as "en" | "ur")}>
                <option value="en">English</option>
                <option value="ur">Urdu</option>
              </Select>
            </Field>
          </div>
          <label className="flex items-center justify-between gap-3 text-[12.5px]">
            <span>
              AI cross-check
              <span className="block text-[11.5px] text-muted-foreground">A second pass checks answers and ambiguity (more tokens).</span>
            </span>
            <Switch checked={crossCheck} onCheckedChange={setCrossCheck} />
          </label>
        </div>
      )}
      {tasks.includes("flashcards") && (
        <Field label="Flashcards per section">
          <Input type="number" min={1} max={100} value={flashcards} onChange={(e) => setFlashcards(Math.max(1, Number(e.target.value)))} />
        </Field>
      )}
      <Button onClick={() => generate.mutate(undefined)} disabled={disabled || invalid || generate.isPending} data-testid="generate">
        <SparklesIcon /> Generate
      </Button>
      <p className="text-[11.5px] text-muted-foreground">
        Everything generated is saved as “Needs review” with source pages and evidence. Nothing is published automatically.
      </p>
    </div>
  );
}

"use client";

import { PlusIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { api } from "@/lib/api/client";
import { useApiMutation } from "@/lib/api/queries";
import type { Flashcard, GeneratedContent, KnowledgeItem, MCQ, ReviewItem } from "@/lib/api/types";

import { Markdown } from "../common/markdown";
import { Button } from "../ui/button";
import { Dialog, DialogBody, DialogContent, DialogFooter, DialogHeader } from "../ui/dialog";
import { Field, Input, Select, Textarea } from "../ui/input";
import { Segmented } from "../ui/primitives";

const LETTERS = "ABCDEF";

function useSave(item: ReviewItem, onDone: () => void) {
  return useApiMutation(
    ({ changes, note }: { changes: Record<string, unknown>; note?: string }) =>
      api.patch(`/items/${item.entity_type}/${item.id}`, { changes, note }),
    {
      onSuccess: () => {
        toast.success(item.status === "approved" || item.status === "exported" ? "Saved. The item is back in review." : "Saved");
        onDone();
      },
    },
  );
}

function ApprovedWarning({ item }: { item: ReviewItem }) {
  if (item.status !== "approved" && item.status !== "exported") return null;
  return (
    <p className="rounded-md bg-warning-soft px-3 py-2 text-[12.5px] text-[#7a4304]">
      This item is approved. Saving changes returns it to review so the edit is checked again.
    </p>
  );
}

function McqEditor({ item, onDone }: { item: MCQ; onDone: () => void }) {
  const [question, setQuestion] = useState(item.question);
  const [options, setOptions] = useState<string[]>([...item.options]);
  const [correct, setCorrect] = useState(item.correct_index);
  const [explanation, setExplanation] = useState(item.explanation);
  const [difficulty, setDifficulty] = useState(item.difficulty);
  const [questionType, setQuestionType] = useState(item.question_type);
  const [note, setNote] = useState("");
  const save = useSave(item, onDone);
  const valid =
    question.trim().length >= 5 &&
    options.length >= 2 &&
    options.every((o) => o.trim()) &&
    correct < options.length &&
    new Set(options.map((o) => o.trim().toLowerCase())).size === options.length;
  return (
    <>
      <DialogBody className="grid gap-3">
        <ApprovedWarning item={item} />
        <Field label="Question">
          <Textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3} dir="auto" />
        </Field>
        <Field label="Options" hint="Select the single correct answer. Options must be distinct.">
          <div className="grid gap-1.5">
            {options.map((option, index) => (
              <div key={index} className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setCorrect(index)}
                  className={
                    correct === index
                      ? "flex size-7 shrink-0 items-center justify-center rounded-md bg-success text-[12px] font-semibold text-white"
                      : "flex size-7 shrink-0 items-center justify-center rounded-md border text-[12px] font-medium text-muted-foreground hover:bg-accent"
                  }
                  aria-label={`Mark option ${LETTERS[index]} correct`}
                >
                  {LETTERS[index]}
                </button>
                <Input value={option} onChange={(e) => setOptions(options.map((o, i) => (i === index ? e.target.value : o)))} dir="auto" />
                <Button
                  size="icon-sm"
                  variant="ghost"
                  disabled={options.length <= 2}
                  onClick={() => {
                    setOptions(options.filter((_, i) => i !== index));
                    if (correct >= index && correct > 0) setCorrect(correct - (correct === index ? 0 : 1));
                  }}
                  aria-label="Remove option"
                >
                  <Trash2Icon />
                </Button>
              </div>
            ))}
            {options.length < 6 && (
              <Button size="sm" variant="ghost" className="justify-self-start" onClick={() => setOptions([...options, ""])}>
                <PlusIcon /> Add option
              </Button>
            )}
          </div>
        </Field>
        <Field label="Explanation">
          <Textarea value={explanation} onChange={(e) => setExplanation(e.target.value)} rows={3} dir="auto" />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Difficulty">
            <Select value={difficulty} onChange={(e) => setDifficulty(e.target.value as MCQ["difficulty"])}>
              <option value="easy">Easy</option>
              <option value="medium">Medium</option>
              <option value="hard">Hard</option>
            </Select>
          </Field>
          <Field label="Question type">
            <Select value={questionType} onChange={(e) => setQuestionType(e.target.value)}>
              {["conceptual", "recall", "numerical", "application", "analytical", "assertion_reason"].map((t) => (
                <option key={t} value={t}>
                  {t.replace("_", " ")}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field label="Change note" hint="Optional; stored in the item history.">
          <Input value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </DialogBody>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button
          disabled={!valid || save.isPending}
          onClick={() =>
            save.mutate({
              changes: { question, options, correct_index: correct, explanation, difficulty, question_type: questionType },
              note: note || undefined,
            })
          }
        >
          Save changes
        </Button>
      </DialogFooter>
    </>
  );
}

function ContentEditor({ item, onDone }: { item: GeneratedContent; onDone: () => void }) {
  const [title, setTitle] = useState(item.title);
  const [body, setBody] = useState(item.body_markdown);
  const [view, setView] = useState<"edit" | "preview">("edit");
  const save = useSave(item, onDone);
  return (
    <>
      <DialogBody className="grid gap-3">
        <ApprovedWarning item={item} />
        <Field label="Title">
          <Input value={title} onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <div className="flex items-center justify-between">
          <span className="text-[12.5px] font-medium">Content (Markdown, LaTeX math with $…$)</span>
          <Segmented
            value={view}
            onChange={setView}
            options={[
              { value: "edit", label: "Edit" },
              { value: "preview", label: "Preview" },
            ]}
          />
        </div>
        {view === "edit" ? (
          <Textarea value={body} onChange={(e) => setBody(e.target.value)} className="min-h-[420px] font-mono text-[12.5px]" dir="auto" />
        ) : (
          <div className="min-h-[420px] rounded-md border p-4">
            <Markdown>{body}</Markdown>
          </div>
        )}
      </DialogBody>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button
          disabled={!title.trim() || !body.trim() || save.isPending}
          onClick={() => save.mutate({ changes: { title, body_markdown: body } })}
        >
          Save changes
        </Button>
      </DialogFooter>
    </>
  );
}

function FlashcardEditor({ item, onDone }: { item: Flashcard; onDone: () => void }) {
  const [front, setFront] = useState(item.front);
  const [back, setBack] = useState(item.back);
  const [difficulty, setDifficulty] = useState(item.difficulty);
  const save = useSave(item, onDone);
  return (
    <>
      <DialogBody className="grid gap-3">
        <ApprovedWarning item={item} />
        <Field label="Front">
          <Textarea value={front} onChange={(e) => setFront(e.target.value)} rows={3} dir="auto" />
        </Field>
        <Field label="Back">
          <Textarea value={back} onChange={(e) => setBack(e.target.value)} rows={4} dir="auto" />
        </Field>
        <Field label="Difficulty">
          <Select value={difficulty} onChange={(e) => setDifficulty(e.target.value as Flashcard["difficulty"])}>
            <option value="easy">Easy</option>
            <option value="medium">Medium</option>
            <option value="hard">Hard</option>
          </Select>
        </Field>
      </DialogBody>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button
          disabled={!front.trim() || !back.trim() || save.isPending}
          onClick={() => save.mutate({ changes: { front, back, difficulty } })}
        >
          Save changes
        </Button>
      </DialogFooter>
    </>
  );
}

function KnowledgeEditor({ item, onDone }: { item: KnowledgeItem; onDone: () => void }) {
  const [term, setTerm] = useState(item.term);
  const [content, setContent] = useState(item.content);
  const [latex, setLatex] = useState(item.data.expression_latex ?? "");
  const save = useSave(item, onDone);
  const isFormula = item.kind === "formula";
  return (
    <>
      <DialogBody className="grid gap-3">
        <ApprovedWarning item={item} />
        <Field label={isFormula ? "Formula name" : "Term"}>
          <Input value={term} onChange={(e) => setTerm(e.target.value)} dir="auto" />
        </Field>
        {isFormula && (
          <Field label="Expression (LaTeX)">
            <Input value={latex} onChange={(e) => setLatex(e.target.value)} className="font-mono" />
            {latex && (
              <div className="rounded-md border bg-surface px-3 py-2">
                <Markdown>{`$$${latex}$$`}</Markdown>
              </div>
            )}
          </Field>
        )}
        <Field label={isFormula ? "Plain-text form" : "Definition / explanation"}>
          <Textarea value={content} onChange={(e) => setContent(e.target.value)} rows={4} dir="auto" />
        </Field>
      </DialogBody>
      <DialogFooter>
        <Button variant="outline" onClick={onDone}>
          Cancel
        </Button>
        <Button
          disabled={!term.trim() || save.isPending}
          onClick={() =>
            save.mutate({ changes: isFormula ? { term, content, data: { ...item.data, expression_latex: latex } } : { term, content } })
          }
        >
          Save changes
        </Button>
      </DialogFooter>
    </>
  );
}

export function EditItemDialog({ item, open, onOpenChange }: { item: ReviewItem; open: boolean; onOpenChange: (open: boolean) => void }) {
  const close = () => onOpenChange(false);
  const titles = { mcq: "Edit MCQ", content: "Edit learning content", flashcard: "Edit flashcard", knowledge: "Edit item" } as const;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent size={item.entity_type === "content" ? "xl" : "lg"}>
        <DialogHeader title={titles[item.entity_type]} description="Edits are recorded in the revision history." />
        {open && item.entity_type === "mcq" && <McqEditor item={item} onDone={close} />}
        {open && item.entity_type === "content" && <ContentEditor item={item} onDone={close} />}
        {open && item.entity_type === "flashcard" && <FlashcardEditor item={item} onDone={close} />}
        {open && item.entity_type === "knowledge" && <KnowledgeEditor item={item} onDone={close} />}
      </DialogContent>
    </Dialog>
  );
}

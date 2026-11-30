"use client";

import { useTaxonomy } from "@/lib/api/queries";

import { Select } from "../ui/input";

interface Props {
  value: string | null | undefined;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  id?: string;
  allowNone?: boolean;
}

export function ClassSelect({ value, onChange, placeholder = "Any class", className, id }: Props) {
  const { data } = useTaxonomy();
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={className}>
      <option value="">{placeholder}</option>
      {data?.classes.map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
    </Select>
  );
}

export function SubjectSelect({ value, onChange, placeholder = "Any subject", className, id }: Props) {
  const { data } = useTaxonomy();
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={className}>
      <option value="">{placeholder}</option>
      {data?.subjects
        .filter((s) => s.is_active)
        .map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
    </Select>
  );
}

export function ChapterSelect({
  value,
  onChange,
  classId,
  subjectId,
  placeholder = "Any chapter",
  className,
  id,
}: Props & { classId?: string | null; subjectId?: string | null }) {
  const { data } = useTaxonomy();
  const chapters = (data?.chapters ?? []).filter((c) => (!classId || c.class_id === classId) && (!subjectId || c.subject_id === subjectId));
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={className}>
      <option value="">{placeholder}</option>
      {chapters.map((c) => (
        <option key={c.id} value={c.id}>
          {c.number ? `${c.number}. ` : ""}
          {c.title}
          {!classId || !subjectId ? ` (${c.subject?.name ?? ""}, ${c.class_level?.name ?? ""})` : ""}
        </option>
      ))}
    </Select>
  );
}

export function TopicSelect({
  value,
  onChange,
  chapterId,
  placeholder = "Any topic",
  className,
  id,
}: Props & { chapterId?: string | null }) {
  const { data } = useTaxonomy();
  const topics = (data?.topics ?? []).filter((t) => !chapterId || t.chapter_id === chapterId);
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={className}>
      <option value="">{placeholder}</option>
      {topics.map((t) => (
        <option key={t.id} value={t.id}>
          {t.parent_id ? "— " : ""}
          {t.title}
        </option>
      ))}
    </Select>
  );
}

export function ResourceTypeSelect({ value, onChange, placeholder = "Any type", className, id }: Props) {
  const { data } = useTaxonomy();
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={className}>
      <option value="">{placeholder}</option>
      {data?.resource_types.map((t) => (
        <option key={t.id} value={t.id}>
          {t.name}
        </option>
      ))}
    </Select>
  );
}

export function TagSelect({ value, onChange, placeholder = "Any tag", className, id }: Props) {
  const { data } = useTaxonomy();
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className={className}>
      <option value="">{placeholder}</option>
      {data?.tags.map((t) => (
        <option key={t.id} value={t.id}>
          {t.name}
        </option>
      ))}
    </Select>
  );
}

export function TagPicker({ value, onChange }: { value: string[]; onChange: (ids: string[]) => void }) {
  const { data } = useTaxonomy();
  const tags = data?.tags ?? [];
  if (tags.length === 0) return <p className="text-[12px] text-muted-foreground">No tags yet. Create tags under Organization → Tags.</p>;
  return (
    <div className="flex flex-wrap gap-1.5">
      {tags.map((tag) => {
        const selected = value.includes(tag.id);
        return (
          <button
            key={tag.id}
            type="button"
            onClick={() => onChange(selected ? value.filter((id) => id !== tag.id) : [...value, tag.id])}
            className={
              selected
                ? "rounded-[5px] border border-primary bg-primary-soft px-2 py-0.5 text-[12px] font-medium text-primary"
                : "rounded-[5px] border px-2 py-0.5 text-[12px] text-muted-foreground hover:border-border-strong hover:text-foreground"
            }
          >
            {tag.name}
          </button>
        );
      })}
    </div>
  );
}

import type { NoteTemplate } from "../api/types";

/** #92-3: the server's seeded built-ins (app notes.py BUILTIN_TEMPLATES), for Reset to built-in and the Arabic swap. */
export const BUILTIN_TEMPLATES: NoteTemplate[] = [
  { id: "one-on-one", name: "1:1", body: "## Updates\n\n## Blockers\n\n## My to-dos\n- [ ] " },
  { id: "standup", name: "Standup", body: "## Yesterday\n\n## Today\n\n## Blockers\n" },
  { id: "interview", name: "Interview", body: "## Candidate\n\n## Strengths\n\n## Concerns\n\n## Decision\n" },
  { id: "meeting", name: "Meeting", body: "## Agenda\n\n## Decisions\n\n## My to-dos\n- [ ] " },
];
const AR: Record<string, string> = {
  "one-on-one": "## المستجدات\n\n## العوائق\n\n## مهامي\n- [ ] ",
  standup: "## أمس\n\n## اليوم\n\n## العوائق\n",
  interview: "## المرشّح\n\n## نقاط القوة\n\n## المخاوف\n\n## القرار\n",
  meeting: "## جدول الأعمال\n\n## القرارات\n\n## مهامي\n- [ ] ",
};
export const builtinOf = (id: string) => BUILTIN_TEMPLATES.find((t) => t.id === id);
/** The Arabic headings of an untouched built-in (an edited one keeps the owner's text), else null. */
export const arabicOf = (t: NoteTemplate) => (builtinOf(t.id)?.body === t.body ? AR[t.id] : null);

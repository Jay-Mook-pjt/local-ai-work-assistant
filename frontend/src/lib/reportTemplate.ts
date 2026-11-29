import type { TemplateSection } from "@/types/report";

/** The first free custom_N key (custom_1 … custom_20). */
export function nextCustomKey(sections: TemplateSection[]): string {
  for (let n = 1; n <= 20; n++) if (!sections.some((s) => s.key === `custom_${n}`)) return `custom_${n}`;
  return "custom_20";
}

export const addSection = (sections: TemplateSection[], key: string, title: string): TemplateSection[] =>
  sections.some((s) => s.key === key) || sections.length >= 15 ? sections : [...sections, { key, title, guide: null }];

/** Moves section i up (-1) or down (+1); out-of-range moves leave the list as it is. */
export function moveSection(sections: TemplateSection[], i: number, d: -1 | 1): TemplateSection[] {
  const j = i + d;
  if (j < 0 || j >= sections.length) return sections;
  const out = [...sections];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

/** What the server would refuse, in the same words, checked before saving. */
export function templateProblems(name: string, sections: TemplateSection[]): string[] {
  const p: string[] = [];
  if (!name.trim()) p.push("템플릿 이름을 입력하세요.");
  if (!sections.length) p.push("섹션을 하나 이상 두세요.");
  for (const s of sections) {
    if (!s.title.trim()) p.push("섹션 제목을 입력하세요.");
    else if (s.key.startsWith("custom_") && !(s.guide ?? "").trim()) p.push(`추가 섹션 ‘${s.title.trim()}’에는 무엇을 쓸지 작성 지침을 적으세요.`);
  }
  return p;
}

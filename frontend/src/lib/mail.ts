/** Adds an address to a comma-separated list unless it is already there (case-insensitive). */
export function addAddress(list: string, address: string): string {
  const items = list
    .split(/[,;\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (items.some((x) => x.toLowerCase() === address.toLowerCase())) return items.join(", ");
  return [...items, address].join(", ");
}

/** Puts an AI summary right after the greeting line ("안녕하세요." + blank line), replacing an earlier one. */
export function insertSummary(body: string, summary: string, previous: string | null): string {
  let text = previous ? body.replace(`${previous}\n\n`, "") : body;
  const lines = text.split("\n");
  const at = lines[0]?.startsWith("안녕하세요") ? (lines[1] === "" ? 2 : 1) : 0;
  text = [...lines.slice(0, at), summary, "", ...lines.slice(at)].join("\n");
  return text;
}

export const KIND_LABEL = { MINUTES: "회의록", REPORT: "보고서", PROJECT_STATUS: "진행 현황" } as const;

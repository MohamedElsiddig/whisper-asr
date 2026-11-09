import type { ReactNode } from "react";
import type { ChipTone } from "../lib/health";

/**
 * #71-3 (approved 9 Nov): the one status chip on System — a dot and a capitalised word, coloured by tone
 * (`.schip.ok|busy|warn|bad|off`; `off` is a hollow dot). `head` is the soft-background variant for a card header.
 * The word carries the meaning, so colour is never the only signal. The class is `.schip`, never History's `.st`.
 */
export function StatusChip({ tone, word, sub, head = false, className }: { tone: ChipTone; word: string; sub?: ReactNode; head?: boolean; className?: string }) {
  const chip = <span className={`schip ${tone}${head ? " hd" : ""}${className && !sub ? ` ${className}` : ""}`}>{word}</span>;
  if (sub == null || sub === "") return chip;
  return (
    <span className={`schipw${className ? ` ${className}` : ""}`}>
      {chip}
      <span className="schip-sub">{sub}</span>
    </span>
  );
}

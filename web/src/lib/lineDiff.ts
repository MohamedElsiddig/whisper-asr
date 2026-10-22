/** Minimal line diff (LCS) for prompt texts; " " same, "-" only in the old text, "+" only in the new one. */
export interface DiffLine {
  t: " " | "-" | "+";
  line: string;
}

export function lineDiff(oldText: string, newText: string): DiffLine[] {
  const a = oldText.split("\n"), b = newText.split("\n");
  const n = a.length, m = b.length;
  const L = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      out.push({ t: " ", line: a[i] });
      i++;
      j++;
    } else if (L[i + 1][j] >= L[i][j + 1]) out.push({ t: "-", line: a[i++] });
    else out.push({ t: "+", line: b[j++] });
  }
  while (i < n) out.push({ t: "-", line: a[i++] });
  while (j < m) out.push({ t: "+", line: b[j++] });
  return out;
}

import type { ButtonHTMLAttributes, ReactNode } from "react";

/**
 * Change 17: a save action that says where it stands. Clean → a quiet disabled "✓ Saved" (or the plain label for
 * entry forms with nothing saved yet); dirty → the primary "Save".
 */
export function SaveButton({
  dirty,
  busy = false,
  invalid = false,
  label = "Save",
  cleanLabel = "✓ Saved",
  type = "button",
  onClick,
}: {
  dirty: boolean;
  busy?: boolean;
  invalid?: boolean;
  label?: string;
  cleanLabel?: string;
  type?: "button" | "submit";
  onClick?: () => void;
}) {
  if (!dirty && !busy)
    return (
      <button type="button" className="btn sm" disabled>
        {cleanLabel}
      </button>
    );
  return (
    <button type={type} className="btn sm primary" disabled={busy || invalid} onClick={onClick}>
      {busy ? "Saving…" : label}
    </button>
  );
}

/** Change 17: "+ Add …" actions are dashed add-buttons, not bare links. */
export function AddButton({ children, ...rest }: { children: ReactNode } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className="btn sm addbtn" {...rest}>
      <span aria-hidden="true">+</span>
      {children}
    </button>
  );
}

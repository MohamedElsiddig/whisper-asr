import type { ReactNode } from "react";

/**
 * #71-7 (approved 9 Nov): the one on/off control, built on the shipped `.lswitch` look (track + thumb, the word
 * On/Off after it). A real `role="switch"` button: Space/Enter toggle it, `aria-checked` says the state.
 *
 * Name it one way: visible `children` (the label sits inside the button), `labelledBy` (a row's `<dt>`), or
 * `label` (aria-label). The On/Off word is decorative (`aria-hidden`) — the state is in `aria-checked`.
 */
export function Switch({
  checked,
  onChange,
  label,
  labelledBy,
  describedBy,
  disabled = false,
  id,
  stateWord = true,
  onWord = "On",
  offWord = "Off",
  className,
  children,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label?: string;
  labelledBy?: string;
  describedBy?: string;
  disabled?: boolean;
  id?: string;
  /** Show the On/Off word after the track (default). */
  stateWord?: boolean;
  onWord?: string;
  offWord?: string;
  className?: string;
  children?: ReactNode;
}) {
  return (
    <button
      type="button"
      role="switch"
      id={id}
      aria-checked={checked}
      aria-label={label}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      disabled={disabled}
      className={`lswitch${checked ? " on" : ""}${className ? ` ${className}` : ""}`}
      onClick={() => onChange(!checked)}
    >
      <span className="ltrack" aria-hidden="true"><i /></span>
      {children}
      {stateWord && <span className="lstate" aria-hidden="true">{checked ? onWord : offWord}</span>}
    </button>
  );
}

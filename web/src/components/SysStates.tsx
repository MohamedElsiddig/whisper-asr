import type { ReactNode } from "react";

/**
 * #71-11 (approved 9 Nov): one empty / error / loading pattern for every System section. The classes are the
 * shipped History ones (`.sempty`, `.serr`, `.skrow .skel`); any System-only tweak is scoped under `#p-system`
 * so History stays pixel-identical.
 */

/** Nothing here yet: a title, today's sentence, and the one action that fills it. */
export function SysEmpty({ title, children, icon, action, className }: { title: string; children?: ReactNode; icon?: ReactNode; action?: ReactNode; className?: string }) {
  return (
    <div className={`sempty sysempty${className ? ` ${className}` : ""}`}>
      {icon && <div className="ic" aria-hidden="true">{icon}</div>}
      <h3>{title}</h3>
      {children != null && <p>{children}</p>}
      {action && <div className="sysempty-act">{action}</div>}
    </div>
  );
}

/** The section couldn't load: one red strip, announced, with Try again. */
export function SysError({ children, onRetry, busy = false, retryLabel = "Try again" }: { children: ReactNode; onRetry?: () => void; busy?: boolean; retryLabel?: string }) {
  return (
    <div className="serr syserr" role="alert">
      <span>{children}</span>
      {onRetry && (
        <button type="button" className="btn sm" disabled={busy} onClick={onRetry}>
          {retryLabel}
        </button>
      )}
    </div>
  );
}

/** Fixed-height placeholder rows while a section loads (no layout jump when the data lands). */
export function SkeletonRows({ rows = 3, label = "Loading…" }: { rows?: number; label?: string }) {
  return (
    <div className="sysskel" aria-busy="true">
      <span className="sr">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div className="skrow" key={i} aria-hidden="true">
          <div className="skel" />
          <div className="skel" />
        </div>
      ))}
    </div>
  );
}

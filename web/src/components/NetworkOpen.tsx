/**
 * A76 (clean-up batch, approved 10 Nov): the warning for an app that is open on the network without a password.
 * `app_published` comes from the backend (APP_BIND not loopback, or the HTTPS proxy runs); the password flag is the
 * existing `access_password_set`. Both must be known: a settings read that has not landed shows nothing.
 */
import { useStore } from "../api/store";
import type { Settings } from "../api/types";
import { hrefFor } from "../lib/router";
import { scrollTopOnPlainClick } from "../lib/scroll";

export const networkOpen = (s: Settings | null | undefined): boolean => s?.app_published === "network" && s.access_password_set === false;

/** The small header pill, on every page, only while the app is open on the network with no password. */
export function NetworkPill() {
  const open = useStore((s) => networkOpen(s.settings));
  if (!open) return null;
  return (
    <a
      className="pill warn netpill"
      aria-label="Open on the network, no password"
      href={hrefFor.systemTab("storage")}
      onClick={scrollTopOnPlainClick}
      title="Anyone on your network can open this app. Set an access password in System → Storage & access."
    >
      <span className="dot" aria-hidden="true" />
      <span className="np-long">Open on the network</span>
      <span className="hint">· no password</span>
    </a>
  );
}

/** The banner in Storage & access, next to the access-password row. */
export function NetworkBanner({ onSetPassword, hidden }: { onSetPassword: () => void; hidden?: boolean }) {
  const open = useStore((s) => networkOpen(s.settings));
  if (!open || hidden) return null;
  return (
    <div className="netwarn" role="alert">
      <span>
        <b>Anyone on your network can open this app.</b> It is published on the network and has no password. Set one, or turn the network
        publish off (<code>APP_BIND=127.0.0.1</code> in <code>.env</code>, then <code>make up</code>).
      </span>
      <button type="button" className="btn sm primary" onClick={onSetPassword}>Set a password</button>
    </div>
  );
}

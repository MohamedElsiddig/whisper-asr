/**
 * Owner request (29 Oct 2026): every page selector — the sidebar and phone nav, the System section tabs and the
 * transcript hub tabs — lands at the top of the page.
 *
 * Two elements can scroll the page: `.main` on desktop (the app is a 100dvh flex box and `.main` has
 * `overflow: auto`), and the window on the phone (≤ 760 px `.app` is `display: block` and `.main` is
 * `overflow: visible`). Both are reset, unconditionally, so it does not matter which one is active.
 *
 * Assigning `scrollTop` is always an instant jump (no CSS `scroll-behavior: smooth` is set anywhere), so there is
 * no motion to tone down for `prefers-reduced-motion`.
 */
export function scrollPageTop() {
  const main = document.querySelector<HTMLElement>(".main");
  if (main) main.scrollTop = 0;
  (document.scrollingElement ?? document.documentElement).scrollTop = 0;
}

/**
 * The nav links' click handler: a plain left click scrolls the current page to the top before the hash changes.
 * Cmd/Ctrl/Shift/Alt-clicks and middle clicks open the link elsewhere (new tab or window), so the page the owner
 * is reading must not move; neither does a click something else already handled.
 */
export function scrollTopOnPlainClick(e: { metaKey: boolean; ctrlKey: boolean; shiftKey: boolean; altKey: boolean; button: number; defaultPrevented: boolean }) {
  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0 || e.defaultPrevented) return;
  scrollPageTop();
}

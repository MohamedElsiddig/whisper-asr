import { act, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { setStateForTests } from "../api/store";
import type { Settings } from "../api/types";
import { NetworkBanner, NetworkPill, networkOpen } from "../components/NetworkOpen";

const S = (o: Partial<Settings>) => ({ audio_retention_days: 7, access_password_set: false, ...o }) as Settings;

describe("A76 network warning", () => {
  it("is open only when published on the network with no password", () => {
    expect(networkOpen(S({ app_published: "network" }))).toBe(true);
    expect(networkOpen(S({ app_published: "network", access_password_set: true }))).toBe(false);
    expect(networkOpen(S({ app_published: "local" }))).toBe(false);
    expect(networkOpen(S({}))).toBe(false); // an older backend: say nothing
    expect(networkOpen(null)).toBe(false);
  });

  it("the header pill and the banner show only then", () => {
    act(() => setStateForTests({ settings: S({ app_published: "local" }) }));
    const { container, rerender } = render(<><NetworkPill /><NetworkBanner onSetPassword={() => {}} /></>);
    expect(container).toBeEmptyDOMElement();
    act(() => setStateForTests({ settings: S({ app_published: "network" }) }));
    rerender(<><NetworkPill /><NetworkBanner onSetPassword={() => {}} /></>);
    expect(screen.getByRole("link", { name: /Open on the network/ })).toHaveAttribute("href", "#/system?tab=storage");
    expect(screen.getByRole("alert")).toHaveTextContent("Anyone on your network can open this app.");
    act(() => setStateForTests({ settings: S({ app_published: "network", access_password_set: true }) }));
    rerender(<><NetworkPill /><NetworkBanner onSetPassword={() => {}} /></>);
    expect(container).toBeEmptyDOMElement();
  });
});

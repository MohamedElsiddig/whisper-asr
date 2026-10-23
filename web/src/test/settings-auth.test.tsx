import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, AuthRequiredError } from "../api/client";
import { getState, loadHealth, loadJobs, setStateForTests } from "../api/store";
import type { Settings } from "../api/types";
import { AuthBanner } from "../components/Shell";
import { AccessBlock, passwordError } from "../pages/System";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const base: Settings = {
  audio_retention_days: 7,
  transcript_retention_days: null,
  document_retention_days: null,
  model_idle_unload_min: 5,
  default_language: "auto",
  access_password_set: false,
};

function mount(patch: Partial<Settings> = {}) {
  act(() => setStateForTests({ settings: { ...base, ...patch }, authRequired: false }));
}

const fill = (pw: string, repeat = pw) => {
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: pw } });
  fireEvent.change(screen.getByLabelText("Repeat password"), { target: { value: repeat } });
};

describe("access password validation", () => {
  it("mirrors the backend rules", () => {
    expect(passwordError("short", "short")).toBe("Use 8–200 characters.");
    expect(passwordError(" leading", " leading")).toBe("The password can't start or end with a space.");
    expect(passwordError("a".repeat(201), "a".repeat(201))).toBe("Use 8–200 characters.");
    expect(passwordError("abcdefgh", "abcdefgi")).toBe("The passwords don't match.");
    expect(passwordError("abcdefgh", "abcdefgh")).toBeNull();
  });
});

describe("Settings → Access", () => {
  it("off: sets the password, calls the API with it and clears the fields", async () => {
    mount();
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...base, access_password_set: true });
    render(<AccessBlock />);
    expect(screen.getByText(/Off —/)).toBeInTheDocument();
    expect(screen.getByText("Required on the network. Leave unset to keep the app open on the LAN.")).toBeInTheDocument();
    fill("correct horse");
    fireEvent.click(screen.getByRole("button", { name: "Set password" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ access_password: "correct horse" }));
    expect(await screen.findByText("Saved — reload to sign in. Check it from another device to test the network.")).toBeInTheDocument();
    // The hint stays actionable: the Reload button is still there.
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
    // The card flips to the On state; opening "Change password" starts from empty fields again.
    expect(screen.getByText("On — required on the network")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Repeat password")).toHaveValue("");
  });

  it("on: renders the On state and asks before removing, then clears", async () => {
    mount({ access_password_set: true });
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...base, access_password_set: false });
    render(<AccessBlock />);
    expect(screen.getByText("On — required on the network")).toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove password" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Anyone on the LAN will be able to open the app.");
    expect(save).not.toHaveBeenCalled();
    fireEvent.click(within(dlg).getByRole("button", { name: "Remove password" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ access_password_clear: true }));
    expect(await screen.findByText("Removed — the app is open on the LAN again.")).toBeInTheDocument();
  });

  it("on: changes the password through its own fields", async () => {
    mount({ access_password_set: true });
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...base, access_password_set: true });
    render(<AccessBlock />);
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    fill("another-password");
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ access_password: "another-password" }));
  });

  it("rejects a short password and a mismatch locally", async () => {
    mount();
    const save = vi.spyOn(api, "saveSettings");
    render(<AccessBlock />);
    fill("short");
    fireEvent.click(screen.getByRole("button", { name: "Set password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Use 8–200 characters.");
    fill("longenough1", "longenough2");
    fireEvent.click(screen.getByRole("button", { name: "Set password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The passwords don't match.");
    expect(save).not.toHaveBeenCalled();
  });
});

describe("401 handling", () => {
  it("raises the banner on a 401 and clears it when a request succeeds", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ error: "authentication required" }), { status: 401, headers: { "Content-Type": "application/json" } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: "healthy" }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    await act(async () => {
      await expect(api.health()).rejects.toBeInstanceOf(AuthRequiredError);
    });
    expect(getState().authRequired).toBe(true);

    render(<AuthBanner />);
    expect(screen.getByText("Authentication required — Reload to sign in")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();

    await act(async () => {
      await api.health();
    });
    expect(getState().authRequired).toBe(false);
    expect(screen.queryByText("Authentication required — Reload to sign in")).not.toBeInTheDocument();
  });

  it("shows no banner by default", () => {
    mount();
    render(<AuthBanner />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps a 401 out of healthError/jobsError, then clears both once a request succeeds", async () => {
    const headers = { "Content-Type": "application/json" };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ error: "authentication required" }), { status: 401, headers }));
    vi.stubGlobal("fetch", fetchMock);
    act(() => setStateForTests({ authRequired: false, healthError: null, jobsError: null }));

    // A LAN tab without the password: the banner is the single message, no red health/jobs error.
    await act(async () => {
      await loadHealth();
      await loadJobs();
    });
    expect(getState().authRequired).toBe(true);
    expect(getState().healthError).toBeNull();
    expect(getState().jobsError).toBeNull();

    // The browser has prompted by now: the next success clears the banner and any leftover error.
    fetchMock.mockImplementation(async () => new Response(JSON.stringify({ status: "healthy", items: [] }), { status: 200, headers }));
    await act(async () => {
      await loadHealth();
      await loadJobs();
    });
    expect(getState().authRequired).toBe(false);
    expect(getState().healthError).toBeNull();
    expect(getState().jobsError).toBeNull();
  });

  it("still surfaces a failure that is not a 401", async () => {
    const headers = { "Content-Type": "application/json" };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ error: "boom" }), { status: 500, headers })));
    act(() => setStateForTests({ authRequired: false, healthError: null, jobsError: null }));
    await act(async () => {
      await loadHealth();
      await loadJobs();
    });
    expect(getState().healthError).toBe("boom");
    expect(getState().jobsError).toBe("boom");
  });
});

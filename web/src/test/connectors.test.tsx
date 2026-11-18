import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import type { Connector } from "../api/types";
import { ConnectorsCard } from "../components/ConnectorsCard";

// #92-1 Connectors card ([sample] names and hints; never a real secret).
const conn = (o: Partial<Connector>): Connector => ({
  id: "c1", kind: "slack_webhook", label: "Team updates", config: {}, has_secret: true, secret_hint: "••••x7Qa", enabled: true, last_test: null, ...o,
});
const at = "2026-11-17T10:00:00Z";

afterEach(() => vi.restoreAllMocks());

const row = (name: string) => screen.getByText(name).closest("li")!;

describe("ConnectorsCard", () => {
  it("renders each Test result", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([
      conn({ id: "a", label: "Hook ok", last_test: { ok: true, at, error: null } }),
      conn({ id: "b", label: "Repos", kind: "github", config: { repos: ["acme/console", "acme/worker"] }, last_test: { ok: true, at, error: null } }),
      conn({ id: "c", label: "Lin", kind: "linear", last_test: { ok: false, at, error: "secret_rejected" } }),
      conn({ id: "d", label: "Hook gone", last_test: { ok: false, at, error: "secret_rejected" } }),
      conn({ id: "e", label: "No secret", has_secret: false, secret_hint: null }),
    ]);
    render(<ConnectorsCard />);
    await screen.findByText("Hook ok");
    expect(within(row("Hook ok")).getByText("✓ ok · nothing posted")).toBeInTheDocument();
    expect(within(row("Repos")).getByText("✓ 2 repos found")).toBeInTheDocument();
    expect(within(row("Lin")).getByText("✗ key rejected")).toBeInTheDocument();
    expect(within(row("Hook gone")).getByText("✗ webhook not found")).toBeInTheDocument();
    expect(within(row("No secret")).getByText("add the webhook first")).toBeInTheDocument();
    expect(within(row("No secret")).getByRole("button", { name: "Test" })).toBeDisabled();
  });

  it("shows testing… then the fresh result; Linear loads its teams after an ok Test", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([conn({ kind: "linear", label: "Lin", config: {} })]);
    let done!: (v: { ok: boolean; error: string | null }) => void;
    vi.spyOn(api, "testConnector").mockReturnValue(new Promise((r) => (done = r)));
    const targets = vi.spyOn(api, "connectorTargets").mockResolvedValue([{ id: "t1", name: "ENG Engineering" }]);
    render(<ConnectorsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(screen.getByText("testing…")).toBeInTheDocument();
    done({ ok: true, error: null });
    await screen.findByText("✓ ok");
    await waitFor(() => expect(targets).toHaveBeenCalledWith("c1"));
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(await screen.findByRole("option", { name: "ENG Engineering" })).toBeInTheDocument();
  });

  it("a bad webhook disables Save with the red line; a good one adds the connector", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([]);
    const add = vi.spyOn(api, "addConnector").mockImplementation(async (b) => conn({ id: "n", label: b.label ?? "Slack", secret_hint: "••••XXXX" }));
    render(<ConnectorsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "+ Slack webhook" }));
    const field = screen.getByLabelText("Slack Webhook URL");
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveAttribute("autocomplete", "off");
    fireEvent.change(field, { target: { value: "https://example.com/hooks/T000/B000/XXXX" } });
    expect(screen.getByRole("alert")).toHaveTextContent("That isn't a Slack webhook — it must start with https://hooks.slack.com/services/");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(field, { target: { value: "https://hooks.slack.com/services/T000/B000/XXXX" } });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith({ kind: "slack_webhook", secret: "https://hooks.slack.com/services/T000/B000/XXXX" }));
    expect(await screen.findByText("webhook saved")).toBeInTheDocument();
  });

  it("never echoes the saved secret: Edit starts empty, and empty keeps it", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([conn({ kind: "github", label: "Repos", secret_hint: "••••9fK2", config: { repos: ["acme/console"] } })]);
    const upd = vi.spyOn(api, "updateConnector").mockImplementation(async (_id, b) => conn({ kind: "github", label: "Repos", secret_hint: "••••9fK2", ...b }));
    render(<ConnectorsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const field = screen.getByLabelText("Repos Token") as HTMLInputElement;
    expect(field.value).toBe("");
    expect(field.placeholder).toContain("leave empty to keep ••••9fK2");
    const repo = screen.getByPlaceholderText("owner/repo");
    fireEvent.change(repo, { target: { value: "acme/worker" } });
    fireEvent.keyDown(repo, { key: "Enter" });
    expect(screen.getByRole("button", { name: "Remove acme/worker" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("c1", { config: { repos: ["acme/console", "acme/worker"] } }));
  });

  it("GitHub issue label: shown on the row, prefilled on Edit, a comma blocks Save, empty clears it", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([conn({ kind: "github", label: "Repos", config: { repos: ["acme/console", "acme/worker"], label: "from-notes" } })]);
    const upd = vi.spyOn(api, "updateConnector").mockImplementation(async (_id, b) => conn({ kind: "github", label: "Repos", ...b }));
    render(<ConnectorsCard />);
    expect(await screen.findByText("2 repos · label from-notes")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const lbl = screen.getByLabelText("Issue label") as HTMLInputElement;
    expect(lbl.value).toBe("from-notes");
    fireEvent.change(lbl, { target: { value: "a,b" } });
    expect(screen.getByRole("alert")).toHaveTextContent("no commas");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(lbl, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("c1", { config: { repos: ["acme/console", "acme/worker"] } }));
    expect(await screen.findByText("2 repos")).toBeInTheDocument();
  });

  it("Add sends the issue label; Edit renames the connector", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([]);
    const add = vi.spyOn(api, "addConnector").mockImplementation(async (b) => conn({ id: "n", kind: b.kind, label: b.label ?? "GitHub", config: b.config ?? {} }));
    const upd = vi.spyOn(api, "updateConnector").mockImplementation(async (_id, b) => conn({ id: "n", kind: "github", label: b.label ?? "Work", config: { label: "from-notes" } }));
    render(<ConnectorsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "+ GitHub" }));
    expect(screen.getByLabelText("Issue label")).toHaveAttribute("placeholder", "from-notes");
    fireEvent.change(screen.getByLabelText("Label"), { target: { value: "Work" } });
    fireEvent.change(screen.getByLabelText("GitHub Token"), { target: { value: "github_pat_SAMPLE" } });
    fireEvent.change(screen.getByLabelText("Issue label"), { target: { value: " from-notes " } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(add).toHaveBeenCalledWith({ kind: "github", secret: "github_pat_SAMPLE", label: "Work", config: { repos: [], label: "from-notes" } }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const name = screen.getByLabelText("Label") as HTMLInputElement;
    expect(name.value).toBe("Work");
    fireEvent.change(name, { target: { value: "Work repos" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(upd).toHaveBeenCalledWith("n", { label: "Work repos" }));
  });

  it("Remove asks inline, then deletes", async () => {
    vi.spyOn(api, "connectors").mockResolvedValue([conn({})]);
    const rm = vi.spyOn(api, "removeConnector").mockResolvedValue(undefined);
    render(<ConnectorsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    const box = screen.getByRole("alert");
    expect(box).toHaveTextContent("Remove Team updates? The webhook is deleted from this app. Slack keeps it — remove it there too if it leaked.");
    fireEvent.click(within(box).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(rm).toHaveBeenCalledWith("c1"));
    expect(await screen.findByText("No connectors yet")).toBeInTheDocument();
  });
});

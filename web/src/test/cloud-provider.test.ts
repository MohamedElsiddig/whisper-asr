/** A removed cloud provider falls back to the saved one, like the server's TextModels.cloud_provider(). */
import { describe, expect, it } from "vitest";
import type { Provider } from "../api/types";
import { cloudLabel, cloudProvider } from "../lib/textmodel";

const go = { id: "p-go", label: "OpenCode Go", enabled: true, has_key: true, model: "deepseek-v4.1-flash", is_default: true } as unknown as Provider;

describe("cloudProvider", () => {
  it("keeps the chosen provider when it exists", () => {
    expect(cloudProvider([go], "p-go")?.id).toBe("p-go");
  });
  it("falls back to the saved provider when the chosen one was removed", () => {
    expect(cloudProvider([go], "p-gone")?.id).toBe("p-go");
    expect(cloudLabel([go], "p-gone", null)).toBe("OpenCode Go · deepseek-v4.1-flash");
  });
});

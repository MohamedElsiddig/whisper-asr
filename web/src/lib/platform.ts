/**
 * The machine the app runs on, as reported by the host helper (`/api/host` → platform).
 *
 * Everything user-facing that used to say "this Mac" goes through here, so the same console reads
 * correctly on the owner's Mac (native MLX worker) and on the Linux laptop (CUDA worker container).
 * `unknown` means the helper has not answered yet: keep the macOS copy, which is the historic default.
 */
import { useStore } from "../api/store";

export type HostPlatform = "darwin" | "linux" | "unknown";

export function useHostPlatform(): HostPlatform {
  return useStore((s) => s.host?.platform ?? "unknown");
}

export const isLinux = (p: HostPlatform) => p === "linux";

/** "this Mac" / "this machine" — for labels and inline copy. */
export const machineNoun = (p: HostPlatform) => (p === "darwin" ? "this Mac" : "this machine");

/** Short engine label for the header line: keeps the worker's own device string. */
export const platformDevice = (p: HostPlatform, device: string | null | undefined) => {
  if (device) return device;
  return p === "darwin" ? "Apple GPU" : p === "linux" ? "NVIDIA GPU" : "GPU";
};

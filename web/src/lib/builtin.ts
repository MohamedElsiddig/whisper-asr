/**
 * Change 44: the writes the Built-in panel needs on top of `PUT /api/textmodel`.
 *
 * They are `api` routes like every other call (review S8): routing them through the shared client means a
 * 401 on Download/Cancel/Test raises the app's "Reload to sign in" banner, and their errors are the app's
 * own `ApiError`. The panel keeps its own error line for the sentence itself.
 */
import { api } from "../api/client";
import type { CustomAddInput, CustomInspectInput, TextModelSource, TextModelTest } from "../api/types";

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

/** `POST /api/textmodel/builtin/download {model?}` — one at a time; the card polls the state for progress. */
export const builtinDownload = (model?: string) => api.textModelBuiltinDownload(model);

/** `POST /api/textmodel/builtin/download/cancel` — stops the stream and leaves the model not downloaded. */
export const builtinCancelDownload = () => api.textModelBuiltinCancelDownload();

/** `POST /api/textmodel/test {source:"builtin"}` — the card's only costly call, never automatic. */
export const builtinTest = () => api.textModelBuiltinTest();

/**
 * #49: the three custom-model routes. `inspect` resolves a repository and lists its files (nothing is
 * downloaded); `customAdd` adds one and starts its download (202 started, 200 already listed / busy — the
 * worker's `warning` then rides in `builtin.custom.warning`); `customRemove` is `Remove from list` only, and
 * the worker refuses it while the file is on disk, in memory or downloading.
 */
export const customInspect = (body: CustomInspectInput) => api.textModelCustomInspect(body);
export const customAdd = (body: CustomAddInput) => api.textModelCustomAdd(body);
export const customRemove = (model: string) => api.textModelCustomRemove(model);

/** The test's answer, defensively read (a failed test is a result, not an HTTP error). */
export function normaliseTest(raw: unknown, source: TextModelSource, model: string): TextModelTest {
  const r = isObj(raw) ? raw : {};
  return {
    ok: r.ok === true,
    source: source,
    model: typeof r.model === "string" && r.model ? r.model : model,
    sec: typeof r.sec === "number" && isFinite(r.sec) ? r.sec : 0,
    error: typeof r.error === "string" && r.error ? r.error : null,
  };
}

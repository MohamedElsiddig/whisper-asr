import { useEffect, useRef } from "react";
import { useUpload } from "../lib/upload";
import { takeNew } from "../lib/newIntent";
import { ModelBanner } from "../components/Workers";
import { SetupBanner } from "../components/Models";
import { Kpis, RuntimeLine } from "../components/Kpis";
import { NewTranscription, type NewTranscriptionHandle } from "../components/NewTranscription";
import { RequestLog } from "../components/RequestLog";
import { SpeedChart } from "../components/SpeedChart";
import { UploadCard } from "../components/JobCard";

/**
 * Change 52c (approved 2026-10-27): Transcribe starts work — it no longer keeps the last transcript below the
 * card. Opening a recording is `#/job/{id}` (the hub), reached from History or right after an upload.
 *
 * Owner modification: the KPI cards and the runtime line stay here (f2, collapsing them to one line, was rejected).
 */
export function TranscribePage() {
  const newRef = useRef<NewTranscriptionHandle>(null);
  const upload = useUpload();

  // Change 52c: the job page's "Upload another ▾" sends a one-shot request through the route change.
  useEffect(() => {
    const a = takeNew();
    if (!a) return;
    newRef.current?.focus();
    if (a === "file") newRef.current?.pickFile();
    else newRef.current?.record(a === "call" ? "call" : "mic");
  }, []);

  return (
    <main className="page" id="p-transcribe">
      <SetupBanner />
      <ModelBanner />
      <Kpis />
      <RuntimeLine />
      <div className="work">
        <div className="col">
          <NewTranscription ref={newRef} />
          {upload && <UploadCard u={upload} />}
        </div>
        <div className="col">
          <SpeedChart />
          <RequestLog current={null} />
        </div>
      </div>
    </main>
  );
}

import { useEffect, useRef, useState } from "react";
import { loadDetail, useStore } from "../api/store";
import { EmptyJob } from "../components/EmptyJob";
import { Icon } from "../components/Icons";
import { JobCard, UploadCard } from "../components/JobCard";
import type { NewAction } from "../components/ExportBar";
import { useUpload } from "../lib/upload";
import { ModelBanner } from "../components/Workers";
import { SetupBanner } from "../components/Models";
import { Kpis, RuntimeLine } from "../components/Kpis";
import { NewTranscription, type NewTranscriptionHandle } from "../components/NewTranscription";
import { RequestLog } from "../components/RequestLog";
import { SpeedChart } from "../components/SpeedChart";
import { hrefFor } from "../lib/router";

function pickDefault(jobs: { id: string; status: string }[]): string | null {
  return (jobs.find((j) => j.status === "running") ?? jobs[0])?.id ?? null;
}

export function TranscribePage({ jobId, at = null }: { jobId: string | null; at?: number | null }) {
  const jobs = useStore((s) => s.jobs);
  const loaded = useStore((s) => s.jobsLoaded);
  const selected = jobId ?? pickDefault(jobs);
  const detail = useStore((s) => (selected ? s.details[selected] : undefined));
  const [missing, setMissing] = useState<string | null>(null);
  const newRef = useRef<NewTranscriptionHandle>(null);
  const upload = useUpload();

  useEffect(() => {
    if (!selected || detail) return;
    let live = true;
    loadDetail(selected).then((d) => live && setMissing(d ? null : selected));
    return () => {
      live = false;
    };
  }, [selected, detail]);

  // Change 16: runs inside the click so the file picker is allowed to open.
  const onNew = (a: NewAction) => {
    const h = newRef.current;
    if (!h) return;
    if (a === "file") h.pickFile();
    else h.record(a === "call" ? "call" : "mic");
  };

  let jobArea: React.ReactNode;
  if (upload) jobArea = <UploadCard u={upload} />;
  else if (detail) jobArea = <JobCard job={detail} onNew={onNew} at={at} />;
  else if (selected && missing === selected)
    jobArea = (
      <section className="card emptycard">
        <div className="empty">
          <span className="fic" style={{ width: 36, height: 36, borderRadius: 9 }}><Icon name="alert" size={16} /></span>
          <h3>Job not found</h3>
          <p>It may have been deleted. <a className="btn sm" href={hrefFor.history}>Open History</a></p>
        </div>
      </section>
    );
  else if (selected || !loaded)
    jobArea = (
      <section className="card job" aria-busy="true" aria-label="Loading job">
        <div className="ch jh"><span className="fic"><Icon name="note" size={12} /></span><div className="fname" style={{ flex: 1 }}><div className="skeleton" style={{ width: 160 }} /></div></div>
        <div className="tbox">Loading transcript…</div>
      </section>
    );
  else jobArea = <EmptyJob />;

  return (
    <main className="page" id="p-transcribe">
      <SetupBanner />
      <ModelBanner />
      <Kpis />
      <RuntimeLine />
      <div className="work">
        <div className="col">
          <NewTranscription ref={newRef} />
          {jobArea}
        </div>
        <div className="col">
          <SpeedChart />
          <RequestLog current={detail?.id ?? selected} />
        </div>
      </div>
    </main>
  );
}

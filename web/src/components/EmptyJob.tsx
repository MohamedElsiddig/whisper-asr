import { API_BASE } from "../lib/constants";
import { hrefFor } from "../lib/router";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";

export function curlExample(file = "recording.ogg") {
  return `curl ${API_BASE}/v1/audio/transcriptions \\\n  -F file=@${file} \\\n  -F model=large-v3-turbo \\\n  -F language=ar`;
}

export function EmptyJob() {
  return (
    <section className="card emptycard" aria-labelledby="h-empty">
      <div className="empty">
        <span className="fic" style={{ width: 36, height: 36, borderRadius: 9 }}><Icon name="note" size={16} /></span>
        <h3 id="h-empty">No transcript yet</h3>
        <p>Drop a file above, press Record, or send audio from a script.</p>
        <div className="code">
          <pre>
            <span className="tok-f">curl</span>
            {curlExample().slice(4)}
          </pre>
          <CopyButton text={curlExample()} label="Copy" className="btn sm cp" />
        </div>
        <p style={{ marginTop: 8 }}><a className="btn sm" href={hrefFor.api}>API reference →</a></p>
      </div>
    </section>
  );
}

import { useId, useRef, useState, type ReactNode } from "react";
import { useStore } from "../api/store";
import { CopyButton } from "../components/ExportBar";
import { API_BASE, FALLBACK, FORMATS_LABEL } from "../lib/constants";
import { fmtLimit } from "../lib/format";

interface Tab {
  id: string;
  label: string;
  body: ReactNode;
  copy?: string;
}

/** WAI-ARIA tabs: arrow keys move between tabs, the panel is a <pre>. */
function Tabs({ tabs, initial, label, copy = true }: { tabs: Tab[]; initial?: string; label: string; copy?: boolean }) {
  const [sel, setSel] = useState(initial ?? tabs[0].id);
  const uid = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const cur = tabs.find((t) => t.id === sel) ?? tabs[0];
  const onKey = (e: React.KeyboardEvent, i: number) => {
    let n = i;
    if (e.key === "ArrowRight") n = (i + 1) % tabs.length;
    else if (e.key === "ArrowLeft") n = (i - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") n = 0;
    else if (e.key === "End") n = tabs.length - 1;
    else return;
    e.preventDefault();
    setSel(tabs[n].id);
    refs.current[n]?.focus();
  };
  return (
    <>
      <div className="tabrow">
        <div role="tablist" aria-label={label} className="tabs">
          {tabs.map((t, i) => (
            <button
              key={t.id}
              ref={(el) => {
                refs.current[i] = el;
              }}
              role="tab"
              type="button"
              id={`${uid}-t-${t.id}`}
              aria-selected={t.id === cur.id}
              aria-controls={`${uid}-p`}
              tabIndex={t.id === cur.id ? 0 : -1}
              onClick={() => setSel(t.id)}
              onKeyDown={(e) => onKey(e, i)}
            >
              {t.label}
            </button>
          ))}
        </div>
        {copy && <CopyButton text={cur.copy ?? ""} label="Copy" />}
      </div>
      <pre role="tabpanel" id={`${uid}-p`} aria-labelledby={`${uid}-t-${cur.id}`} tabIndex={0}>
        {cur.body}
      </pre>
    </>
  );
}

const S = ({ children }: { children: ReactNode }) => <span className="tok-s">{children}</span>;
const K = ({ children }: { children: ReactNode }) => <span className="tok-k">{children}</span>;
const F = ({ children }: { children: ReactNode }) => <span className="tok-f">{children}</span>;
const C = ({ children }: { children: ReactNode }) => <span className="tok-c">{children}</span>;

const AR1 = "لا أقلص بسنة، بسانة، بس إذا وضحت البكتر وبدأنا";
const AR2 = "الآن مئة بالمئة نشتغل على هاي التاسك بالشكل الواضح،";

export function ApiDocsPage() {
  const model = useStore((s) => s.health?.worker.model) ?? FALLBACK.model;
  const maxMb = useStore((s) => s.health?.limits.max_upload_mb) ?? FALLBACK.maxUploadMb;
  const reachable = useStore((s) => !!s.health);
  const base = `${API_BASE}/v1`;
  const mcp = `${API_BASE}/mcp`;
  const groqBase = `${API_BASE}/openai/v1`;
  const hermes = `# Hermes Agent (NousResearch) speech-to-text via its Groq path\nGROQ_BASE_URL=${groqBase}\nGROQ_API_KEY=local            # any non-empty value\n# or its OpenAI path\nSTT_OPENAI_BASE_URL=${base}`;
  const groqPy = `from openai import OpenAI\nclient = OpenAI(base_url="${groqBase}", api_key="local")   # or /v1\ntext = client.audio.transcriptions.create(model="whisper-large-v3-turbo",\n                                          file=open("meeting.m4a", "rb"), response_format="text")`;

  const curl = `curl ${base}/audio/transcriptions \\\n  -F file=@recording.ogg \\\n  -F model=${model} \\\n  -F language=ar \\\n  -F response_format=verbose_json`;
  const py = `from openai import OpenAI\n\nclient = OpenAI(base_url="${base}", api_key="local")\n\nwith open("recording.ogg", "rb") as f:\n    r = client.audio.transcriptions.create(\n        model="${model}",\n        file=f,\n        language="ar",\n        response_format="verbose_json",\n    )\nprint(r.text)`;
  const cc = `claude mcp add --transport http whisper-asr ${mcp}`;
  const cd = `{\n  "mcpServers": {\n    "whisper-asr": {\n      "command": "/usr/local/bin/docker",\n      "args": ["exec", "-i", "whisper-asr-app-1", "python", "-m", "whisper_app.mcp_stdio"]\n    }\n  }\n}`;
  const lm = `{\n  "mcpServers": {\n    "whisper-asr": { "url": "${mcp}" }\n  }\n}`;

  return (
    <main className="page" id="p-api">
      <div className="pgrid">
        <section className="card" aria-labelledby="h-base">
          <div className="ch"><h2 id="h-base">Base URL</h2><span className="note left">OpenAI-compatible · no key needed on this machine</span></div>
          <div className="urlrow"><span className="path">{base}</span><CopyButton text={base} label="Copy" /></div>
          {/* API keys per client: one line on how to send a key (made in System → Storage & access → API keys). */}
          <p className="hint ak-doc">Send <code>Authorization: Bearer wak_…</code> when a key is required (keys: System → Storage &amp; access → API keys).</p>
        </section>

        <section className="card" aria-labelledby="h-post">
          <div className="ch"><span className="method post">POST</span><h2 id="h-post" className="mono">/v1/audio/transcriptions</h2></div>
          <div className="ep">
            <div>
              <p className="lead">Upload one audio file, get the transcript back. Jobs run one at a time on the GPU; extra requests wait in the queue.</p>
              <table className="params">
                <tbody>
                  <tr><td><code>file</code><span className="req">required</span><span className="ty">file</span></td><td>{FORMATS_LABEL}, {fmtLimit(maxMb)} max</td></tr>
                  <tr>
                    <td><code>model</code><span className="ty">string</span></td>
                    <td>
                      <span className="chip">{model}</span>
                      {/* #57k (text only): the ids /v1/models lists */}
                      <ul className="p57-ids" aria-label="Model ids">
                        <li><code>large-v3-turbo</code> · any language · fast</li>
                        <li><code>cohere-transcribe-2</code> · 14 languages incl. Arabic and English · no prompt</li>
                        <li><code>large-v3-turbo-ar</code> · Arabic dialects only · no prompt</li>
                        <li><code>large-v3</code>, <code>parakeet-*</code> · retired names: they run Cohere Transcribe 2 (Turbo, with a note, where it can't)</li>
                      </ul>
                    </td>
                  </tr>
                  <tr><td><code>language</code><span className="ty">string</span></td><td>ISO code such as <span className="chip">ar</span> or <span className="chip">en</span>. Leave out to auto-detect.</td></tr>
                  <tr><td><code>prompt</code><span className="ty">string</span></td><td>Names and terms, helps spelling.</td></tr>
                  <tr><td><code>response_format</code><span className="ty">string</span></td><td><span className="chip">json</span><span className="chip">text</span><span className="chip">srt</span><span className="chip">vtt</span><span className="chip">verbose_json</span> &nbsp;default json</td></tr>
                </tbody>
              </table>
            </div>
            <div>
              <Tabs
                label="Request example"
                tabs={[
                  { id: "curl", label: "curl", copy: curl, body: <><F>curl</F>{curl.slice(4)}</> },
                  {
                    id: "py",
                    label: "python",
                    copy: py,
                    body: (
                      <>
                        <K>from</K> openai <K>import</K> OpenAI{"\n\n"}client = OpenAI(base_url=<S>"{base}"</S>, api_key=<S>"local"</S>){"\n\n"}
                        <K>with</K> open(<S>"recording.ogg"</S>, <S>"rb"</S>) <K>as</K> f:{"\n"}    r = client.audio.transcriptions.create({"\n"}        model=<S>"{model}"</S>,{"\n"}        file=f,{"\n"}        language=<S>"ar"</S>,{"\n"}        response_format=<S>"verbose_json"</S>,{"\n"}    ){"\n"}print(r.text)
                      </>
                    ),
                  },
                ]}
              />
              <div className="subh">Response</div>
              <Tabs
                label="Response format"
                copy={false}
                initial="vj"
                tabs={[
                  { id: "json", label: "json", body: <>{'{ "text": "'}<bdi>{AR1} …</bdi>{'" }'}</> },
                  { id: "text", label: "text", body: <span dir="auto">{AR1} {AR2} …</span> },
                  { id: "srt", label: "srt", body: <>{"1\n00:00:00,000 --> 00:00:04,000\n"}<bdi>{AR1}</bdi>{"\n\n2\n00:00:04,000 --> 00:00:09,000\n"}<bdi>{AR2}</bdi></> },
                  { id: "vtt", label: "vtt", body: <>{"WEBVTT\n\n00:00.000 --> 00:04.000\n"}<bdi>{AR1}</bdi>{"\n\n00:04.000 --> 00:09.000\n"}<bdi>{AR2}</bdi></> },
                  {
                    id: "vj",
                    label: "verbose_json",
                    body: (
                      <>
                        {'{\n  "task": "transcribe",\n  "language": "ar",\n  "duration": 20.0,\n  "text": "'}<bdi>{AR1} …</bdi>{'",\n  "segments": [\n    { "id": 0, "start": 0.0, "end": 4.0, "text": "'}<bdi>{AR1}</bdi>{'" },\n    { "id": 1, "start": 4.0, "end": 9.0, "text": "'}<bdi>{AR2}</bdi>{'" }\n  ]\n}'}
                      </>
                    ),
                  },
                ]}
              />
            </div>
          </div>
        </section>

        <section className="card" aria-labelledby="h-get">
          <div className="ch"><span className="method get">GET</span><h2 id="h-get" className="mono">/v1/models</h2></div>
          <div className="ep">
            <div><p className="lead" style={{ margin: 0 }}>Lists the local models. Use an id as <code>model</code> above.</p></div>
            <div>
              <pre><F>curl</F> {base}/models</pre>
              <div className="subh">Response</div>
              <pre>{`{\n  "object": "list",\n  "data": [\n    { "id": "large-v3-turbo", "object": "model", "owned_by": "local" },\n    { "id": "cohere-transcribe-2", "object": "model", "owned_by": "local" },\n    { "id": "large-v3-turbo-ar", "object": "model", "owned_by": "local" }\n  ]\n}`}</pre>
            </div>
          </div>
        </section>

        <section className="card" aria-labelledby="h-groq">
          <div className="ch"><span className="method post">POST</span><h2 id="h-groq" className="mono">/openai/v1/audio/transcriptions</h2><span className="note left">Groq layout · Hermes Agent</span></div>
          <div className="ep">
            <div>
              <p className="lead">Same routes under <code>/openai/v1</code> for Groq clients. Any model name works (<span className="chip">whisper-large-v3-turbo</span><span className="chip">whisper-1</span>) and maps to the local model; any bearer key is accepted on localhost.</p>
              <div className="urlrow" style={{ padding: 0 }}><span className="path">{groqBase}</span><CopyButton text={groqBase} label="Copy" /></div>
            </div>
            <div>
              <Tabs
                label="Groq client example"
                tabs={[
                  {
                    id: "hermes",
                    label: "Hermes Agent",
                    copy: hermes,
                    body: (
                      <>
                        <C>{"# Hermes Agent (NousResearch) speech-to-text via its Groq path"}</C>
                        {`\nGROQ_BASE_URL=${groqBase}\nGROQ_API_KEY=local            `}<C>{"# any non-empty value"}</C>
                        {"\n"}<C>{"# or its OpenAI path"}</C>
                        {`\nSTT_OPENAI_BASE_URL=${base}`}
                      </>
                    ),
                  },
                  {
                    id: "gpy",
                    label: "python",
                    copy: groqPy,
                    body: (
                      <>
                        <K>from</K> openai <K>import</K> OpenAI{"\n"}client = OpenAI(base_url=<S>"{groqBase}"</S>, api_key=<S>"local"</S>)   <C># or /v1</C>{"\n"}
                        text = client.audio.transcriptions.create(model=<S>"whisper-large-v3-turbo"</S>,{"\n"}{"                                          "}file=open(<S>"meeting.m4a"</S>, <S>"rb"</S>), response_format=<S>"text"</S>)
                      </>
                    ),
                  },
                ]}
              />
            </div>
          </div>
        </section>

        <section className="card" aria-labelledby="h-mcp">
          <div className="ch">
            <span className="method mcp">MCP</span>
            <h2 id="h-mcp">MCP server</h2>
            <span className="note left">Streamable HTTP</span>
            <span className="end">{reachable ? <span className="pill ok"><span className="dot" />available</span> : <span className="pill neutral"><span className="dot" />unknown</span>}</span>
          </div>
          <div className="ep">
            <div>
              <div className="urlrow" style={{ padding: "0 0 10px" }}><span className="path">{mcp}</span><CopyButton text={mcp} label="Copy" /></div>
              <div className="tw">
                <table className="params mcpt">
                  <tbody>
                    <tr><td><span className="micro">Tool</span></td><td><span className="micro">Arguments</span></td><td><span className="micro">Returns</span></td></tr>
                    <tr><td><code>transcribe</code></td><td><code>path</code> <span className="ty in">file on this machine: ~/Downloads, ~/Desktop, ~/Documents</span><br /><code>language</code> <span className="chip">ar</span><span className="chip">en</span><span className="chip">auto</span> <span className="ty in">default ar</span><br /><code>prompt</code></td><td>job id, language, duration, timestamped transcript</td></tr>
                    <tr><td><code>get_transcript</code></td><td><code>job_id</code><br /><code>format</code> <span className="chip">text</span><span className="chip">timestamps</span><span className="chip">srt</span><span className="chip">vtt</span><span className="chip">json</span></td><td>the transcript in that format</td></tr>
                    <tr><td><code>list_jobs</code></td><td><code>limit</code>, <code>query</code></td><td>recent jobs</td></tr>
                    <tr><td><code>generate_documents</code></td><td><code>job_id</code><br /><code>provider</code> <span className="ty in">label or id, optional</span></td><td>paths of the SRS + English translation (PDF/HTML in ~/Downloads/whisper-asr/)</td></tr>
                    <tr><td><code>get_document_instructions</code></td><td><code>kind</code> <span className="chip">srs</span><span className="chip">translation</span></td><td>instructions, HTML template and writing rules, so the client writes the document itself</td></tr>
                    <tr><td><code>save_document</code></td><td><code>job_id</code>, <code>kind</code>, <code>html</code><br /><code>title</code> <span className="ty in">optional</span></td><td>saved HTML + PDF paths in ~/Downloads/whisper-asr/</td></tr>
                    <tr><td><code>health</code></td><td><span className="ty in">none</span></td><td>worker / model state</td></tr>
                  </tbody>
                </table>
              </div>
              <p className="lead" style={{ margin: "10px 0 0" }}>
                Files are read from folders mounted read-only into the container; localhost only. With Claude Desktop or Claude Code, the client can write the documents on your own subscription: <code>get_document_instructions</code> → write → <code>save_document</code>.
              </p>
            </div>
            <div>
              <div className="subh first">Connect</div>
              <Tabs
                label="MCP client"
                tabs={[
                  { id: "cc", label: "Claude Code", copy: cc, body: <><F>claude</F>{cc.slice(6)}</> },
                  {
                    id: "cd",
                    label: "Claude Desktop",
                    copy: cd,
                    body: (
                      <>
                        <C>{"// claude_desktop_config.json (stdio via docker exec)"}</C>
                        {'\n{\n  "mcpServers": {\n    "whisper-asr": {\n      "command": '}<S>"/usr/local/bin/docker"</S>{',\n      "args": ['}<S>"exec"</S>, <S>"-i"</S>, <S>"whisper-asr-app-1"</S>, <S>"python"</S>, <S>"-m"</S>, <S>"whisper_app.mcp_stdio"</S>{"]\n    }\n  }\n}"}
                      </>
                    ),
                  },
                  { id: "lm", label: "LM Studio", copy: lm, body: <><C>{"// mcp.json"}</C>{'\n{\n  "mcpServers": {\n    "whisper-asr": { "url": '}<S>"{mcp}"</S>{" }\n  }\n}"}</> },
                ]}
              />
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}

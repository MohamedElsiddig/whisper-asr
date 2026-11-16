/**
 * P3.4 Safe recording: crash backup of recorder chunks in IndexedDB.
 * Every call is wrapped in try/catch and becomes a no-op when IndexedDB is missing or blocked;
 * the in-memory recording never depends on it.
 */

export interface RecSessionMeta {
  sid: string;
  startedAt: number; // ms epoch
  updatedAt: number;
  mime: string;
  ext: string;
  channels: 1 | 2;
  durationSec: number;
  language: string;
  prompt: string;
  workerId: string | null;
  marks?: { t: number; note: string }[];
  /** #82-2: the note this recording goes into (a recovered take still goes there). */
  noteId?: string | null;
}

export interface RecoveredRecording {
  meta: RecSessionMeta;
  blob: Blob;
}

const DB = "whisper-rec-backup";
const VERSION = 1;

function open(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    try {
      if (typeof indexedDB === "undefined") return resolve(null);
      const r = indexedDB.open(DB, VERSION);
      r.onupgradeneeded = () => {
        const db = r.result;
        if (!db.objectStoreNames.contains("sessions")) db.createObjectStore("sessions", { keyPath: "sid" });
        if (!db.objectStoreNames.contains("chunks")) db.createObjectStore("chunks", { keyPath: ["sid", "seq"] });
      };
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => resolve(null);
      r.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

function done(tx: IDBTransaction): Promise<boolean> {
  return new Promise((res) => {
    tx.oncomplete = () => res(true);
    tx.onerror = () => res(false);
    tx.onabort = () => res(false);
  });
}

function req<T>(r: IDBRequest<T>): Promise<T | undefined> {
  return new Promise((res) => {
    r.onsuccess = () => res(r.result);
    r.onerror = () => res(undefined);
  });
}

/** Save one chunk and refresh the session's meta (duration, mime). */
export async function backupChunk(meta: RecSessionMeta, seq: number, blob: Blob): Promise<boolean> {
  try {
    // Stored as ArrayBuffer: structured clone of Blobs is not reliable everywhere (Safari, test environments).
    const data = await blob.arrayBuffer();
    const db = await open();
    if (!db) return false;
    const tx = db.transaction(["sessions", "chunks"], "readwrite");
    tx.objectStore("sessions").put({ ...meta, updatedAt: Date.now() });
    tx.objectStore("chunks").put({ sid: meta.sid, seq, data });
    const ok = await done(tx);
    db.close();
    return ok;
  } catch {
    return false;
  }
}

/** The newest unfinished recording, chunks joined in order (webm/ogg chunks concatenate into a playable file). */
export async function findUnfinished(): Promise<RecoveredRecording | null> {
  try {
    const db = await open();
    if (!db) return null;
    const tx = db.transaction(["sessions", "chunks"], "readonly");
    const sessions = ((await req(tx.objectStore("sessions").getAll())) as RecSessionMeta[] | undefined) ?? [];
    const chunks = ((await req(tx.objectStore("chunks").getAll())) as { sid: string; seq: number; data: ArrayBuffer }[] | undefined) ?? [];
    db.close();
    const meta = sessions.sort((a, b) => b.updatedAt - a.updatedAt)[0];
    if (!meta) return null;
    const parts = chunks.filter((c) => c.sid === meta.sid).sort((a, b) => a.seq - b.seq).map((c) => c.data);
    if (!parts.length) return null;
    return { meta, blob: new Blob(parts, { type: meta.mime.split(";")[0] }) };
  } catch {
    return null;
  }
}

export async function clearSession(sid: string): Promise<void> {
  try {
    const db = await open();
    if (!db) return;
    const tx = db.transaction(["sessions", "chunks"], "readwrite");
    tx.objectStore("sessions").delete(sid);
    tx.objectStore("chunks").delete(IDBKeyRange.bound([sid, -Infinity], [sid, Infinity]));
    await done(tx);
    db.close();
  } catch {
    /* backup is best effort */
  }
}

export const newSessionId = () => `rec-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import type { Segment } from "../api/types";
import { fmtChip, fmtClock } from "../lib/format";
import { Icon } from "./Icons";

const RATES = [1, 1.25, 1.5, 2, 0.75];

export interface PlayerState {
  time: number;
  playing: boolean;
  duration: number;
}

/** Owns the <audio> element state; the segment list and the player bar both read from it. */
export function useAudio(ref: RefObject<HTMLAudioElement | null>, fallbackDuration: number) {
  const [st, setSt] = useState<PlayerState>({ time: 0, playing: false, duration: fallbackDuration });
  useEffect(() => {
    const a = ref.current;
    if (!a) return;
    const upd = () =>
      setSt({ time: a.currentTime, playing: !a.paused && !a.ended, duration: isFinite(a.duration) && a.duration > 0 ? a.duration : fallbackDuration });
    const evs = ["timeupdate", "play", "pause", "ended", "loadedmetadata", "durationchange", "seeked"];
    evs.forEach((e) => a.addEventListener(e, upd));
    upd();
    return () => evs.forEach((e) => a.removeEventListener(e, upd));
  }, [ref, fallbackDuration]);
  const seek = useCallback(
    (t: number, play = true) => {
      const a = ref.current;
      if (!a) return;
      a.currentTime = Math.max(0, t);
      setSt((s) => ({ ...s, time: a.currentTime }));
      if (play) a.play().catch(() => {});
    },
    [ref],
  );
  return { ...st, seek };
}

export function AudioPlayerBar({
  audioRef,
  time,
  playing,
  duration,
  segments,
  seek,
}: {
  audioRef: RefObject<HTMLAudioElement | null>;
  time: number;
  playing: boolean;
  duration: number;
  segments: Segment[];
  seek: (t: number, play?: boolean) => void;
}) {
  const [rate, setRate] = useState(1);
  const track = useRef<HTMLDivElement>(null);
  const pct = duration > 0 ? Math.min(100, (time / duration) * 100) : 0;

  const fromPointer = (clientX: number) => {
    const r = track.current!.getBoundingClientRect();
    return Math.max(0, Math.min(1, (clientX - r.left) / r.width)) * duration;
  };

  return (
    <div className="player">
      <button
        type="button"
        className="play"
        aria-label={playing ? "Pause" : "Play"}
        onClick={() => {
          const a = audioRef.current;
          if (!a) return;
          if (a.paused) a.play().catch(() => {});
          else a.pause();
        }}
      >
        <Icon name={playing ? "pause" : "play"} size={13} />
      </button>
      <span className="ptime">{fmtClock(time)}</span>
      <div
        ref={track}
        className="scrub"
        role="slider"
        tabIndex={0}
        aria-label="Seek"
        aria-valuemin={0}
        aria-valuemax={Math.round(duration)}
        aria-valuenow={Math.round(time)}
        aria-valuetext={`${fmtClock(time)} of ${fmtClock(duration)}`}
        onPointerDown={(e) => {
          (e.target as Element).setPointerCapture?.(e.pointerId);
          seek(fromPointer(e.clientX), false);
        }}
        onPointerMove={(e) => {
          if (e.buttons === 1) seek(fromPointer(e.clientX), false);
        }}
        onKeyDown={(e) => {
          const step = e.shiftKey ? 15 : 5;
          if (e.key === "ArrowRight" || e.key === "ArrowUp") seek(Math.min(duration, time + step), false);
          else if (e.key === "ArrowLeft" || e.key === "ArrowDown") seek(time - step, false);
          else if (e.key === "Home") seek(0, false);
          else if (e.key === "End") seek(duration, false);
          else return;
          e.preventDefault();
        }}
      >
        <div className="tr" />
        <div className="fill" style={{ width: `${pct}%` }} />
        {duration > 0 &&
          segments.length <= 120 &&
          segments
            .slice(1)
            .filter((s) => s.start < duration)
            .map((s) => <div key={s.idx} className="tick" style={{ left: `${(s.start / duration) * 100}%` }} title={fmtChip(s.start)} />)}
        <div className="th" style={{ left: `${pct}%` }} />
      </div>
      <span className="ptime">{fmtClock(duration)}</span>
      <button
        type="button"
        className="speed"
        aria-label={`Playback speed ${rate}×`}
        onClick={() => {
          const n = RATES[(RATES.indexOf(rate) + 1) % RATES.length];
          setRate(n);
          if (audioRef.current) audioRef.current.playbackRate = n;
        }}
      >
        {rate}×
      </button>
    </div>
  );
}


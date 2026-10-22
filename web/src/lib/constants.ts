// Fallbacks only: shown until /api/health answers. Real values always come from the API.
export const FALLBACK = {
  device: "M5 Max",
  runtime: "metal · mlx",
  model: "large-v3-turbo",
  dtype: "fp16",
  decoding: "greedy decode · anti-loop on",
  maxUploadMb: 5120,
};

/** Public base URL of the app (the dev server proxies, but scripts should target the app itself). */
export const API_BASE = import.meta.env.DEV ? "http://localhost:9000" : window.location.origin;

export const ACCEPT_AUDIO = ".ogg,.oga,.opus,.aac,.wav,.m4a,.mp3,.flac,.webm,.mp4,.m4v,.mov,.mkv,audio/*,video/mp4,video/webm,video/quicktime,video/x-matroska";
export const FORMATS_LABEL = "OGG · WAV · M4A · MP3 · FLAC · WEBM · MP4 · MOV · MKV";
export const ACCEPT_RE = /\.(ogg|oga|opus|aac|wav|m4a|mp3|flac|webm|mp4|m4v|mov|mkv)$/i;

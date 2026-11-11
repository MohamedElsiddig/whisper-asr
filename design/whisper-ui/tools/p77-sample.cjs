/**
 * #77 Remote server for Whisper Dictate — [sample] data for the console captures. Invented for the review: key names,
 * prefixes, counts, the device name "Studio Mac", the fingerprint and the addresses are placeholders
 * (gpu-laptop.local, 192.168.1.50). Nothing comes from the owner's machines.
 */
const MIN = 60_000;
const at = (now, m) => new Date(now - m * MIN).toISOString();

/** GET /api/keys — today's shape (docs/API-CONTRACT.md "API keys per client") + the proposed `paired` marker (77-2). */
function keys(now = Date.now(), { paired = true } = {}) {
  const K = (o) => ({ scopes: ["v1"], created_at: at(now, 60 * 24 * 6), last_used_at: null, revoked_at: null, legacy: false, uses_24h: 0, uses_7d: 0, ...o });
  const list = [
    K({ id: "k1", name: "Home Assistant", prefix: "wak_h7q2m4xp", last_used_at: at(now, 3), uses_24h: 41, uses_7d: 312 }),
    K({ id: "k2", name: "Hermes", prefix: "wak_r8t1v6cn", scopes: ["v1", "mcp"], last_used_at: at(now, 55), uses_24h: 6, uses_7d: 48 }),
    K({ id: "k4", name: "laptop script", prefix: "wak_b2n5w9de", revoked_at: at(now, 60 * 24 * 2), last_used_at: at(now, 60 * 24 * 3), uses_7d: 4 }),
  ];
  if (paired) {
    list.splice(1, 0, K({ id: "k3", name: "Whisper Dictate — Studio Mac", prefix: "wak_k3x9p2ra", created_at: at(now, 60 * 26), last_used_at: at(now, 2), uses_24h: 18, uses_7d: 18,
      paired: { device: "Studio Mac", client: "mac/0.2.0" } }));
    list.splice(3, 0, K({ id: "k5", name: "Whisper Dictate — Office Mac mini", prefix: "wak_p4d8z1qs", created_at: at(now, 60 * 24 * 4), last_used_at: at(now, 60 * 24 + 40), uses_24h: 0, uses_7d: 37,
      paired: { device: "Office Mac mini", client: "mac/0.2.0" } }));
  }
  return { keys: list, require: { v1: { on: true, source: "setting" }, mcp: { on: true, source: "setting" } }, scopes: ["v1", "mcp", "lm_proxy"], limits: { max_keys: 20, max_name: 64 } };
}

/** POST /api/dictate/pairings (proposed, plan §3) — what the code card shows. */
const PAIRING = {
  id: "pr_sample", code: "KXPT-7M3Q", expires_in_s: 600, app_url: "https://gpu-laptop.local:8443", plain_http: false,
  tls: { spki_sha256: "sha256/[sample]", short: "AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B" },
};

/** The console's own TLS fingerprint (proposed /tls-public read; 77-5). */
const TLS = { url: "https://gpu-laptop.local:8443", short: "AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B", issued: "10 Nov 2026", expires: "10 Nov 2028", names: "gpu-laptop.local · 192.168.1.50" };

module.exports = { keys, PAIRING, TLS };

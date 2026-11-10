/**
 * #73: [sample] Tone per app answers in the contract's shape (docs/API-CONTRACT.md "P8.1 — Tone per app").
 * Every app, count and rule is invented — nothing comes from the owner's machine.
 */
import type { ToneAnswer, ToneSettings } from "../api/types";

export const BUILTIN: ToneAnswer["builtin"] = {
  apps: [
    { id: "com.apple.mail", name: "Mail", category: "email", platform: "mac", prefix: false },
    { id: "com.microsoft.Outlook", name: "Outlook", category: "email", platform: "mac", prefix: false },
    { id: "org.kde.kmail2", name: "KMail", category: "email", platform: "linux", prefix: false },
    { id: "com.tinyspeck.slackmacgap", name: "Slack", category: "chat", platform: "mac", prefix: false },
    { id: "com.apple.MobileSMS", name: "Messages", category: "chat", platform: "mac", prefix: false },
    { id: "com.apple.Terminal", name: "Terminal", category: "code", platform: "mac", prefix: false },
    { id: "com.jetbrains.", name: "JetBrains IDEs", category: "code", platform: "mac", prefix: true },
    { id: "org.kde.konsole", name: "Konsole", category: "code", platform: "linux", prefix: false },
    { id: "com.apple.Safari", name: "Safari", category: "browser", platform: "mac", prefix: false },
    { id: "com.google.Chrome", name: "Chrome", category: "browser", platform: "mac", prefix: false },
  ],
  sites: [
    { key: "gmail", name: "Gmail", category: "email" },
    { key: "outlook", name: "Outlook", category: "email" },
    { key: "slack", name: "Slack", category: "chat" },
    { key: "whatsapp", name: "WhatsApp", category: "chat" },
  ],
};

export const DEFAULTS: ToneSettings = { default: "light", categories: { email: "formal", chat: "casual", code: "plain", browser: "default" }, rules: [] };

export const RULES: ToneSettings = {
  ...DEFAULTS,
  rules: [
    { match: "com.apple.Notes", name: "Notes", tone: "standard" },
    { match: "com.1password.1password", name: "1Password", tone: "off" },
    { match: "site:whatsapp", name: null, tone: "light" },
  ],
};

export const SEEN: ToneAnswer["seen"] = [
  { app_id: "com.tinyspeck.slackmacgap", name: "Slack", site: null, count: 17, last_at: "2026-11-10T09:00:00.000Z" },
  { app_id: "com.apple.mail", name: "Mail", site: null, count: 23, last_at: "2026-11-10T08:00:00.000Z" },
  { app_id: "com.apple.Notes", name: "Notes", site: null, count: 9, last_at: "2026-11-09T08:00:00.000Z" },
  { app_id: "com.google.Chrome", name: "Google Chrome", site: "gmail", count: 6, last_at: "2026-11-08T08:00:00.000Z" },
  { app_id: "com.apple.iWork.Pages", name: "Pages", site: null, count: 2, last_at: "2026-11-01T08:00:00.000Z" },
];

export const answer = (settings: ToneSettings = RULES, seen: ToneAnswer["seen"] = SEEN): ToneAnswer => ({
  settings: JSON.parse(JSON.stringify(settings)) as ToneSettings,
  builtin: BUILTIN,
  seen,
});

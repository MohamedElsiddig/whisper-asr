import { useEffect, useRef, useState } from "react";
import { useStore } from "../api/store";
import { ProvidersCard } from "../components/ProvidersCard";
import { PromptsCard } from "../components/PromptsCard";
import { PanelActive } from "../api/changes";
import { SectionTabs, type SectionTab } from "../components/SectionTabs";
import { WorkersCard } from "../components/Workers";
import { ModelsCard, SetupBanner } from "../components/Models";
import { VoicesCard } from "../components/VoiceModels";
import { ThisMachineCard } from "../components/ThisMachine";
import { DictationCard } from "../components/DictationCard";
import { AssistantCard } from "../components/AssistantCard";
import { VocabularyCard } from "../components/Vocabulary";
import { TextModelCard } from "../components/TextModel";
import { TonePerAppCard } from "../components/TonePerApp";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { ApiKeysCard } from "../components/ApiKeys";
import { CalendarsCard } from "../components/Calendars";
import { ConnectorsCard } from "../components/ConnectorsCard";
import { AccessPasswordCard, NotesCard, RetentionCard, TranscriptionDefaultsCard } from "../components/StorageCards";
import { SectionLayout, SystemSectionPicker, TileReportProvider, useTileReport, useTileReports, visibleSections, type SectionSpec } from "../components/SystemLayout";
import { shownWorkers } from "../lib/models";
import { isSystemTab, type SystemTab } from "../lib/router";
import { scrollPageTop } from "../lib/scroll";
import { firstSection, parseSystemQuery, setSystemCrumb, systemUrl, tabLabel, tabOfSection, type SystemLoc, type SystemSectionId } from "../lib/systemSections";

/**
 * Where the page opens (#71 rulings · 1): `?tab=` / `?sec=` / the aliases (`workers`, `docs`, `models`, the legacy
 * `?providers`) → the route's `tab` → Machines & models · This machine. Nothing is remembered between visits
 * (owner, 29 Oct 2026: a plain `#/system` always opens the first tab; a stale `localStorage["system.tab"]` is ignored).
 */
function initialLoc(tab: SystemTab | undefined, hash = window.location.hash): SystemLoc {
  const q = parseSystemQuery(hash.includes("?") ? hash.slice(hash.indexOf("?") + 1) : "");
  const t = q.tab ?? (isSystemTab(tab) ? tab : "machine");
  return { tab: t, sec: q.sec ?? firstSection(t) };
}

/** Rewrite the hash through the History API so the router (and the page) is not re-rendered. */
function writeSystemUrl(href: string) {
  if (window.location.hash === href) return;
  try {
    history.replaceState(history.state, "", href);
  } catch {
    /* file:// */
  }
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/**
 * #71 S2: the tile summaries the page can give from data it already has. Phase 2 moves each one into its card
 * (`useTileReport` there) and deletes the line here. Renders nothing; only a changed summary re-renders the tiles.
 */
function SystemTileDefaults() {
  const providers = useStore((s) => s.providers);
  const providersError = useStore((s) => s.providersError);

  const keyed = providers?.filter((p) => p.has_key).length ?? 0;
  useTileReport(
    "documents",
    providers == null
      ? providersError
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true }
      : { tone: keyed ? "ok" : "off", word: keyed ? `${keyed} key${keyed === 1 ? "" : "s"}` : "No keys", value: plural(providers.length, "provider") },
  );

  return null;
}

export function SystemPage({ tab }: { tab?: SystemTab }) {
  return (
    <TileReportProvider>
      <SystemBody tab={tab} />
    </TileReportProvider>
  );
}

function SystemBody({ tab }: { tab?: SystemTab }) {
  // Change 27a: with the host helper online, the This machine card offers setup itself (no terminal banner).
  const helperOnline = useStore((s) => !!s.host?.helper.online);
  // Count chip: the worker rows the Workers card actually lists (`shownWorkers` is that card's own filter).
  const workerCount = useStore((s) => shownWorkers(s.workers, s.host?.platform === "linux").length);
  const platform = useStore((s) => s.host?.platform);
  // Dictation exists only on a known Mac/Linux host: until the host answers, a `?tab=dictation` link is kept as is.
  const hostPending = useStore((s) => s.hostStatus === "loading");
  // Change 33: the Dictionary tab's chip counts every saved vocabulary term (the card reports its own list).
  const [vocabCount, setVocabCount] = useState(0);
  const [loc, setLoc] = useState<SystemLoc>(() => initialLoc(tab));
  // Bumped by every hashchange, so the URL is made canonical again even when the location did not move.
  const [hashRev, setHashRev] = useState(0);
  // #71 S2: the LM Studio proxy card is rendered by the Home Assistant card (shared state) and portalled here.
  const [proxySlot, setProxySlot] = useState<HTMLDivElement | null>(null);
  const reports = useTileReports();
  const tileScroll = useRef(false);

  const panels: Record<SystemTab, SectionSpec[]> = {
    machine: [
      // #71 S2 (temporary until 71-4): Containers sits under This machine; phase 2 folds it into one App line.
      // #71-4: the Containers card is one App line at the foot of This machine.
      { id: "this-machine", content: <ThisMachineCard /> },
      // P8 · S4 (change 42i) + G2-S2 (#55e): one-click dictation setup on Linux and macOS (nothing elsewhere)
      { id: "dictation", content: <DictationCard />, hidden: platform !== "darwin" && platform !== "linux" },
      // #75-3 A: the assistant key's settings — shown on every host (Linux and the Mac app both use them)
      { id: "assistant", content: <AssistantCard /> },
      // Design change 11: which machine transcribes; the worker's details stay a card until 71-5.
      // #71-5: one Workers section; the default worker's details open inside its row (Details ▾).
      { id: "workers", content: <WorkersCard /> },
      // #71-5: Models and Voices are their own sections and tiles.
      { id: "models", content: <ModelsCard /> },
      { id: "voices", content: <VoicesCard /> },
    ],
    dictionary: [{ id: "dictionary", content: <VocabularyCard onCount={setVocabCount} /> }],
    text: [
      // Change 37: the Text model card; #71-9 folds the old Clean up card into its footer line.
      { id: "text-model", content: <TextModelCard /> },
      // #73-1 A (owner, 10 Nov): the dictation clean-up's tone per app, beside the model it steers.
      { id: "tone-per-app", content: <TonePerAppCard /> },
      { id: "documents", content: <ProvidersCard /> },
      { id: "prompts", content: <PromptsCard /> },
    ],
    storage: [
      // #71-8: four tiles (#79-12: five with Notes), one job and one button each (every card reports its own tile).
      { id: "retention", content: <RetentionCard /> },
      { id: "transcription", content: <TranscriptionDefaultsCard /> },
      { id: "notes", content: <NotesCard /> },
      { id: "access", content: <AccessPasswordCard /> },
      { id: "api-keys", content: <ApiKeysCard /> },
    ],
    connections: [
      // #56 + #60: Home Assistant (Wyoming); #56n/#64: its LM Studio proxy card is portalled into its own section.
      { id: "home-assistant", content: <HomeAssistantCard active={loc.tab === "connections"} proxySlot={proxySlot} /> },
      { id: "lm-proxy", content: null, slotRef: setProxySlot },
      // #92-1: send a note to Slack, GitHub or Linear (only from its Send dialog).
      { id: "connectors", content: <ConnectorsCard /> },
      // P5 #80-8: calendar links (ICS) for meeting titles and attendees.
      { id: "calendars", content: <CalendarsCard /> },
    ],
  };

  // What is shown: the asked-for section when it is on this machine, else the tab's first visible one.
  const visible = visibleSections(panels[loc.tab], reports);
  // A deep link to Dictation waits for the host (no fallback to This machine, no URL rewrite, no flicker); once the
  // platform is known the section is either shown or, on another platform, falls back as usual.
  const waitHost = hostPending && loc.sec === "dictation";
  const cur: SystemLoc = visible.includes(loc.sec) || waitHost ? loc : { tab: loc.tab, sec: visible[0] ?? firstSection(loc.tab) };

  // replaceState (not location.hash) keeps the router asleep; the top bar's crumb follows the open section.
  useEffect(() => {
    writeSystemUrl(systemUrl(cur));
    setSystemCrumb(cur);
  }, [cur.tab, cur.sec, hashRev]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => setSystemCrumb(null), []);

  // A System link followed while the page is open (a pasted `?tab=`, a legacy `?providers`, the sidebar's bare
  // `#/system`) changes only the hash. Our own moves use replaceState and fire no event, so this never fights them.
  useEffect(() => {
    const onHash = () => {
      const hash = window.location.hash;
      if (!hash.startsWith("#/system")) return;
      setLoc(initialLoc(undefined, hash));
      setHashRev((n) => n + 1);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Ruling 2: a tile click scrolls to the top only when the detail pane's top is above the visible area.
  useEffect(() => {
    if (!tileScroll.current) return;
    tileScroll.current = false;
    const pane = document.querySelector(`#stpanel-${cur.tab} .sysd-main`);
    if (!pane) return;
    const floor = Math.max(0, document.querySelector(".stbar")?.getBoundingClientRect().bottom ?? 0);
    if (pane.getBoundingClientRect().top < floor) scrollPageTop();
  }, [cur.tab, cur.sec]);

  // Owner request (29 Oct 2026): every tab click lands at the top of the page and opens the tab's first section.
  const selectTab = (id: SystemTab) => {
    scrollPageTop();
    setLoc({ tab: id, sec: firstSection(id) });
  };
  const selectSection = (sec: SystemSectionId) => {
    tileScroll.current = true;
    setLoc({ tab: tabOfSection(sec), sec });
  };

  // #56m option A (approved 2026-10-29): five tabs.
  const TABS: SystemTab[] = ["machine", "dictionary", "text", "storage", "connections"];
  const counts: Partial<Record<SystemTab, number>> = { machine: workerCount, dictionary: vocabCount };
  const tabs: SectionTab<SystemTab>[] = TABS.map((id) => ({ id, label: tabLabel(id), count: counts[id] }));

  return (
    <main className="page" id="p-system">
      {!helperOnline && <SetupBanner />}
      <SystemTileDefaults />
      <SectionTabs tabs={tabs} value={cur.tab} onChange={selectTab} label="System sections">
        {/* #71-10: on a phone the strip (kept in the DOM for the panels' aria-labelledby) gives way to one picker. */}
        <SystemSectionPicker tabs={tabs} value={cur.tab} onChange={selectTab} />
      </SectionTabs>
      {TABS.map((id) => (
        <div className="stpanel" role="tabpanel" id={`stpanel-${id}`} aria-labelledby={`sttab-${id}`} tabIndex={0} hidden={cur.tab !== id} key={id}>
          <PanelActive.Provider value={cur.tab === id}>
            <SectionLayout
              tab={id}
              sections={panels[id]}
              value={cur.tab === id ? cur.sec : (visibleSections(panels[id], reports)[0] ?? firstSection(id))}
              onSelect={selectSection}
            />
          </PanelActive.Provider>
        </div>
      ))}
    </main>
  );
}

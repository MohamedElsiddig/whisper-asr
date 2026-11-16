import { useEffect } from "react";
import { start } from "./api/store";
import { IconSprite } from "./components/Icons";
import { Layout, TITLES } from "./components/Shell";
import { ApiDocsPage } from "./pages/ApiDocs";
import { DictationPage } from "./pages/Dictation";
import { HistoryPage } from "./pages/History";
import { JobPage } from "./pages/Job";
import { NotePage, NotesPage } from "./pages/Notes";
import { PeoplePage } from "./pages/People";
import { SystemPage } from "./pages/System";
import { TranscribePage } from "./pages/Transcribe";
import { legacyRedirect, useRoute } from "./lib/router";
import { useTheme } from "./lib/theme";
import { RecorderProvider } from "./lib/RecorderContext";

export function App() {
  const route = useRoute();
  const [theme, toggle] = useTheme();
  useEffect(() => start(), []);
  useEffect(() => {
    document.title = `${TITLES[route.page][0]} · Whisper ASR`;
  }, [route.page]);
  /**
   * Change 52a/52b/52c: the retired hashes keep working. The router already parses them as their new page, so
   * this only tidies the address bar (`replaceState` — no extra Back step, so the browser's Back leaves the app
   * as it did before).
   */
  useEffect(() => {
    const to = legacyRedirect(location.hash);
    if (to && to !== location.hash) history.replaceState(null, "", to);
  }, [route]);
  return (
    // P3.4: the recorder lives above the router, so switching pages never stops a recording.
    <RecorderProvider>
      <IconSprite />
      {/* P9 79-2 A: a recording opened from Notes (`&from=notes`) lights Notes; from History it lights History. */}
      <Layout page={route.page === "job" && route.fromNotes ? "note" : route.page} theme={theme} onToggleTheme={toggle}>
        {route.page === "transcribe" && <TranscribePage />}
        {route.page === "history" && <HistoryPage />}
        {route.page === "notes" && <NotesPage folder={route.folder} sel={route.sel} />}
        {route.page === "note" && route.noteId && <NotePage key={route.noteId} id={route.noteId} tab={route.jobTab} />}
        {route.page === "dictation" && <DictationPage />}
        {route.page === "people" && <PeoplePage />}
        {route.page === "job" && route.jobId && <JobPage key={route.jobId} jobId={route.jobId} tab={route.jobTab ?? "transcript"} at={route.t} fromNotes={route.fromNotes} />}
        {route.page === "system" && <SystemPage tab={route.tab} />}
        {route.page === "api" && <ApiDocsPage />}
      </Layout>
    </RecorderProvider>
  );
}

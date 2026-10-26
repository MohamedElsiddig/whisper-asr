import { useEffect } from "react";
import { start } from "./api/store";
import { IconSprite } from "./components/Icons";
import { Layout, TITLES } from "./components/Shell";
import { ApiDocsPage } from "./pages/ApiDocs";
import { HistoryPage } from "./pages/History";
import { SearchPage } from "./pages/Search";
import { SystemPage } from "./pages/System";
import { TranscribePage } from "./pages/Transcribe";
import { ComparePage } from "./pages/Compare";
import { CleanupPage } from "./pages/CleanupPage";
import { useRoute } from "./lib/router";
import { useTheme } from "./lib/theme";
import { RecorderProvider } from "./lib/RecorderContext";

export function App() {
  const route = useRoute();
  const [theme, toggle] = useTheme();
  useEffect(() => start(), []);
  useEffect(() => {
    document.title = `${TITLES[route.page][0]} · Whisper ASR`;
  }, [route.page]);
  return (
    // P3.4: the recorder lives above the router, so switching pages never stops a recording.
    <RecorderProvider>
      <IconSprite />
      <Layout page={route.page} theme={theme} onToggleTheme={toggle}>
        {route.page === "transcribe" && <TranscribePage jobId={route.jobId} at={route.t} />}
        {route.page === "history" && <HistoryPage />}
        {route.page === "search" && <SearchPage />}
        {route.page === "system" && <SystemPage tab={route.tab} />}
        {route.page === "api" && <ApiDocsPage />}
        {route.page === "compare" && route.jobId && <ComparePage jobId={route.jobId} />}
        {route.page === "cleanup" && route.jobId && <CleanupPage key={route.jobId} jobId={route.jobId} />}
      </Layout>
    </RecorderProvider>
  );
}

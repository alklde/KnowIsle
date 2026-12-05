import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { LoadingScreen } from "./components/Spinner";
import { AppShell } from "./components/AppShell";
import { LoginPage } from "./pages/LoginPage";
import { WorkspacesPage } from "./pages/WorkspacesPage";
import { WorkspacePage } from "./pages/WorkspacePage";
import { GlobalSettingsPage } from "./pages/GlobalSettingsPage";
import { McpPage } from "./pages/McpPage";
import { ApiKeysPage } from "./pages/ApiKeysPage";
import { AdminPage } from "./pages/AdminPage";
import { useAuth } from "./stores/auth";

function Protected({ children }: { children: React.ReactNode }) {
  const user = useAuth((s) => s.user);
  const loading = useAuth((s) => s.loading);
  const location = useLocation();
  if (loading) return <LoadingScreen text="正在验证登录状态..." />;
  if (!user) return <Navigate to="/login" state={{ from: location }} replace />;
  return <>{children}</>;
}

export default function App() {
  const init = useAuth((s) => s.init);
  useEffect(() => {
    void init();
  }, [init]);

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        path="/"
        element={
          <Protected>
            <AppShell />
          </Protected>
        }
      >
        <Route index element={<WorkspacesPage />} />
        <Route path="workspaces/:workspaceId" element={<WorkspacePage />} />
        <Route path="settings" element={<GlobalSettingsPage />} />
        <Route path="api-keys" element={<ApiKeysPage />} />
        <Route path="mcp" element={<McpPage />} />
        <Route path="admin" element={<AdminPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

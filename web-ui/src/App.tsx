import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { RequireAuth } from "./components/RequireAuth";
import { AboutPage, NotFoundPage } from "./pages/AboutPage";
import { LoginPage, RegisterPage } from "./pages/AuthPages";
import { CompanyPage } from "./pages/CompanyPage";
import { PerformancePage } from "./pages/PerformancePage";
import { PortfolioPage } from "./pages/PortfolioPage";
import { RankingsPage } from "./pages/RankingsPage";
import { SectorPage, SectorsPage } from "./pages/SectorPages";

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<Navigate to="/rankings" replace />} />
        <Route path="/rankings" element={<RankingsPage />} />
        <Route path="/companies/:instrumentId" element={<CompanyPage />} />
        <Route path="/sectors" element={<SectorsPage />} />
        <Route path="/sectors/:sector" element={<SectorPage />} />
        <Route path="/performance" element={<PerformancePage />} />
        <Route path="/holdings" element={<PortfolioPage />} />
        <Route path="/about" element={<AboutPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

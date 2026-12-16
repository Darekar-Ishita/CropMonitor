import { useEffect, useState } from 'react'
import { BrowserRouter, NavLink, Route, Routes } from 'react-router-dom'
import { LayoutDashboard, Map, Sprout, ChartNoAxesCombined, History, Settings, Menu, Bell } from 'lucide-react'
import { appConfig } from './config'
import FarmsPage from './pages/FarmsPage'
import SettingsPage from './pages/SettingsPage'
import ImageryPage from './pages/ImageryPage'

type DashboardSummary = {
  farm_count: number
  total_area_hectares: number
  analyzed_area_hectares: number
  latest_observation: string | null
  stress_zone_count: number
  recent_analyses: Array<{
    id: string
    farm_name: string
    status: string
    analysis_date: string
    acquisition_date: string | null
    ndvi_mean: number | null
    preview_url: string | null
  }>
}

function generatedImageUrl(path: string): string {
  return path.startsWith('http') ? path : `${appConfig.apiBaseUrl}${path}`
}

function Dashboard() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    async function loadDashboard() {
      try {
        const farmsResponse = await fetch(`${appConfig.apiBaseUrl}/api/farms`)
        if (!farmsResponse.ok) throw new Error(`Farm API returned ${farmsResponse.status}`)
        const response = await fetch(`${appConfig.apiBaseUrl}/api/dashboard`)
        if (!response.ok) throw new Error(`Dashboard API returned ${response.status}`)
        const result = await response.json() as DashboardSummary
        if (active) setSummary(result)
      } catch {
        if (active) setError('Dashboard data is unavailable. Check that the backend is running.')
      }
    }
    void loadDashboard()
    return () => { active = false }
  }, [])

  return (
    <section className="dashboard">
      <div className="hero">
        <div>
          <p className="eyebrow">Crop monitoring</p>
          <h1>Field overview</h1>
          <p>Add a farm and an available satellite observation to begin an analysis.</p>
        </div>
      </div>
      <div className="metric-grid">
        <article className="metric-card"><span>Saved farms</span><strong>{summary?.farm_count ?? '—'}</strong></article>
        <article className="metric-card"><span>Area analyzed</span><strong>{summary ? `${summary.analyzed_area_hectares.toFixed(2)} ha` : '—'}</strong></article>
        <article className="metric-card"><span>Latest observation</span><strong>{summary?.latest_observation ?? 'None'}</strong></article>
        <article className="metric-card"><span>Stress zones</span><strong>{summary?.stress_zone_count ?? '—'}</strong></article>
      </div>
      {error && <div className="form-message error imagery-message">{error}</div>}
      <div className="dashboard-grid">
        <article className="panel map-panel">
          <h2>Farm monitoring</h2>
          <div className="dashboard-farm-summary">
            <strong>{summary?.total_area_hectares.toFixed(2) ?? '—'} ha registered</strong>
            <span>{summary?.analyzed_area_hectares.toFixed(2) ?? '—'} ha have completed real satellite analysis.</span>
            <span>Vegetation metrics are computed from Sentinel-2 L2A imagery when an analysis is run.</span>
          </div>
        </article>
        <article className="panel">
          <h2>Recent analyses</h2>
          {!summary?.recent_analyses.length ? <div className="empty-state compact">
            <strong>No analysis records</strong>
            <span>Select an Earth Search scene in Imagery and run NDVI analysis to create a real record.</span>
          </div> : <div className="dashboard-analysis-list">
            {summary.recent_analyses.map((analysis) => (
              <div className="dashboard-analysis-row" key={analysis.id}>
                {analysis.preview_url && <img src={generatedImageUrl(analysis.preview_url)} alt={`NDVI preview for ${analysis.farm_name}`} />}
                <div>
                  <strong>{analysis.farm_name}</strong>
                  <span>{analysis.acquisition_date ?? analysis.analysis_date.slice(0, 10)} · {analysis.status}</span>
                  <span>Mean NDVI: {analysis.ndvi_mean == null ? 'unavailable' : analysis.ndvi_mean.toFixed(3)}</span>
                </div>
              </div>
            ))}
          </div>}
        </article>
      </div>
    </section>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <div className="app-shell">
        <aside className="sidebar">
          <div className="brand"><span className="brand-mark"><Sprout size={20} /></span><span>{appConfig.brandName}</span></div>
          <nav>
            <NavLink to="/" end><LayoutDashboard size={18} />Dashboard</NavLink>
            <NavLink to="/farms"><Map size={18} />Farms</NavLink>
            <NavLink to="/imagery"><Sprout size={18} />Imagery</NavLink>
            <NavLink to="/analysis"><ChartNoAxesCombined size={18} />Analysis</NavLink>
            <NavLink to="/history"><History size={18} />History</NavLink>
            <NavLink to="/settings"><Settings size={18} />Settings</NavLink>
          </nav>
        </aside>
        <main>
          <header className="topbar">
            <button className="mobile-menu" type="button" aria-label="Open navigation"><Menu size={20} /></button>
            <div className="provider-status">
              <span className="status-dot" />
              <span>{appConfig.primaryProvider}</span>
            </div>
            <button className="icon-button" type="button" aria-label="Notifications"><Bell size={18} /></button>
          </header>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/farms" element={<FarmsPage />} />
            <Route path="/imagery" element={<ImageryPage />} />
            <Route path="/analysis" element={<ImageryPage mode="analysis" />} />
            <Route path="/history" element={<ImageryPage mode="history" />} />
            <Route path="/settings" element={<SettingsPage />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  )
}

import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts'
import { Upload, Cpu, Layers, AlertCircle, GitCompare, Loader2 } from 'lucide-react'
import { appConfig } from '../config'
import { attachSatelliteBasemap } from '../utils/leafletBasemaps'

type IndexEntry = {
  statistics: {
    valid_pixel_count: number
    mean: number | null
    median: number | null
    minimum: number | null
    maximum: number | null
    standard_deviation: number | null
  }
  formula: string
  bands_used: Array<{ name: string; wavelength_nm?: number | null }>
  output_path: string
  preview_url: string | null
}

type OverlayEntry = {
  label: string
  url: string
  bounds: [[number, number], [number, number]] | null
}

export type HyperspectralProcessResult = {
  run_id: string
  filename?: string
  model_name: string
  model_version: string
  raster_metadata: {
    width: number
    height: number
    band_count: number
    crs: string | null
    resolution: number[]
    wgs84_bounds: [[number, number], [number, number]] | null
  }
  valid_pixel_count: number
  principal_component_count: number
  explained_variance_ratio: number[]
  cluster_count: number
  cluster_counts: Record<string, number>
  anomaly_pixel_count: number
  anomaly_percentage: number
  indices: Record<string, IndexEntry>
  skipped_indices: Array<{ index: string; reason: string }>
  spectral_profile: Array<{
    band: string
    wavelength_nm: number | null
    mean: number
    median: number
    p25: number
    p75: number
    healthy_canopy_mean?: number
    low_vigor_mean?: number
  }>
  overlays: Record<string, OverlayEntry>
  stress_zones: {
    type: 'FeatureCollection'
    features: Array<GeoJSON.Feature>
    area_by_severity_hectares: Record<string, number>
  } | null
  indicators: Array<{ indicator: string; severity: string; detail: string }>
  limitations: string[]
}

type Props = {
  activeGeometry: GeoJSON.Polygon | null
}

function assetUrl(path: string): string {
  return path.startsWith('http') ? path : `${appConfig.apiBaseUrl}${path}`
}

export default function HyperspectralStudio({ activeGeometry }: Props) {
  const [uploadedTif, setUploadedTif] = useState<File | null>(null)
  const [uploadedHdr, setUploadedHdr] = useState<File | null>(null)
  const [clipToFarm, setClipToFarm] = useState(true)
  const [pcCount, setPcCount] = useState(3)
  const [clusterCount, setClusterCount] = useState(4)
  const [contamination, setContamination] = useState(0.05)

  const [processing, setProcessing] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<HyperspectralProcessResult | null>(null)
  const [runHistory, setRunHistory] = useState<HyperspectralProcessResult[]>([])
  const [activeOverlayKey, setActiveOverlayKey] = useState<string>('ndvi')
  const [showStressZones, setShowStressZones] = useState(true)

  const [compareEarlierId, setCompareEarlierId] = useState('')
  const [compareLaterId, setCompareLaterId] = useState('')
  const [compareResult, setCompareResult] = useState<{
    preview_url: string | null
    statistics: { mean: number | null; minimum: number | null; maximum: number | null }
    percentage_pixels_increased: number | null
    percentage_pixels_decreased: number | null
  } | null>(null)

  const mapRef = useRef<HTMLDivElement>(null)
  const leafletMap = useRef<L.Map | null>(null)
  const layerGroup = useRef<L.LayerGroup | null>(null)

  useEffect(() => {
    if (!result || !mapRef.current) return
    if (!leafletMap.current) {
      leafletMap.current = L.map(mapRef.current).setView([20.5937, 78.9629], 13)
      attachSatelliteBasemap(leafletMap.current)
      layerGroup.current = L.layerGroup().addTo(leafletMap.current)
    }

    const group = layerGroup.current
    const map = leafletMap.current
    if (!group || !map) return
    group.clearLayers()

    let fitted = false
    const overlay = result.overlays[activeOverlayKey] || Object.values(result.overlays)[0]
    if (overlay && overlay.bounds) {
      L.imageOverlay(assetUrl(overlay.url), overlay.bounds, { opacity: 0.85 }).addTo(group)
      map.fitBounds(overlay.bounds)
      fitted = true
    }

    if (activeGeometry) {
      const farmLayer = L.geoJSON(activeGeometry, {
        style: { color: '#4ade80', weight: 3, fillOpacity: 0.08 },
      }).addTo(group)
      if (!fitted) {
        map.fitBounds(farmLayer.getBounds())
        fitted = true
      }
    }

    if (showStressZones && result.stress_zones?.features?.length) {
      L.geoJSON(result.stress_zones as GeoJSON.GeoJsonObject, {
        style: (feature) => ({
          color: feature?.properties?.severity === 'high' ? '#c62828' : '#ef6c00',
          weight: 2,
          fillOpacity: 0.25,
        }),
        onEachFeature: (feature, layer) => {
          const props = feature.properties || {}
          layer.bindPopup(
            `<strong>${String(props.severity || '').toUpperCase()} stress indicator</strong><br/>` +
            `Area: ${Number(props.area_hectares || 0).toFixed(3)} ha<br/>` +
            `Mean NDVI: ${Number(props.ndvi_mean || 0).toFixed(3)}`,
          )
        },
      }).addTo(group)
    }

    if (!fitted && result.raster_metadata.wgs84_bounds) {
      map.fitBounds(result.raster_metadata.wgs84_bounds)
    }
  }, [result, activeOverlayKey, showStressZones, activeGeometry])

  useEffect(() => {
    return () => {
      leafletMap.current?.remove()
      leafletMap.current = null
      layerGroup.current = null
    }
  }, [])

  async function runProcessing() {
    if (!uploadedTif) {
      setError('Choose a hyperspectral GeoTIFF (.tif or .tiff) file to process.')
      return
    }
    setProcessing(true)
    setError('')
    try {
      const formData = new FormData()
      formData.append('file', uploadedTif)
      if (uploadedHdr) formData.append('hdr_file', uploadedHdr)
      if (clipToFarm && activeGeometry) {
        formData.append('geometry_json', JSON.stringify(activeGeometry))
      }
      formData.append('principal_components', String(pcCount))
      formData.append('cluster_count', String(clusterCount))
      formData.append('contamination', String(contamination))

      const response = await fetch(`${appConfig.apiBaseUrl}/api/hyperspectral/process`, {
        method: 'POST',
        body: formData,
      })
      const data = await response.json() as HyperspectralProcessResult & { detail?: string }
      if (!response.ok) {
        throw new Error(data.detail || `Hyperspectral processing returned HTTP ${response.status}`)
      }
      setResult(data)
      setRunHistory((prev) => [data, ...prev].slice(0, 8))
      const overlayKeys = Object.keys(data.overlays || {})
      if (overlayKeys.length > 0) {
        setActiveOverlayKey(overlayKeys.includes('ndvi') ? 'ndvi' : overlayKeys[0])
      }
    } catch (processError) {
      setError(processError instanceof Error ? processError.message : 'Hyperspectral processing failed.')
    } finally {
      setProcessing(false)
    }
  }

  async function runHistoricalComparison() {
    const earlier = runHistory.find((r) => r.run_id === compareEarlierId)
    const later = runHistory.find((r) => r.run_id === compareLaterId)
    const earlierNdvi = earlier?.indices?.ndvi?.output_path
    const laterNdvi = later?.indices?.ndvi?.output_path
    if (!earlierNdvi || !laterNdvi) {
      setError('Both selected runs must have a computed NDVI raster to compare.')
      return
    }
    setError('')
    try {
      const response = await fetch(`${appConfig.apiBaseUrl}/api/hyperspectral/compare`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          earlier_ndvi_path: earlierNdvi,
          later_ndvi_path: laterNdvi,
        }),
      })
      const body = await response.json() as {
        preview_url: string | null
        statistics: { mean: number | null; minimum: number | null; maximum: number | null }
        percentage_pixels_increased: number | null
        percentage_pixels_decreased: number | null
        detail?: string
      }
      if (!response.ok) {
        throw new Error(body.detail || 'Comparison failed')
      }
      setCompareResult(body)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Comparison failed.')
    }
  }

  const chartData = (result?.spectral_profile ?? []).map((point, index) => ({
    label: point.wavelength_nm != null ? `${point.wavelength_nm.toFixed(0)}` : point.band || String(index + 1),
    mean: Number(point.mean.toFixed(4)),
    healthy: point.healthy_canopy_mean != null ? Number(point.healthy_canopy_mean.toFixed(4)) : undefined,
    lowVigor: point.low_vigor_mean != null ? Number(point.low_vigor_mean.toFixed(4)) : undefined,
  }))

  const comparableRuns = runHistory.filter((r) => Boolean(r.indices?.ndvi?.output_path))

  return (
    <section className="panel hyperspectral-studio">
      <div className="studio-header">
        <div>
          <p className="page-eyebrow">Hyperspectral & ML Engine</p>
          <h2>Hyperspectral Crop & Spectral Stress Analysis</h2>
          <p className="muted-note">
            Upload multi-band hyperspectral GeoTIFFs (.tif + optional ENVI .hdr). Wavelengths, scale/offset, and CRS are inspected dynamically.
          </p>
        </div>
      </div>

      <div className="studio-source-card">
        <h3>Upload Hyperspectral GeoTIFF</h3>
        <div className="upload-row">
          <label className="upload-button">
            <Upload size={15} /> {uploadedTif ? uploadedTif.name : 'Choose GeoTIFF (.tif)'}
            <input
              type="file"
              accept=".tif,.tiff"
              onChange={(event) => setUploadedTif(event.target.files?.[0] ?? null)}
            />
          </label>
          <label className="upload-button">
            <Layers size={15} /> {uploadedHdr ? uploadedHdr.name : 'Optional ENVI .hdr'}
            <input
              type="file"
              accept=".hdr"
              onChange={(event) => setUploadedHdr(event.target.files?.[0] ?? null)}
            />
          </label>
          <button
            type="button"
            className="primary-button"
            disabled={processing || !uploadedTif}
            onClick={runProcessing}
          >
            {processing ? <><Loader2 size={15} className="spin" /> Processing...</> : <><Cpu size={15} /> Analyze Hyperspectral GeoTIFF</>}
          </button>
        </div>
      </div>

      <div className="studio-params-row">
        <label>
          PCA Components
          <input type="number" min={1} max={15} value={pcCount} onChange={(e) => setPcCount(Number(e.target.value) || 3)} />
        </label>
        <label>
          K-Means Clusters
          <input type="number" min={2} max={10} value={clusterCount} onChange={(e) => setClusterCount(Number(e.target.value) || 4)} />
        </label>
        <label>
          Anomaly Contamination
          <input
            type="number"
            step={0.01}
            min={0.01}
            max={0.4}
            value={contamination}
            onChange={(e) => setContamination(Number(e.target.value) || 0.05)}
          />
        </label>
        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={clipToFarm}
            disabled={!activeGeometry}
            onChange={(event) => setClipToFarm(event.target.checked)}
          />
          <span>Clip to active farm boundary {activeGeometry ? '' : '(select/draw farm first)'}</span>
        </label>
      </div>

      {error && <div className="form-message error imagery-message"><AlertCircle size={14} /> {error}</div>}

      {result && (
        <div className="studio-results">
          <div className="metric-grid">
            <article className="metric-card">
              <span>Spectral Bands</span>
              <strong>{result.raster_metadata.band_count}</strong>
            </article>
            <article className="metric-card">
              <span>Valid Pixels</span>
              <strong>{result.valid_pixel_count.toLocaleString()}</strong>
            </article>
            <article className="metric-card">
              <span>Spectral Anomalies</span>
              <strong>{result.anomaly_percentage.toFixed(2)}%</strong>
            </article>
            <article className="metric-card">
              <span>PCA Variance (PC1–{result.principal_component_count})</span>
              <strong>
                {(result.explained_variance_ratio.reduce((sum, v) => sum + v, 0) * 100).toFixed(1)}%
              </strong>
            </article>
          </div>

          <div className="studio-visual-grid">
            <article className="panel">
              <div className="overlay-toolbar">
                <h3>Map Visualization</h3>
                <div className="overlay-pills">
                  {Object.entries(result.overlays).map(([key, item]) => (
                    <button
                      key={key}
                      type="button"
                      className={activeOverlayKey === key ? 'pill active' : 'pill'}
                      onClick={() => setActiveOverlayKey(key)}
                    >
                      {item.label}
                    </button>
                  ))}
                  {result.stress_zones?.features?.length ? (
                    <button
                      type="button"
                      className={showStressZones ? 'pill active' : 'pill'}
                      onClick={() => setShowStressZones((v) => !v)}
                    >
                      Stress Polygons ({result.stress_zones.features.length})
                    </button>
                  ) : null}
                </div>
              </div>
              <div className="studio-map" ref={mapRef} aria-label="Processed hyperspectral map" />
            </article>

            <article className="panel">
              <h3>Hyperspectral Reflectance Signature</h3>
              {chartData.length > 0 ? (
                <div className="chart-wrap">
                  <ResponsiveContainer width="100%" height={300}>
                    <LineChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e3eae5" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} label={{ value: 'Wavelength (nm) / Band', position: 'insideBottom', offset: -2, fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Legend />
                      <Line type="monotone" dataKey="mean" name="Field Mean" stroke="#2f8052" dot={false} strokeWidth={2} />
                      {chartData.some((d) => d.healthy !== undefined) && (
                        <Line type="monotone" dataKey="healthy" name="Healthy Canopy (NDVI ≥ 0.5)" stroke="#1b5e20" dot={false} strokeWidth={1.5} strokeDasharray="4 2" />
                      )}
                      {chartData.some((d) => d.lowVigor !== undefined) && (
                        <Line type="monotone" dataKey="lowVigor" name="Low-Vigor Zones (NDVI < 0.4)" stroke="#c62828" dot={false} strokeWidth={1.5} />
                      )}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <p className="muted-note">Spectral curve unavailable.</p>
              )}
            </article>
          </div>

          {Object.keys(result.indices).length > 0 && (
            <div className="indices-section">
              <h3>Computed Spectral & Water-Stress Indices</h3>
              <div className="indices-grid">
                {Object.entries(result.indices).map(([name, entry]) => (
                  <article className="index-card" key={name}>
                    <div className="index-card-top">
                      <strong>{name.toUpperCase()}</strong>
                      <span>{entry.formula}</span>
                    </div>
                    <div className="index-stats">
                      <span>Mean: <strong>{entry.statistics.mean?.toFixed(3) ?? '—'}</strong></span>
                      <span>Min/Max: {entry.statistics.minimum?.toFixed(2) ?? '—'} / {entry.statistics.maximum?.toFixed(2) ?? '—'}</span>
                      <span>
                        Bands: {entry.bands_used.map((b) => `${b.name}${b.wavelength_nm ? ` (${b.wavelength_nm.toFixed(0)} nm)` : ''}`).join(', ')}
                      </span>
                    </div>
                  </article>
                ))}
              </div>
            </div>
          )}

          {result.skipped_indices.length > 0 && (
            <div className="skipped-note">
              <strong>Skipped indices (bands not present in raster):</strong>{' '}
              {result.skipped_indices.map((item) => `${item.index.toUpperCase()} (${item.reason})`).join(' · ')}
            </div>
          )}

          <div className="indicators-grid">
            <article className="panel">
              <h3>Potential Stress & Condition Indicators</h3>
              <ul className="indicator-list">
                {result.indicators.map((item, idx) => (
                  <li key={idx} className={`indicator-item severity-${item.severity}`}>
                    <strong>{item.indicator}</strong>
                    <span>{item.detail}</span>
                  </li>
                ))}
              </ul>
            </article>

            <article className="panel">
              <h3>Scientific Scope & Limitations</h3>
              <ul className="limitation-list">
                {result.limitations.map((line, idx) => (
                  <li key={idx}>{line}</li>
                ))}
              </ul>
            </article>
          </div>

          {comparableRuns.length >= 2 && (
            <article className="panel compare-panel">
              <h3><GitCompare size={15} /> Historical Hyperspectral Comparison</h3>
              <div className="compare-controls">
                <select value={compareEarlierId} onChange={(e) => setCompareEarlierId(e.target.value)}>
                  <option value="">Earlier observation...</option>
                  {comparableRuns.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.filename || r.run_id.slice(0, 8)} (NDVI {r.indices.ndvi?.statistics.mean?.toFixed(3)})
                    </option>
                  ))}
                </select>
                <select value={compareLaterId} onChange={(e) => setCompareLaterId(e.target.value)}>
                  <option value="">Later observation...</option>
                  {comparableRuns.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.filename || r.run_id.slice(0, 8)} (NDVI {r.indices.ndvi?.statistics.mean?.toFixed(3)})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={!compareEarlierId || !compareLaterId || compareEarlierId === compareLaterId}
                  onClick={runHistoricalComparison}
                >
                  Compare NDVI Change
                </button>
              </div>
              {compareResult && (
                <div className="compare-output">
                  <span>Mean ΔNDVI: <strong>{compareResult.statistics.mean?.toFixed(3) ?? '—'}</strong></span>
                  <span>Increased (&gt; +0.05): <strong>{compareResult.percentage_pixels_increased?.toFixed(1) ?? '—'}%</strong></span>
                  <span>Decreased (&lt; -0.05): <strong>{compareResult.percentage_pixels_decreased?.toFixed(1) ?? '—'}%</strong></span>
                  {compareResult.preview_url && (
                    <img className="compare-preview" src={assetUrl(compareResult.preview_url)} alt="NDVI change preview" />
                  )}
                </div>
              )}
            </article>
          )}
        </div>
      )}
    </section>
  )
}

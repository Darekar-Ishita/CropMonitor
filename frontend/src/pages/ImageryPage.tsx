import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet-draw'
import { Satellite, Search, MapPin } from 'lucide-react'
import { appConfig } from '../config'
import HyperspectralStudio from '../components/HyperspectralStudio'
import { attachSatelliteBasemap } from '../utils/leafletBasemaps'

type Farm = {
  id: string
  name: string
  crop_type: string
  geometry: GeoJSON.Polygon
  area_hectares: number
}

type Scene = {
  id?: string
  scene_id?: string
  provider?: string
  collection?: string | null
  acquisition_date?: string | null
  datetime?: string | null
  cloud_coverage?: number | null
  spatial_resolution?: number | null
  platform?: string | null
  geometry?: GeoJSON.Geometry | null
  assets?: Record<string, { href?: string }>
  preview_url?: string | null
  saved_at?: string
  analysis_preview_url?: string | null
  ndvi_mean?: number | null
  last_analyzed_at?: string | null
}

type AnalysisResult = {
  analysis_id: string
  statistics: { mean: number | null; valid_pixel_count: number }
  preview_url: string
  bounds?: [[number, number], [number, number]]
  stress_zones?: Array<GeoJSON.Feature>
}

function sceneId(scene: Scene): string {
  return scene.scene_id || scene.id || 'unknown-scene'
}

function imageUrl(path: string): string {
  return path.startsWith('http') ? path : `${appConfig.apiBaseUrl}${path}`
}

function dateOffset(days: number): string {
  const date = new Date()
  date.setDate(date.getDate() + days)
  return date.toISOString().slice(0, 10)
}

function geometryFromLeaflet(layer: L.Polygon): GeoJSON.Polygon {
  const latLngs = layer.getLatLngs()[0] as L.LatLng[]
  const coordinates = latLngs.map((point) => [point.lng, point.lat])
  if (coordinates.length > 0) coordinates.push([...coordinates[0]])
  return { type: 'Polygon', coordinates: [coordinates] }
}

export default function ImageryPage({ mode = 'imagery' }: { mode?: 'imagery' | 'analysis' | 'history' }) {
  const [provider, setProvider] = useState<'earth-search' | 'planetary-computer'>('earth-search')
  const [pcCollection, setPcCollection] = useState('sentinel-2-l2a')
  const [startDate, setStartDate] = useState(dateOffset(-90))
  const [endDate, setEndDate] = useState(dateOffset(0))
  const [maxCloudCover, setMaxCloudCover] = useState(20)
  const [farms, setFarms] = useState<Farm[]>([])
  const [farmId, setFarmId] = useState('')
  const [aoiMode, setAoiMode] = useState<'farm' | 'custom'>('farm')
  const [customGeometry, setCustomGeometry] = useState<GeoJSON.Polygon | null>(null)
  const [locationQuery, setLocationQuery] = useState('')

  const [history, setHistory] = useState<Scene[]>([])
  const [searchScenes, setSearchScenes] = useState<Scene[]>([])
  const [searchCompleted, setSearchCompleted] = useState(false)
  const [loading, setLoading] = useState(false)
  const [historyLoading, setHistoryLoading] = useState(false)
  const [savingError, setSavingError] = useState('')
  const [error, setError] = useState('')

  const [analyzingScene, setAnalyzingScene] = useState('')
  const [analysisResults, setAnalysisResults] = useState<Record<string, AnalysisResult>>({})
  const [activeOverlay, setActiveOverlay] = useState<{ url: string; bounds?: [[number, number], [number, number]]; stressZones?: Array<GeoJSON.Feature> } | null>(null)
  const [footprintScene, setFootprintScene] = useState<Scene | null>(null)
  const [showTileFootprint, setShowTileFootprint] = useState(false)

  const mapElement = useRef<HTMLDivElement>(null)
  const leafletMap = useRef<L.Map | null>(null)
  const drawnItems = useRef<L.FeatureGroup | null>(null)
  const overlayLayer = useRef<L.LayerGroup | null>(null)

  const selectedFarm = useMemo(() => farms.find((farm) => farm.id === farmId), [farms, farmId])
  const activeGeometry = aoiMode === 'custom' ? customGeometry : (selectedFarm?.geometry ?? null)
  const displayedScenes = searchCompleted ? searchScenes : history

  const pageCopy = {
    imagery: {
      eyebrow: 'Satellite data',
      title: 'Imagery',
      description: 'Search free Sentinel-2, Landsat, and HLS imagery for a saved farm or custom boundary, and calculate real NDVI.',
    },
    analysis: {
      eyebrow: 'Scientific analysis',
      title: 'Crop health & hyperspectral analysis',
      description: 'Run hyperspectral GeoTIFF processing or real multispectral NDVI and stress-zone analysis for your farm.',
    },
    history: {
      eyebrow: 'Historical observations',
      title: 'Farm imagery history',
      description: 'Review saved satellite scenes and previously calculated NDVI results for each farm.',
    },
  }[mode]

  useEffect(() => {
    let active = true
    async function loadFarms() {
      try {
        const farmsRes = await fetch(`${appConfig.apiBaseUrl}/api/farms`)
        if (farmsRes.ok) {
          const records = await farmsRes.json() as Farm[]
          if (active) {
            setFarms(records)
            if (records.length > 0) {
              setFarmId(records[0].id)
            } else {
              setAoiMode('custom')
            }
          }
        }
      } catch {
        if (active) setError('Backend services could not be reached. Check that FastAPI is running.')
      }
    }
    void loadFarms()
    return () => { active = false }
  }, [])

  useEffect(() => {
    let active = true
    async function loadHistory() {
      if (!farmId) {
        setHistory([])
        return
      }
      setHistoryLoading(true)
      setError('')
      setSearchCompleted(false)
      setSearchScenes([])
      try {
        const response = await fetch(`${appConfig.apiBaseUrl}/api/farms/${farmId}/imagery`)
        if (!response.ok) throw new Error(`Imagery history returned ${response.status}`)
        const records = await response.json() as Scene[]
        if (active) setHistory(records)
      } catch {
        if (active) setError('Saved imagery history could not be loaded.')
      } finally {
        if (active) setHistoryLoading(false)
      }
    }
    void loadHistory()
    return () => { active = false }
  }, [farmId])

  useEffect(() => {
    if (mode === 'history' || !mapElement.current || leafletMap.current) return

    leafletMap.current = L.map(mapElement.current).setView([20.5937, 78.9629], 5)
    attachSatelliteBasemap(leafletMap.current)

    drawnItems.current = new L.FeatureGroup()
    overlayLayer.current = new L.LayerGroup()
    leafletMap.current.addLayer(drawnItems.current)
    leafletMap.current.addLayer(overlayLayer.current)

    const drawControl = new L.Control.Draw({
      position: 'topright',
      edit: { featureGroup: drawnItems.current, remove: true },
      draw: {
        polygon: { allowIntersection: false, showArea: true, shapeOptions: { color: '#4ade80', weight: 3 } },
        rectangle: { shapeOptions: { color: '#4ade80', weight: 3 } },
        circle: false,
        circlemarker: false,
        marker: false,
        polyline: false,
      },
    })
    leafletMap.current.addControl(drawControl)

    leafletMap.current.on(L.Draw.Event.CREATED, ((event: L.DrawEvents.Created) => {
      const layer = event.layer as L.Polygon
      drawnItems.current?.clearLayers()
      drawnItems.current?.addLayer(layer)
      setCustomGeometry(geometryFromLeaflet(layer))
      setAoiMode('custom')
      setError('')
    }) as L.LeafletEventHandlerFn)

    leafletMap.current.on(L.Draw.Event.EDITED, ((event: L.DrawEvents.Edited) => {
      event.layers.eachLayer((layer) => {
        setCustomGeometry(geometryFromLeaflet(layer as L.Polygon))
        setAoiMode('custom')
      })
    }) as L.LeafletEventHandlerFn)

    leafletMap.current.on(L.Draw.Event.DELETED, () => {
      setCustomGeometry(null)
    })

    return () => {
      leafletMap.current?.remove()
      leafletMap.current = null
      drawnItems.current = null
      overlayLayer.current = null
    }
  }, [mode])

  useEffect(() => {
    const map = leafletMap.current
    const group = overlayLayer.current
    if (!map || !group) return
    group.clearLayers()

    let farmBounds: L.LatLngBounds | null = null
    if (aoiMode === 'farm' && selectedFarm?.geometry) {
      const farmLayer = L.geoJSON(selectedFarm.geometry, {
        style: { color: '#4ade80', weight: 3, fillOpacity: 0.14 },
      }).addTo(group)
      farmBounds = farmLayer.getBounds()
    } else if (aoiMode === 'custom' && customGeometry) {
      farmBounds = L.geoJSON(customGeometry, {
        style: { color: '#4ade80', weight: 3, fillOpacity: 0.14 },
      }).getBounds()
    }

    if (activeOverlay?.url) {
      const overlayBounds = activeOverlay.bounds ?? (farmBounds ? [
        [farmBounds.getSouth(), farmBounds.getWest()],
        [farmBounds.getNorth(), farmBounds.getEast()],
      ] as [[number, number], [number, number]] : null)
      if (overlayBounds) {
        L.imageOverlay(imageUrl(activeOverlay.url), overlayBounds, { opacity: 0.85 }).addTo(group)
      }
      if (activeOverlay.stressZones?.length) {
        L.geoJSON({ type: 'FeatureCollection', features: activeOverlay.stressZones } as GeoJSON.GeoJsonObject, {
          style: (feature) => ({
            color: feature?.properties?.severity === 'high' ? '#ef4444' : '#f59e0b',
            weight: 2,
            fillOpacity: 0.25,
          }),
        }).addTo(group)
      }
    }

    if (showTileFootprint && footprintScene?.geometry) {
      const fpLayer = L.geoJSON(footprintScene.geometry, {
        style: { color: '#3b82f6', weight: 2, dashArray: '6 4', fillOpacity: 0.04 },
      }).addTo(group)
      if (!farmBounds) {
        farmBounds = fpLayer.getBounds()
      }
    }

    if (farmBounds && farmBounds.isValid()) {
      map.fitBounds(farmBounds, { padding: [32, 32], maxZoom: 17 })
    }
  }, [aoiMode, selectedFarm, customGeometry, footprintScene, showTileFootprint, activeOverlay])

  async function searchLocation() {
    if (!locationQuery.trim()) return
    try {
      const url = new URL('https://nominatim.openstreetmap.org/search')
      url.searchParams.set('format', 'json')
      url.searchParams.set('limit', '1')
      url.searchParams.set('q', locationQuery)
      const res = await fetch(url.toString(), { headers: { Accept: 'application/json' } })
      if (!res.ok) return
      const results = await res.json() as Array<{ lat: string; lon: string }>
      if (results[0]) {
        leafletMap.current?.setView([Number(results[0].lat), Number(results[0].lon)], 12)
      }
    } catch {
      // ignore location search transient failure
    }
  }

  async function searchImagery() {
    if (!activeGeometry) {
      setError('Select a saved farm or draw an area of interest polygon/rectangle on the map first.')
      return
    }
    if (startDate > endDate) {
      setError('The start date must be on or before the end date.')
      return
    }
    setLoading(true)
    setError('')
    setSavingError('')
    setSearchCompleted(false)
    setSearchScenes([])
    setFootprintScene(null)
    try {
      const endpoint =
        provider === 'planetary-computer'
          ? `${appConfig.apiBaseUrl}/api/providers/planetary-computer/search`
          : `${appConfig.apiBaseUrl}/api/providers/earth-search/search`

      const payload: Record<string, unknown> = {
        geometry: activeGeometry,
        start_date: startDate,
        end_date: endDate,
        max_cloud_coverage: maxCloudCover,
        limit: 20,
      }
      if (provider === 'planetary-computer') {
        payload.collections = [pcCollection]
      }

      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      if (!response.ok) {
        const detail = await response.json() as { detail?: string }
        throw new Error(detail.detail || `Imagery search returned ${response.status}`)
      }
      const result = await response.json() as { provider: string; scenes?: Scene[] }
      const scenes = result.scenes ?? []
      setSearchScenes(scenes)
      setSearchCompleted(true)
      if (scenes[0]) setFootprintScene(scenes[0])

      if (aoiMode === 'farm' && farmId && scenes.length > 0) {
        try {
          const saved = await fetch(`${appConfig.apiBaseUrl}/api/farms/${farmId}/imagery`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              scenes: scenes.map((scene) => ({
                provider: result.provider,
                scene_id: sceneId(scene),
                collection: scene.collection,
                acquisition_date: (scene.datetime || scene.acquisition_date || '').slice(0, 10) || null,
                cloud_coverage: scene.cloud_coverage,
                preview_url: scene.preview_url,
                geometry: scene.geometry,
                assets: scene.assets ?? {},
              })),
            }),
          })
          if (!saved.ok) throw new Error(`History API returned ${saved.status}`)
          setHistory(await saved.json() as Scene[])
        } catch {
          setSavingError('Search results loaded, but could not be saved to this farm’s history.')
        }
      }
    } catch (searchError) {
      setError(searchError instanceof Error ? searchError.message : 'Imagery search failed.')
      setSearchCompleted(true)
    } finally {
      setLoading(false)
    }
  }

  async function analyzeScene(scene: Scene) {
    const id = sceneId(scene)
    const sceneProvider = scene.provider || provider
    setAnalyzingScene(id)
    setError('')
    try {
      if (aoiMode === 'farm' && farmId && selectedFarm) {
        const response = await fetch(`${appConfig.apiBaseUrl}/api/farms/${farmId}/analyses/ndvi`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            scene_id: id,
            provider: sceneProvider,
            collection: scene.collection ?? null,
          }),
        })
        if (!response.ok) {
          const detail = await response.json() as { detail?: string }
          throw new Error(detail.detail || `NDVI analysis returned ${response.status}`)
        }
        const result = await response.json() as AnalysisResult
        setAnalysisResults((current) => ({ ...current, [id]: result }))
        setActiveOverlay({
          url: result.preview_url,
          bounds: result.bounds,
          stressZones: result.stress_zones,
        })
        const historyResponse = await fetch(`${appConfig.apiBaseUrl}/api/farms/${farmId}/imagery`)
        if (historyResponse.ok) setHistory(await historyResponse.json() as Scene[])
      } else if (activeGeometry) {
        const baseEndpoint =
          sceneProvider === 'planetary-computer'
            ? `${appConfig.apiBaseUrl}/api/providers/planetary-computer/indices${scene.collection ? `?collection=${encodeURIComponent(scene.collection)}` : ''}`
            : `${appConfig.apiBaseUrl}/api/providers/earth-search/indices`
        const response = await fetch(baseEndpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ scene_id: id, geometry: activeGeometry, indices: ['ndvi'] }),
        })
        if (!response.ok) {
          const detail = await response.json() as { detail?: string }
          throw new Error(detail.detail || `NDVI analysis returned ${response.status}`)
        }
        const body = await response.json() as {
          indices: { ndvi: { statistics: { mean: number | null; valid_pixel_count: number }; preview_path: string } }
        }
        const previewPath = body.indices.ndvi.preview_path
        const rel = previewPath.split(/[/\\]data[/\\]rasters[/\\]/i)[1]?.replace(/\\/g, '/')
        const url = rel ? `/generated/${rel}` : ''
        setAnalysisResults((current) => ({
          ...current,
          [id]: {
            analysis_id: id,
            statistics: body.indices.ndvi.statistics,
            preview_url: url,
          },
        }))
        if (url) setActiveOverlay({ url })
      }
    } catch (analysisError) {
      setError(analysisError instanceof Error ? analysisError.message : 'NDVI analysis failed.')
    } finally {
      setAnalyzingScene('')
    }
  }

  return (
    <section className="page-card">
      <p className="page-eyebrow">{pageCopy.eyebrow}</p>
      <h1>{pageCopy.title}</h1>
      <p className="page-description">{pageCopy.description}</p>

      {mode === 'analysis' && <HyperspectralStudio activeGeometry={activeGeometry} />}

      {mode !== 'history' && (
        <>
          <div className="imagery-search panel">
            <label>
              AOI Source
              <select
                value={aoiMode}
                onChange={(event) => setAoiMode(event.target.value as 'farm' | 'custom')}
              >
                <option value="farm" disabled={farms.length === 0}>Saved farm</option>
                <option value="custom">Custom drawn boundary</option>
              </select>
            </label>

            {aoiMode === 'farm' && (
              <label>
                Farm
                <select value={farmId} onChange={(event) => setFarmId(event.target.value)} disabled={farms.length === 0}>
                  {farms.length === 0 ? <option value="">No saved farms</option> : farms.map((farm) => (
                    <option value={farm.id} key={farm.id}>{farm.name} · {farm.area_hectares.toFixed(2)} ha</option>
                  ))}
                </select>
              </label>
            )}

            <label>
              Provider
              <select
                value={provider}
                onChange={(event) => setProvider(event.target.value as 'earth-search' | 'planetary-computer')}
              >
                <option value="earth-search">Earth Search · Sentinel-2 L2A</option>
                <option value="planetary-computer">Multispectral STAC · Planetary Computer</option>
              </select>
            </label>

            {provider === 'planetary-computer' && (
              <label>
                Multispectral Collection
                <select value={pcCollection} onChange={(event) => setPcCollection(event.target.value)}>
                  <option value="sentinel-2-l2a">Sentinel-2 L2A (10 m)</option>
                  <option value="landsat-c2-l2">Landsat C2 L2 (30 m)</option>
                  <option value="hls2-s30">HLS Sentinel-2 S30 (30 m)</option>
                  <option value="hls2-l30">HLS Landsat L30 (30 m)</option>
                </select>
              </label>
            )}

            <label>
              Start date
              <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
            </label>
            <label>
              End date
              <input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} />
            </label>
            <label>
              Max cloud (%)
              <input
                type="number"
                min={0}
                max={100}
                value={maxCloudCover}
                onChange={(event) => setMaxCloudCover(Number(event.target.value))}
              />
            </label>

            <button
              type="button"
              className="primary-button"
              onClick={searchImagery}
              disabled={loading || !activeGeometry}
            >
              {loading ? 'Searching...' : <><Search size={16} /> Search imagery</>}
            </button>
          </div>

          <div className="panel aoi-map-panel">
            <div className="location-search">
              <Search size={16} />
              <input
                value={locationQuery}
                onChange={(e) => setLocationQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && searchLocation()}
                placeholder="Jump map to city, district, or coordinates..."
                aria-label="Jump map location"
              />
              <button type="button" onClick={searchLocation}>Go</button>
            </div>
            <div className="aoi-map" ref={mapElement} aria-label="AOI and satellite footprint map" />
            <div className="map-footer">
              <span>
                <MapPin size={14} />{' '}
                {aoiMode === 'custom'
                  ? (customGeometry ? 'Custom boundary (analysis is clipped to this green polygon)' : 'Draw a polygon or rectangle on the map to define an AOI')
                  : (selectedFarm ? `Active farm: ${selectedFarm.name} (${selectedFarm.area_hectares.toFixed(2)} ha) — analysis clips to this green polygon` : 'No farm selected')}
              </span>
              {footprintScene && (
                <button
                  type="button"
                  className={showTileFootprint ? 'pill active' : 'pill'}
                  onClick={() => setShowTileFootprint((v) => !v)}
                >
                  {showTileFootprint ? 'Hide 100 km Tile Box' : 'Show 100 km Tile Box'}
                </button>
              )}
            </div>
          </div>
        </>
      )}

      {error && <div className="form-message error imagery-message">{error}</div>}
      {savingError && <div className="form-message error imagery-message">{savingError}</div>}

      <div className="imagery-history-heading">
        <h2>{searchCompleted ? 'Search results' : 'Saved farm imagery history'}</h2>
        {selectedFarm && aoiMode === 'farm' && <span>{selectedFarm.name}</span>}
      </div>

      <div className="scene-grid">
        {displayedScenes.map((scene, index) => {
          const id = sceneId(scene)
          const analysis = analysisResults[id]
          const meanNdvi = analysis?.statistics.mean ?? scene.ndvi_mean
          const preview = analysis?.preview_url || scene.analysis_preview_url || scene.preview_url ||
            scene.assets?.thumbnail?.href || scene.assets?.rendered_preview?.href
          const canAnalyze =
            scene.provider === 'earth-search' || scene.provider === 'planetary-computer'

          return (
            <article className="scene-card" key={`${scene.provider || provider}-${id}-${index}`}>
              {preview ? (
                <img className="scene-preview" src={imageUrl(preview)} alt={`Satellite image for ${id}`} />
              ) : (
                <div className="scene-card-icon"><Satellite size={18} /></div>
              )}
              <strong>{id}</strong>
              <span>{scene.acquisition_date || scene.datetime || 'Acquisition date unavailable'}</span>
              <span>
                {scene.platform || scene.collection || 'Satellite'}
                {scene.spatial_resolution != null ? ` · ${scene.spatial_resolution} m` : ''}
              </span>
              {typeof scene.cloud_coverage === 'number' && (
                <span>Cloud coverage: {scene.cloud_coverage.toFixed(2)}%</span>
              )}
              {typeof meanNdvi === 'number' && <span>Mean NDVI: {meanNdvi.toFixed(3)}</span>}

              <div className="scene-card-actions">
                {scene.geometry && (
                  <button
                    type="button"
                    className="pill"
                    onClick={() => {
                      setFootprintScene(scene)
                      setShowTileFootprint(true)
                    }}
                  >
                    Tile Footprint
                  </button>
                )}
                {canAnalyze && (
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => analyzeScene(scene)}
                    disabled={analyzingScene === id}
                  >
                    {analyzingScene === id ? 'Analyzing real bands...' : 'Run NDVI analysis'}
                  </button>
                )}
              </div>
            </article>
          )
        })}
      </div>

      {!loading && historyLoading && !searchCompleted && <p className="page-description">Loading saved scene history...</p>}
      {!loading && !error && !historyLoading && displayedScenes.length === 0 && (
        <div className="empty-state">
          <strong>{searchCompleted ? 'No satellite scenes found' : 'No imagery history for this farm'}</strong>
          <span>{searchCompleted ? 'Try widening the date range, increasing cloud tolerance, or drawing a larger area.' : 'Search imagery to save observations to this farm.'}</span>
        </div>
      )}

      {mode === 'imagery' && <HyperspectralStudio activeGeometry={activeGeometry} />}
    </section>
  )
}

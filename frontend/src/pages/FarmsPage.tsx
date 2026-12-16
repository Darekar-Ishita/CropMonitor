import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet-draw'
import { MapPin, Upload, Trash2, Save, Search } from 'lucide-react'
import { attachSatelliteBasemap } from '../utils/leafletBasemaps'

type StoredFarm = {
  id: string
  name: string
  cropType: string
  geometry: GeoJSON.Polygon
  areaHectares: number
  updatedAt: string
}

const apiBaseUrl = 'http://127.0.0.1:8000'

function ringArea(ring: number[][]): number {
  if (ring.length < 3) return 0
  const toRadians = (degrees: number) => degrees * Math.PI / 180
  const earthRadius = 6371008.8
  let total = 0

  for (let index = 0; index < ring.length; index += 1) {
    const current = ring[index]
    const next = ring[(index + 1) % ring.length]
    const longitude1 = toRadians(current[0])
    const latitude1 = toRadians(current[1])
    const longitude2 = toRadians(next[0])
    const latitude2 = toRadians(next[1])
    total += (longitude2 - longitude1) * (2 + Math.sin(latitude1) + Math.sin(latitude2))
  }

  return Math.abs(total * earthRadius * earthRadius / 2)
}

function polygonAreaHectares(geometry: GeoJSON.Polygon): number {
  const exteriorArea = ringArea(geometry.coordinates[0])
  const holeArea = geometry.coordinates.slice(1).reduce((sum, ring) => sum + ringArea(ring), 0)
  return Math.max(0, exteriorArea - holeArea) / 10000
}

function validatePolygon(value: unknown): value is GeoJSON.Polygon {
  if (!value || typeof value !== 'object') return false
  const polygon = value as GeoJSON.Polygon
  if (polygon.type !== 'Polygon' || !Array.isArray(polygon.coordinates) || polygon.coordinates.length === 0) return false

  return polygon.coordinates.every((ring, ringIndex) =>
    Array.isArray(ring) &&
    ring.length >= (ringIndex === 0 ? 5 : 4) &&
    ring.every((position) =>
      Array.isArray(position) &&
      position.length >= 2 &&
      typeof position[0] === 'number' &&
      typeof position[1] === 'number' &&
      position[0] >= -180 &&
      position[0] <= 180 &&
      position[1] >= -90 &&
      position[1] <= 90
    ) &&
    new Set(ring.slice(0, -1).map((position) => `${position[0]},${position[1]}`)).size >= (ringIndex === 0 ? 4 : 3) &&
    ring[0][0] === ring[ring.length - 1][0] &&
    ring[0][1] === ring[ring.length - 1][1]
  )
}

function geometryFromLeaflet(layer: L.Polygon): GeoJSON.Polygon {
  const latLngs = layer.getLatLngs()[0] as L.LatLng[]
  const coordinates = latLngs.map((point) => [point.lng, point.lat])
  if (coordinates.length > 0) coordinates.push([...coordinates[0]])
  return { type: 'Polygon', coordinates: [coordinates] }
}

export default function FarmsPage() {
  const mapElement = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const drawnItems = useRef<L.FeatureGroup | null>(null)
  const [name, setName] = useState('')
  const [cropType, setCropType] = useState('')
  const [locationQuery, setLocationQuery] = useState('')
  const [geometry, setGeometry] = useState<GeoJSON.Polygon | null>(null)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [farms, setFarms] = useState<StoredFarm[]>([])

  useEffect(() => {
    async function loadFarms() {
      try {
        const response = await fetch(`${apiBaseUrl}/api/farms`)
        if (!response.ok) throw new Error(`Farm API returned ${response.status}`)
        const records = await response.json() as Array<{
          id: string
          name: string
          crop_type: string
          geometry: GeoJSON.Polygon
          area_hectares: number
          updated_at: string
        }>
        setFarms(records.map((record) => ({
          id: record.id,
          name: record.name,
          cropType: record.crop_type,
          geometry: record.geometry,
          areaHectares: record.area_hectares,
          updatedAt: record.updated_at,
        })))
      } catch {
        setError('Database API is unavailable. Start the backend to save farms.')
      }
    }
    loadFarms()
  }, [])

  useEffect(() => {
    if (!mapElement.current || map.current) return

    map.current = L.map(mapElement.current).setView([20.5937, 78.9629], 5)
    attachSatelliteBasemap(map.current)

    drawnItems.current = new L.FeatureGroup()
    map.current.addLayer(drawnItems.current)

    const drawControl = new L.Control.Draw({
      position: 'topright',
      edit: { featureGroup: drawnItems.current, remove: true },
      draw: {
        polygon: { allowIntersection: false, showArea: true, shapeOptions: { color: '#4ade80', weight: 3 } },
        rectangle: false,
        circle: false,
        circlemarker: false,
        marker: false,
        polyline: false,
      },
    })
    map.current.addControl(drawControl)

    const syncGeometry = (layer: L.Polygon) => {
      const nextGeometry = geometryFromLeaflet(layer)
      if (!validatePolygon(nextGeometry)) {
        setGeometry(null)
        setError('A farm boundary needs at least four distinct points. Add another corner before saving.')
        return
      }
      setError('')
      setGeometry(nextGeometry)
    }

    map.current.on(L.Draw.Event.CREATED, ((event: L.DrawEvents.Created) => {
      const layer = event.layer as L.Polygon
      drawnItems.current?.clearLayers()
      if (drawnItems.current) drawnItems.current.addLayer(layer)
      syncGeometry(layer)
    }) as L.LeafletEventHandlerFn)
    map.current.on(L.Draw.Event.EDITED, ((event: L.DrawEvents.Edited) => {
      event.layers.eachLayer((layer) => syncGeometry(layer as L.Polygon))
    }) as L.LeafletEventHandlerFn)
    map.current.on(L.Draw.Event.DELETED, () => setGeometry(null))

    return () => {
      map.current?.remove()
      map.current = null
    }
  }, [])

  async function searchLocation() {
    if (!locationQuery.trim()) return
    setError('')
    setStatus('Searching...')
    try {
      const url = new URL('https://nominatim.openstreetmap.org/search')
      url.searchParams.set('format', 'json')
      url.searchParams.set('limit', '1')
      url.searchParams.set('q', locationQuery)
      const response = await fetch(url.toString(), { headers: { Accept: 'application/json' } })
      if (!response.ok) throw new Error(`Location search returned ${response.status}`)
      const results = await response.json() as Array<{ lat: string; lon: string; display_name: string }>
      if (results.length === 0) {
        setStatus('')
        setError('No location matched that search.')
        return
      }
      map.current?.setView([Number(results[0].lat), Number(results[0].lon)], 14)
      setStatus(results[0].display_name)
    } catch {
      setStatus('')
      setError('Location search is unavailable. Try again later.')
    }
  }

  async function uploadGeoJson(file: File) {
    setError('')
    setStatus('')
    try {
      if (file.size > 2 * 1024 * 1024) throw new Error('The GeoJSON file exceeds 2 MB.')
      const parsed = JSON.parse(await file.text()) as unknown
      let polygon: unknown = parsed
      if (parsed && typeof parsed === 'object' && 'type' in parsed) {
        const geoJson = parsed as { type: string; geometry?: unknown; features?: Array<{ geometry?: unknown }> }
        if (geoJson.type === 'Feature') polygon = geoJson.geometry
        if (geoJson.type === 'FeatureCollection') polygon = geoJson.features?.[0]?.geometry
      }
      if (!validatePolygon(polygon)) throw new Error('Upload a valid closed GeoJSON Polygon.')

      drawnItems.current?.clearLayers()
      const layer = L.geoJSON(polygon).getLayers()[0] as L.Polygon
      drawnItems.current?.addLayer(layer)
      map.current?.fitBounds(layer.getBounds())
      setGeometry(polygon)
      setStatus('GeoJSON boundary loaded.')
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : 'The GeoJSON could not be read.')
    }
  }

  async function saveFarm() {
    if (!name.trim()) {
      setError('Enter a farm name.')
      return
    }
    if (!cropType.trim()) {
      setError('Enter a crop type.')
      return
    }
    if (!geometry) {
      setError('Draw or upload a valid boundary with at least four distinct points before saving.')
      return
    }

    const areaHectares = polygonAreaHectares(geometry)
    try {
      const response = await fetch(`${apiBaseUrl}/api/farms`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: name.trim(),
          crop_type: cropType.trim(),
          geometry,
          area_hectares: areaHectares,
        }),
      })
      if (!response.ok) throw new Error(`Farm API returned ${response.status}`)
      const record = await response.json() as {
        id: string
        name: string
        crop_type: string
        geometry: GeoJSON.Polygon
        area_hectares: number
        updated_at: string
      }
      const farm: StoredFarm = {
        id: record.id,
        name: record.name,
        cropType: record.crop_type,
        geometry: record.geometry,
        areaHectares: record.area_hectares,
        updatedAt: record.updated_at,
      }
      setFarms((current) => [farm, ...current.filter((item) => item.id !== farm.id)])
      setStatus(`${farm.name} saved (${farm.areaHectares.toFixed(2)} ha).`)
      setError('')
    } catch {
      setError('The farm could not be saved. Verify that the backend is running.')
    }
  }

  async function deleteFarm(id: string) {
    try {
      const response = await fetch(`${apiBaseUrl}/api/farms/${id}`, { method: 'DELETE' })
      if (!response.ok && response.status !== 404) throw new Error(`Farm API returned ${response.status}`)
      setFarms((current) => current.filter((farm) => farm.id !== id))
      setStatus('Farm deleted.')
      setError('')
    } catch {
      setError('The farm could not be deleted.')
    }
  }

  const area = geometry ? polygonAreaHectares(geometry) : 0

  return (
    <section className="farms-page">
      <div className="page-heading">
        <div>
          <p className="page-eyebrow">Farm management</p>
          <h1>Farms</h1>
        </div>
      </div>

      <div className="farm-layout">
        <article className="panel farm-map-card">
          <div className="location-search">
            <Search size={17} />
            <input
              value={locationQuery}
              onChange={(event) => setLocationQuery(event.target.value)}
              onKeyDown={(event) => event.key === 'Enter' && searchLocation()}
              placeholder="Search a city, village, or address"
              aria-label="Search location"
            />
            <button type="button" onClick={searchLocation}>Search</button>
          </div>
          <div className="farm-map" ref={mapElement} aria-label="Interactive farm boundary map" />
          <p className="map-instructions">Click the map to add at least four boundary points; finish the polygon by closing it.</p>
          <div className="map-footer">
            <span>
              <MapPin size={15} /> {area > 0 ? `${area.toFixed(2)} hectares` : 'No boundary selected'}
              {geometry && ` · ${geometry.coordinates[0].length - 1} boundary points`}
            </span>
            <label className="upload-button">
              <Upload size={15} /> Upload GeoJSON
              <input type="file" accept=".geojson,.json,application/geo+json,application/json" onChange={(event) => event.target.files?.[0] && uploadGeoJson(event.target.files[0])} />
            </label>
          </div>
        </article>

        <aside className="panel farm-form-card">
          <h2>Farm details</h2>
          <label>Farm name<input value={name} onChange={(event) => setName(event.target.value)} placeholder="North field" /></label>
          <label>Crop type<input value={cropType} onChange={(event) => setCropType(event.target.value)} placeholder="Rice, wheat, cotton..." /></label>
          {error && <div className="form-message error">{error}</div>}
          {status && <div className="form-message success">{status}</div>}
          <button className="primary-button" type="button" onClick={saveFarm}><Save size={16} />Save farm</button>

          <div className="saved-farms">
            <h3>Saved farms</h3>
            {farms.length === 0 ? (
              <div className="empty-state compact"><strong>No saved farms</strong><span>Draw or upload a boundary to begin.</span></div>
            ) : farms.map((farm) => (
              <div className="farm-row" key={farm.id}>
                <div><strong>{farm.name}</strong><span>{farm.cropType} · {farm.areaHectares.toFixed(2)} ha</span></div>
                <button type="button" aria-label={`Delete ${farm.name}`} onClick={() => deleteFarm(farm.id)}><Trash2 size={15} /></button>
              </div>
            ))}
          </div>
        </aside>
      </div>
    </section>
  )
}

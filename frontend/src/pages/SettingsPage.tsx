import { useEffect, useState } from 'react'
import { Satellite, ShieldCheck, Database } from 'lucide-react'
import { appConfig } from '../config'

type ProviderStatus = {
  id: string
  name: string
  collection?: string
  collections?: string[]
  configured: boolean
  available: boolean
  paid_operations_allowed?: boolean
}

export default function SettingsPage() {
  const [providers, setProviders] = useState<ProviderStatus[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    async function loadProviderData() {
      setLoading(true)
      try {
        const providerResponse = await fetch(`${appConfig.apiBaseUrl}/api/providers`)
        if (!providerResponse.ok) throw new Error(`Provider status returned ${providerResponse.status}`)
        const providerData = await providerResponse.json() as { providers: ProviderStatus[] }
        if (active) setProviders(providerData.providers)
      } catch (loadError) {
        if (active) setError(loadError instanceof Error ? loadError.message : 'Provider status could not be loaded.')
      } finally {
        if (active) setLoading(false)
      }
    }
    void loadProviderData()
    return () => { active = false }
  }, [])

  return (
    <section className="page-card">
      <p className="page-eyebrow">Application</p>
      <h1>Settings</h1>
      <p className="page-description">Free public STAC satellite provider configuration and availability.</p>

      {error && <div className="form-message error imagery-message">{error}</div>}
      {loading && <p className="page-description">Checking provider connectivity...</p>}

      <div className="provider-grid">
        {providers.map((provider) => (
          <article className="provider-card" key={provider.id}>
            <div className="provider-card-heading">
              <span className="provider-icon">
                {provider.id === 'planetary-computer' ? <Satellite size={19} /> : <Database size={19} />}
              </span>
              <div>
                <strong>{provider.name}</strong>
                <span>
                  {provider.id === 'earth-search'
                    ? 'Sentinel-2 L2A public catalog'
                    : provider.id === 'planetary-computer'
                      ? 'Sentinel-2, Landsat & HLS public STAC'
                      : 'Optional provider'}
                </span>
              </div>
            </div>
            <div className="provider-status-row">
              <span className={provider.available ? 'status-enabled' : 'status-disabled'}>
                {provider.available ? 'Available' : provider.configured ? 'Unavailable' : 'Unconfigured'}
              </span>
              {provider.paid_operations_allowed === false && (
                <span className="safe-mode"><ShieldCheck size={14} /> Disabled</span>
              )}
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}

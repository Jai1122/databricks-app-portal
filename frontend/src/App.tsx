import { useEffect, useState } from 'react'
import './App.css'
import { getJson } from './api'
import { AgentsPage } from './AgentsPage'
import { DataPage } from './DataPage'

type Me = { header_email: string | null; sql_user: string }
type Section = 'data' | 'agents'

function App() {
  const [me, setMe] = useState<Me | null>(null)
  const [section, setSection] = useState<Section>(() => (location.hash === '#agents' ? 'agents' : 'data'))

  useEffect(() => { getJson<Me>('/api/me').then(setMe).catch(() => setMe(null)) }, [])
  useEffect(() => { history.replaceState(null, '', `#${section}`) }, [section])

  return (
    <main className="page">
      <header className="app-header">
        <div>
          <h1>Data Observability Portal</h1>
          <p className="muted">
            Signed in as <strong>{me?.sql_user ?? '…'}</strong>
            {me && !me.header_email && ' (local dev — no proxy header)'}
          </p>
        </div>
        <nav className="tabs" aria-label="Portal sections">
          <button className={section === 'data' ? 'active' : ''} onClick={() => setSection('data')}>Data</button>
          <button className={section === 'agents' ? 'active' : ''} onClick={() => setSection('agents')}>Agents</button>
        </nav>
      </header>

      {section === 'data' ? <DataPage /> : <AgentsPage />}
    </main>
  )
}

export default App

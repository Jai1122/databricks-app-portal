import { useEffect, useState } from 'react'
import { getJson } from './api'
import { DataTable, type Row } from './DataTable'

type Tab = 'schema' | 'lineage' | 'quality'

function SchemaTab({ name }: { name: string }) {
  const [data, setData] = useState<{ columns: Row[]; constraints: Row[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { getJson<typeof data>(`/api/schema?name=${name}`).then(setData).catch((e) => setError(String(e))) }, [name])
  if (error) return <pre className="error">{error}</pre>
  if (!data) return <p className="muted">Loading schema…</p>
  return (
    <>
      <h3>Columns</h3>
      <DataTable rows={data.columns} highlight={(r) => r.pii !== null} />
      <p className="muted">Highlighted rows are tagged as PII.</p>
      <h3>Constraints</h3>
      <DataTable rows={data.constraints} />
    </>
  )
}

function LineageTab({ name }: { name: string }) {
  const [data, setData] = useState<{ upstream: Row[]; downstream: Row[]; column_lineage: Row[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { getJson<typeof data>(`/api/lineage?name=${name}`).then(setData).catch((e) => setError(String(e))) }, [name])
  if (error) return <pre className="error">{error}</pre>
  if (!data) return <p className="muted">Loading lineage…</p>
  return (
    <>
      <h3>Upstream (where the data comes from)</h3>
      <DataTable rows={data.upstream} />
      <h3>Downstream — impact (what breaks if this changes)</h3>
      <DataTable rows={data.downstream} />
      <h3>Column lineage (direct sources)</h3>
      <DataTable rows={data.column_lineage} />
    </>
  )
}

function QualityTab({ name }: { name: string }) {
  const [data, setData] = useState<{ enabled: boolean; profiled_at?: string; row_count?: number; columns?: Row[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { getJson<typeof data>(`/api/quality?name=${name}`).then(setData).catch((e) => setError(String(e))) }, [name])
  if (error) return <pre className="error">{error}</pre>
  if (!data) return <p className="muted">Loading quality metrics…</p>
  if (!data.enabled) return <p className="muted">Data profiling is not enabled for this table.</p>
  return (
    <>
      <p className="muted">
        {data.row_count} rows · last profiled {data.profiled_at} · distinct counts are approximate
      </p>
      <DataTable
        rows={(data.columns ?? []).map(({ profiled_at: _p, ...rest }) => rest)}
        highlight={(r) => Number(r.percent_null) > 5}
      />
      <p className="muted">Highlighted rows have more than 5% nulls.</p>
    </>
  )
}

export function DataPage() {
  const [assets, setAssets] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('schema')

  useEffect(() => {
    getJson<Row[]>('/api/catalog').then(setAssets).catch((e) => setError(String(e)))
  }, [])

  const fullName = (r: Row) => `${r.catalog}.${r.schema}.${r.name}`

  return (
    <>
      {error && <pre className="error">{error}</pre>}
      <section>
        <h2>Data sources ({assets.length})</h2>
        <p className="muted">Click a row to see its schema contract, lineage and quality.</p>
        <div className="table-wrap">
          <table>
            <thead><tr><th>asset</th><th>type</th><th>owner</th><th>description</th><th>tags</th></tr></thead>
            <tbody>
              {assets.map((r) => (
                <tr key={fullName(r)} className={`clickable ${selected === fullName(r) ? 'selected' : ''}`}
                    onClick={() => { setSelected(fullName(r)); setTab('schema') }}>
                  <td><code>{fullName(r)}</code></td>
                  <td>{String(r.type)}</td>
                  <td>{String(r.owner)}</td>
                  <td>{String(r.description ?? '—')}</td>
                  <td>{String(r.tags || '—')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {selected && (
        <section className="detail">
          <h2><code>{selected}</code></h2>
          <nav className="tabs">
            {(['schema', 'lineage', 'quality'] as Tab[]).map((t) => (
              <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
                {t === 'schema' ? 'Schema contract' : t === 'lineage' ? 'Lineage & impact' : 'Data quality'}
              </button>
            ))}
          </nav>
          {tab === 'schema' && <SchemaTab name={selected} />}
          {tab === 'lineage' && <LineageTab name={selected} />}
          {tab === 'quality' && <QualityTab name={selected} />}
        </section>
      )}
    </>
  )
}

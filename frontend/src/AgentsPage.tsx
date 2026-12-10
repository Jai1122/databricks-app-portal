import { Fragment, useCallback, useEffect, useState } from 'react'
import { getJson, sendJson } from './api'

type AgentSummary = { space_id: string; title: string; description: string | null; updated: string | null; has_access: boolean }
type ExampleSQL = { question: string; sql: string }
type Config = { tables: string[]; instructions: string; example_sqls: ExampleSQL[]; join_count: number }
type AgentDetail = {
  space_id: string; title: string; description: string | null; updated: string | null
  folder: string | null; can_edit: boolean; etag: string | null; config: Config | null
}
type Version = { version: number; title: string; author: string; comment: string; source: string; created_at: string }
type FormValues = { title: string; description: string; tables: string; instructions: string; example_sqls: ExampleSQL[]; comment: string }
type SaveResult = { space_id: string; warnings: string[] }

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : '—')

// ----------------------------------------------------------------------
// Create / edit form
// ----------------------------------------------------------------------
function AgentForm({ initial, submitLabel, onSubmit, onCancel }: {
  initial: FormValues
  submitLabel: string
  onSubmit: (v: FormValues) => Promise<void>
  onCancel: () => void
}) {
  const [v, setV] = useState<FormValues>(initial)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const set = (patch: Partial<FormValues>) => setV((old) => ({ ...old, ...patch }))
  const setSql = (i: number, patch: Partial<ExampleSQL>) =>
    set({ example_sqls: v.example_sqls.map((e, j) => (j === i ? { ...e, ...patch } : e)) })

  const submit = async (ev: React.FormEvent) => {
    ev.preventDefault()
    setSaving(true); setError(null)
    try { await onSubmit(v) } catch (e) { setError(String(e)) } finally { setSaving(false) }
  }

  return (
    <form className="agent-form" onSubmit={submit}>
      <label htmlFor="f-title">Name</label>
      <input id="f-title" required value={v.title} onChange={(e) => set({ title: e.target.value })} />

      <label htmlFor="f-desc">Description <span className="muted">(required — shown to everyone browsing agents)</span></label>
      <textarea id="f-desc" required rows={2} value={v.description} onChange={(e) => set({ description: e.target.value })} />

      <label htmlFor="f-tables">Tables <span className="muted">(one catalog.schema.table per line)</span></label>
      <textarea id="f-tables" required rows={4} className="mono" value={v.tables} onChange={(e) => set({ tables: e.target.value })} />

      <label htmlFor="f-ins">Instructions <span className="muted">(business rules and definitions, e.g. what "revenue" means)</span></label>
      <textarea id="f-ins" rows={6} value={v.instructions} onChange={(e) => set({ instructions: e.target.value })} />

      <fieldset>
        <legend>Example questions with verified SQL</legend>
        {v.example_sqls.map((e, i) => (
          <div key={i} className="example">
            <input aria-label={`Question ${i + 1}`} placeholder="Question" value={e.question}
                   onChange={(ev) => setSql(i, { question: ev.target.value })} />
            <textarea aria-label={`SQL ${i + 1}`} rows={3} className="mono" placeholder="SELECT ..." value={e.sql}
                      onChange={(ev) => setSql(i, { sql: ev.target.value })} />
            <button type="button" className="link" onClick={() => set({ example_sqls: v.example_sqls.filter((_, j) => j !== i) })}>
              Remove
            </button>
          </div>
        ))}
        <button type="button" onClick={() => set({ example_sqls: [...v.example_sqls, { question: '', sql: '' }] })}>
          + Add example
        </button>
      </fieldset>

      <label htmlFor="f-comment">Change note <span className="muted">(saved in the version history)</span></label>
      <input id="f-comment" value={v.comment} placeholder="e.g. Added PII rule" onChange={(e) => set({ comment: e.target.value })} />

      {error && <pre className="error">{error}</pre>}
      <div className="actions">
        <button type="submit" className="primary" disabled={saving}>{saving ? 'Saving…' : submitLabel}</button>
        <button type="button" onClick={onCancel} disabled={saving}>Cancel</button>
      </div>
    </form>
  )
}

const toBody = (v: FormValues, etag?: string | null) => ({
  title: v.title.trim(),
  description: v.description.trim(),
  tables: v.tables.split('\n').map((t) => t.trim()).filter(Boolean),
  instructions: v.instructions,
  example_sqls: v.example_sqls.filter((e) => e.question.trim() && e.sql.trim()),
  comment: v.comment.trim(),
  etag: etag ?? undefined,
})

// ----------------------------------------------------------------------
// Version history
// ----------------------------------------------------------------------
function Versions({ agent, refreshKey, onRestored }: { agent: AgentDetail; refreshKey: number; onRestored: (w: string[]) => void }) {
  const [versions, setVersions] = useState<Version[] | null>(null)
  const [viewing, setViewing] = useState<{ version: number; config: Config } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<number | null>(null)

  useEffect(() => {
    setVersions(null)
    getJson<Version[]>(`/api/agents/${agent.space_id}/versions`).then(setVersions).catch((e) => setError(String(e)))
  }, [agent.space_id, refreshKey])

  const view = async (version: number) => {
    if (viewing?.version === version) { setViewing(null); return }
    try {
      const d = await getJson<{ config: Config }>(`/api/agents/${agent.space_id}/versions/${version}`)
      setViewing({ version, config: d.config })
    } catch (e) { setError(String(e)) }
  }

  const restore = async (version: number) => {
    if (!window.confirm(`Restore version ${version}? This creates a new version; nothing is lost. Changes apply to new chats only.`)) return
    setBusy(version); setError(null)
    try {
      const r = await sendJson<SaveResult>('POST', `/api/agents/${agent.space_id}/versions/${version}/restore`, { etag: agent.etag })
      setViewing(null)
      onRestored(r.warnings)
    } catch (e) { setError(String(e)) } finally { setBusy(null) }
  }

  if (error) return <pre className="error">{error}</pre>
  if (!versions) return <p className="muted">Loading versions…</p>
  if (!versions.length) return <p className="muted">No versions yet. The first save through the portal creates one.</p>
  const latest = versions[0].version

  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>version</th><th>when</th><th>who</th><th>note</th><th></th></tr></thead>
        <tbody>
          {versions.map((ver) => (
            <Fragment key={ver.version}>
              <tr>
                <td>v{ver.version}{ver.version === latest && <span className="badge ok">current</span>}</td>
                <td>{when(ver.created_at)}</td>
                <td>{ver.author}</td>
                <td>{ver.comment}{ver.source === 'external' && <span className="badge warn">outside portal</span>}</td>
                <td className="nowrap">
                  <button className="link" onClick={() => view(ver.version)}>{viewing?.version === ver.version ? 'Hide' : 'View'}</button>
                  {ver.version !== latest && (
                    <button className="link" disabled={busy !== null} onClick={() => restore(ver.version)}>
                      {busy === ver.version ? 'Restoring…' : 'Restore'}
                    </button>
                  )}
                </td>
              </tr>
              {viewing?.version === ver.version && (
                <tr><td colSpan={5}><ConfigView config={viewing.config} /></td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ConfigView({ config }: { config: Config }) {
  return (
    <div className="config">
      <h4>Tables</h4>
      <ul>{config.tables.map((t) => <li key={t}><code>{t}</code></li>)}</ul>
      <h4>Instructions</h4>
      <pre>{config.instructions || '—'}</pre>
      <h4>Example SQL ({config.example_sqls.length})</h4>
      {config.example_sqls.map((e, i) => (
        <div key={i}><p><strong>{e.question}</strong></p><pre>{e.sql}</pre></div>
      ))}
      {config.join_count > 0 && <p className="muted">{config.join_count} join definition(s) set in Databricks (kept as-is).</p>}
    </div>
  )
}

// ----------------------------------------------------------------------
// Agent detail
// ----------------------------------------------------------------------
function AgentView({ spaceId, onChanged, onDeleted }: { spaceId: string; onChanged: () => void; onDeleted: () => void }) {
  const [agent, setAgent] = useState<AgentDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [warnings, setWarnings] = useState<string[]>([])
  const [message, setMessage] = useState<string | null>(null)
  const [versionsKey, setVersionsKey] = useState(0)

  const load = useCallback(() => {
    setError(null)
    getJson<AgentDetail>(`/api/agents/${spaceId}`).then(setAgent).catch((e) => setError(String(e)))
  }, [spaceId])
  useEffect(() => { setAgent(null); setEditing(false); setWarnings([]); setMessage(null); load() }, [load])

  if (error) return <p className="muted">You don't have access to this agent. Ask its owner to share it with you (Can View or higher).</p>
  if (!agent) return <p className="muted">Loading agent…</p>

  const afterSave = (msg: string, w: string[]) => {
    setEditing(false); setWarnings(w); setMessage(msg); setVersionsKey((k) => k + 1); load(); onChanged()
  }

  const del = async () => {
    if (!window.confirm(`Delete "${agent.title}"? It moves to the Databricks trash. Its version history is kept.`)) return
    try { await sendJson('DELETE', `/api/agents/${spaceId}`); onDeleted() } catch (e) { setMessage(String(e)) }
  }

  return (
    <section className="detail">
      <h2>{agent.title}</h2>
      <p>{agent.description || <span className="muted">No description</span>}</p>
      <p className="muted">Updated {when(agent.updated)} · folder {agent.folder ?? '—'}</p>
      {message && <p className="notice">{message}</p>}
      {warnings.length > 0 && (
        <div className="warn-box"><strong>PII warnings</strong><ul>{warnings.map((w) => <li key={w}>{w}</li>)}</ul></div>
      )}

      {!agent.can_edit && (
        <p className="muted">You can use this agent, but you need <strong>Can Edit</strong> to see or change its configuration and history.</p>
      )}

      {agent.can_edit && agent.config && !editing && (
        <>
          <div className="actions">
            <button className="primary" onClick={() => { setEditing(true); setMessage(null) }}>Edit</button>
            <button onClick={del}>Delete</button>
          </div>
          <ConfigView config={agent.config} />
          <h3>Version history</h3>
          <p className="muted">Changes apply to new conversations only.</p>
          <Versions agent={agent} refreshKey={versionsKey}
                    onRestored={(w) => afterSave('Restored. A new version was added to the history.', w)} />
        </>
      )}

      {agent.can_edit && agent.config && editing && (
        <AgentForm
          submitLabel="Save as new version"
          initial={{
            title: agent.title, description: agent.description ?? '', tables: agent.config.tables.join('\n'),
            instructions: agent.config.instructions, example_sqls: agent.config.example_sqls, comment: '',
          }}
          onCancel={() => setEditing(false)}
          onSubmit={async (v) => {
            const r = await sendJson<SaveResult>('PUT', `/api/agents/${spaceId}`, toBody(v, agent.etag))
            afterSave('Saved. A new version was added to the history.', r.warnings)
          }}
        />
      )}
    </section>
  )
}

// ----------------------------------------------------------------------
// Page
// ----------------------------------------------------------------------
export function AgentsPage() {
  const [agents, setAgents] = useState<AgentSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)

  const load = useCallback(() => {
    getJson<AgentSummary[]>('/api/agents').then(setAgents).catch((e) => setError(String(e)))
  }, [])
  useEffect(load, [load])

  return (
    <>
      {error && <pre className="error">{error}</pre>}
      <section>
        <div className="row-between">
          <h2>Genie Agents ({agents?.length ?? '…'})</h2>
          <button className="primary" onClick={() => { setCreating(true); setSelected(null) }}>+ New agent</button>
        </div>
        <p className="muted">Everyone can browse agents. Details and configuration depend on your access.</p>
        {!agents ? <p className="muted">Loading agents…</p> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>agent</th><th>description</th><th>updated</th><th>access</th></tr></thead>
              <tbody>
                {agents.map((a) => (
                  <tr key={a.space_id} className={`clickable ${selected === a.space_id ? 'selected' : ''}`}
                      onClick={() => { setSelected(a.space_id); setCreating(false) }}>
                    <td><strong>{a.title}</strong></td>
                    <td>{a.description || <span className="muted">—</span>}</td>
                    <td className="nowrap">{when(a.updated)}</td>
                    <td>{a.has_access ? <span className="badge ok">has access</span> : <span className="badge">no access</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {creating && (
        <section className="detail">
          <h2>New Genie Agent</h2>
          <p className="muted">The agent is created as you, so you become its manager.</p>
          <AgentForm
            submitLabel="Create agent"
            initial={{ title: '', description: '', tables: '', instructions: '', example_sqls: [], comment: 'Created' }}
            onCancel={() => setCreating(false)}
            onSubmit={async (v) => {
              const r = await sendJson<SaveResult>('POST', '/api/agents', toBody(v))
              setCreating(false); load(); setSelected(r.space_id)
              if (r.warnings.length) window.alert(`Created with PII warnings:\n\n${r.warnings.join('\n')}`)
            }}
          />
        </section>
      )}

      {selected && !creating && (
        <AgentView spaceId={selected} onChanged={load} onDeleted={() => { setSelected(null); load() }} />
      )}
    </>
  )
}

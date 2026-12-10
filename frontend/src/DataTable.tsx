export type Row = Record<string, unknown>

/** Renders any list of rows as a table (columns = keys of the first row). */
export function DataTable({ rows, highlight }: { rows: Row[]; highlight?: (r: Row) => boolean }) {
  if (!rows.length) return <p className="muted">No rows.</p>
  const columns = Object.keys(rows[0])
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className={highlight?.(r) ? 'warn' : ''}>
              {columns.map((c) => <td key={c}>{r[c] === null || r[c] === undefined ? '—' : String(r[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

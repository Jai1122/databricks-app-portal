/** Tiny fetch helpers. Errors carry the backend's `detail` message. */
async function handle<T>(res: Response, url: string): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not JSON */
    }
    throw new Error(`${detail} (${res.status} ${url})`)
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

export async function getJson<T>(url: string): Promise<T> {
  return handle<T>(await fetch(url), url)
}

export async function sendJson<T>(method: 'POST' | 'PUT' | 'DELETE', url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return handle<T>(res, url)
}

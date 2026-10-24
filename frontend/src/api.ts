const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export async function checkApiHealth(): Promise<void> {
  const response = await fetch(`${apiBaseUrl}/api/health`, {
    signal: AbortSignal.timeout(5000),
  })

  if (!response.ok) throw new Error(`API returned ${response.status}`)

  const data: unknown = await response.json()
  if (
    typeof data !== 'object' ||
    data === null ||
    !('status' in data) ||
    data.status !== 'ok'
  ) {
    throw new Error('Unexpected API health response')
  }
}

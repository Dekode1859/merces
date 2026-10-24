import { useState } from 'react'
import { checkApiHealth } from './api'

function App() {
  const [status, setStatus] = useState('Not checked')
  const [checking, setChecking] = useState(false)

  async function checkConnection() {
    setChecking(true)
    setStatus('Checking…')
    try {
      await checkApiHealth()
      setStatus('API connected')
    } catch {
      setStatus('Cannot reach the API. Start the backend, then try again.')
    } finally {
      setChecking(false)
    }
  }

  return (
    <main>
      <h1>Invoice Management System</h1>
      <p>The project starter is ready for development.</p>
      <p>Invoice workflows, authentication, and storage are not implemented yet.</p>
      <button onClick={checkConnection} disabled={checking}>
        Check API connection
      </button>
      <p role="status">{status}</p>
    </main>
  )
}

export default App

import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { MantineProvider, type MantineColorSchemeManager } from '@mantine/core'
import '@mantine/core/styles.css'
import './index.css'
import App from './App.tsx'
import { theme } from './theme'

// Account preferences come from the API; never persist one account's theme globally.
const colorSchemeManager: MantineColorSchemeManager = {
  get: (defaultValue) => defaultValue,
  set: () => {}, subscribe: () => {}, unsubscribe: () => {}, clear: () => {},
};

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MantineProvider theme={theme} defaultColorScheme="auto" colorSchemeManager={colorSchemeManager}>
      <App />
    </MantineProvider>
  </StrictMode>,
)

import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import { configureServiceWorker } from './serviceWorker'
import { installPlaybackReportFlush } from './lib/playbackReport'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)

window.addEventListener('load', () => void configureServiceWorker())
// AUD-19: eventos de reprodução que ficaram da última visita e envio ao fechar.
installPlaybackReportFlush()

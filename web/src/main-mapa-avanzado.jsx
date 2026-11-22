import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './lt/lt.css';
import MapaAvanzadoPage from './pages/MapaAvanzadoPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <MapaAvanzadoPage />
  </StrictMode>
);

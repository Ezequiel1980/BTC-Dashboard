import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './lt/lt.css';
import './lt/mapa-pro.css';
import MapaProPage from './pages/MapaProPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <MapaProPage />
  </StrictMode>
);

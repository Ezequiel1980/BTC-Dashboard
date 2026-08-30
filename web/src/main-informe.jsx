import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import InformePage from './pages/InformePage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <InformePage />
  </StrictMode>
);

import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './lt/lt.css';
import InvestigacionPage from './pages/InvestigacionPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <InvestigacionPage />
  </StrictMode>
);

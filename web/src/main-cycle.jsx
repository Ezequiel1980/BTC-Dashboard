import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import CyclePage from './pages/CyclePage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <CyclePage />
  </StrictMode>
);

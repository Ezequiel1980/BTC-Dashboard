import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import QuantPage from './pages/QuantPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <QuantPage />
  </StrictMode>
);

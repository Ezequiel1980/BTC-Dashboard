import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import WhalesPage from './pages/WhalesPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <WhalesPage />
  </StrictMode>
);

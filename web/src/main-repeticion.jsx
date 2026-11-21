import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './lt/lt.css';
import RepeticionPage from './pages/RepeticionPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <RepeticionPage />
  </StrictMode>
);

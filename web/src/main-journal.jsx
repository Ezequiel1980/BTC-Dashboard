import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './lt/lt.css';
import JournalPage from './pages/JournalPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <JournalPage />
  </StrictMode>
);

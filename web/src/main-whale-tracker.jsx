import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import WhaleTrackerPage from './pages/WhaleTrackerPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <WhaleTrackerPage />
  </StrictMode>
);

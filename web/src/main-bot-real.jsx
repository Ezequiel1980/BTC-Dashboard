import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import './lt/lt.css';
import BotPage from './pages/BotPage.jsx';

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BotPage real />
  </StrictMode>
);

/** Íconos de trazo del diseño nuevo (24x24, currentColor). Decorativos: van con aria-hidden. */
const PATHS = {
  waves: 'M3 9c2-2 4-2 6 0s4 2 6 0 4-2 6 0M3 15c2-2 4-2 6 0s4 2 6 0 4-2 6 0',
  link: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
  coins: 'M3 7c0-1.7 2.7-3 6-3s6 1.3 6 3-2.7 3-6 3-6-1.3-6-3zM3 7v5c0 1.7 2.7 3 6 3s6-1.3 6-3V7M15 10.5c3.4.2 6 1.4 6 3s-2.7 3-6 3',
  target: 'M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z',
  bot: 'M5 8h14v11H5zM12 4v4M9 13h.01M15 13h.01',
  flask: 'M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.8 3h10.4a2 2 0 0 0 1.8-3l-5-9V3',
  menu: 'M4 7h16M4 12h16M4 17h16',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2',
  warn: 'M12 4l9 16H3zM12 10v4M12 17h.01',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4',
  layers: 'M12 4l9 5-9 5-9-5zM3 14l9 5 9-5',
};

export default function LtIcon({ name, small = false }) {
  return (
    <svg className={`lt-icon${small ? ' lt-icon--sm' : ''}`} viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name] || PATHS.target} />
    </svg>
  );
}

import React from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { App, RenderBoundary } from './app/App';
import './styles/reference/index.css';
import './app/application.css';
import './features/episode/episode.css';
const client = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, staleTime: 3000, refetchOnWindowFocus: true },
    mutations: { retry: false },
  },
});
createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <RenderBoundary>
      <QueryClientProvider client={client}>
        <App />
      </QueryClientProvider>
    </RenderBoundary>
  </React.StrictMode>,
);

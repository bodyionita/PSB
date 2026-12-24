import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { domAnimation, LazyMotion, MotionConfig } from 'framer-motion';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { CupaApp } from './CupaApp';
import './cupa.css';

const root = document.getElementById('cupa-root');
if (!root) throw new Error('Root element #cupa-root not found');

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={new QueryClient()}>
      <LazyMotion features={domAnimation} strict>
        <MotionConfig reducedMotion="user">
          <CupaApp />
        </MotionConfig>
      </LazyMotion>
    </QueryClientProvider>
  </StrictMode>,
);

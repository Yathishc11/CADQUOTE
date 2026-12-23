import { lazy, Suspense } from 'react';
import { Route, Routes } from 'react-router-dom';
import LabIndex from './LabIndex';

// Each concept is its own chunk: opening one never downloads the others.
const ConceptFuture = lazy(() => import('./ConceptFuture'));
const ConceptMinimal = lazy(() => import('./ConceptMinimal'));
const ConceptInteractive = lazy(() => import('./ConceptInteractive'));
const ConceptBold = lazy(() => import('./ConceptBold'));
const ConceptInvestor = lazy(() => import('./ConceptInvestor'));

const Loading = () => (
  <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', font: '500 14px system-ui, sans-serif', color: '#667085' }}>
    Loading concept…
  </div>
);

/** Prototype environment: mounted at /lab/*, unlinked from the product, noindex. */
export default function LabRoutes() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route index element={<LabIndex />} />
        <Route path="future" element={<ConceptFuture />} />
        <Route path="minimal" element={<ConceptMinimal />} />
        <Route path="interactive" element={<ConceptInteractive />} />
        <Route path="bold" element={<ConceptBold />} />
        <Route path="investor" element={<ConceptInvestor />} />
        <Route path="*" element={<LabIndex />} />
      </Routes>
    </Suspense>
  );
}

/*
 * Kind: component
 * Purpose: the mandatory banner shown above every material view (Material_Bottlenecks, Component_Traceability, any material sheet).
 *          The text comes from GET /policy (material_banner); a built-in copy of the same sentence covers the moment before it loads.
 * Used by: SheetViewer, RunKpis (material block), CompareTables (material bottlenecks).
 */
import { useAppData } from '../hooks/useAppData';

export function MaterialBanner({ text }: { text?: string }) {
  const { materialBanner } = useAppData();
  return (
    <p className="material-banner" role="note" data-testid="material-banner">
      {text ?? materialBanner}
    </p>
  );
}

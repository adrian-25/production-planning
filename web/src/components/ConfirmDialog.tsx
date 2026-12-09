/*
 * Kind: component
 * Purpose: the confirm step for every destructive or approving action (approve, apply, reject, decline, start a run).
 *          Shows what will happen, a Confirm and a Cancel button, and a busy state while the request runs.
 * Used by: ApprovalCard, ChangesScreen, StartRunForm.
 */
import type { ReactNode } from 'react';
import { XButton, XDialog } from '../ui';

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
  busy?: boolean;
  confirmDisabled?: boolean;
}

export function ConfirmDialog({ open, title, children, confirmLabel, onConfirm, onCancel, busy = false, confirmDisabled = false }: ConfirmDialogProps) {
  return (
    <XDialog
      open={open}
      title={title}
      onClose={onCancel}
      footer={
        <>
          <XButton variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </XButton>
          <XButton onClick={onConfirm} loading={busy} disabled={confirmDisabled} data-testid="confirm-dialog-confirm">
            {confirmLabel}
          </XButton>
        </>
      }
    >
      {children}
    </XDialog>
  );
}

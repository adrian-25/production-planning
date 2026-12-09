/*
 * Kind: UI adapter component (no shared-ui equivalent yet; to be proposed upstream)
 * Purpose: a bare <button> that passes its ref and every event handler through, for controls that draw their own face and handle
 *          pointer events themselves (the draggable assistant bot). It adds no styling.
 * Used by: BotLauncher.
 */
import { forwardRef, type ButtonHTMLAttributes } from 'react';

export type XIconButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { 'data-testid'?: string };

export const XIconButton = forwardRef<HTMLButtonElement, XIconButtonProps>(function XIconButton({ type = 'button', ...rest }, ref) {
  return <button ref={ref} type={type} {...rest} />;
});

/*
 * Kind: UI adapter entry point
 * Purpose: the single import path for UI parts. Screens import from here only (never from a file inside this folder),
 *          so replacing the adapter with @godrej-consumer-products-gcpl/shared-ui is a change to this folder alone.
 * Used by: screens and components.
 */
import './ui.css';

export { XButton, type XButtonProps } from './XButton';
export { XIconButton, type XIconButtonProps } from './XIconButton';
export { XInput, type XInputProps } from './XInput';
export { XSelect, type XSelectProps, type XSelectOption } from './XSelect';
export { XTextArea, type XTextAreaProps } from './XTextArea';
export { XTable, type XTableProps, type XColumn } from './XTable';
export { XCard, type XCardProps } from './XCard';
export { XDialog, type XDialogProps } from './XDialog';
export { XTabs, type XTabsProps, type XTab } from './XTabs';
export { XToastProvider, useToast, type ToastApi, type ToastTone } from './XToast';
export { XBadge, type XBadgeProps, type BadgeTone } from './XBadge';
export { XSpinner, type XSpinnerProps } from './XSpinner';
export { XPageTitle, type XPageTitleProps } from './XPageTitle';

import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ConfirmDialog } from './ConfirmDialog';

describe('ConfirmDialog', () => {
  it('validates required input and invokes onConfirm with trimmed text', () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Mark Submitted Manually"
        description="Enter external submission proof."
        confirmLabel="Record Submission"
        inputLabel="Confirmation note"
        requireInput
        onConfirm={onConfirm}
        onCancel={onCancel}
      />,
    );

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');

    fireEvent.click(screen.getByRole('button', { name: 'Record Submission' }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Please enter the required confirmation details.',
    );
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('Confirmation note'), {
      target: { value: '  Portal receipt #99  ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Record Submission' }));
    expect(onConfirm).toHaveBeenCalledWith('Portal receipt #99', '');
  });

  it('closes on Escape key press', () => {
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Confirm Action"
        description="Are you sure?"
        onConfirm={vi.fn()}
        onCancel={onCancel}
      />,
    );
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

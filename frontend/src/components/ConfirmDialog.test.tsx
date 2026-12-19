import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ConfirmDialog } from './ConfirmDialog';

describe('ConfirmDialog', () => {
  it('focuses the safe action, cycles keyboard focus and restores focus when closed', () => {
    const props = { title: 'Remove profile', tone: 'danger' as const, description: 'Remove saved data.',
      onCancel: vi.fn(), onConfirm: vi.fn() };
    const content = (open: boolean) => (
      <><button>Open</button><ConfirmDialog {...props} open={open} /></>
    );
    const { rerender } = render(content(false));
    const opener = screen.getByRole('button', { name: 'Open' });
    opener.focus();
    rerender(content(true));
    const cancel = screen.getByRole('button', { name: 'Cancel' });
    expect(cancel).toHaveFocus();
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(screen.getByRole('button', { name: 'Confirm' })).toHaveFocus();
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(cancel).toHaveFocus();
    rerender(content(false));
    expect(opener).toHaveFocus();
  });

  it('validates required input and invokes onConfirm with trimmed text', async () => {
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
    await waitFor(() => {
      expect(onConfirm).toHaveBeenCalledWith('Portal receipt #99', '');
    });
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Record Submission' })).not.toBeDisabled();
    });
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

import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import TocValidatorTable from '../components/admin/TocValidatorTable';

test('the column filter opens outside the scrolling table and can be closed', () => {
  const onFilterClick = vi.fn();
  const onCloseFilter = vi.fn();
  const props = {
    documents: [],
    results: new Map(),
    changedIds: new Set<string>(),
    selectedIds: new Set<string>(),
    approvedIds: new Set<string>(),
    onToggle: vi.fn(),
    onTogglePage: vi.fn(),
    allOnPageSelected: false,
    onOpenMetadata: vi.fn(),
    onOpenToc: vi.fn(),
    columnFilters: {},
    filterPosition: { top: 20, left: 160 },
    onFilterClick,
    onApplyFilter: vi.fn(),
    onClearFilter: vi.fn(),
    hasActiveFilter: () => false,
    getCategoricalOptions: () => [],
    onCloseFilter,
  };
  const { rerender } = render(<TocValidatorTable {...props} activeFilterColumn={null} />);
  const scrollArea = screen.getByRole('table').parentElement;
  expect(scrollArea).toHaveClass('admin-table-scroll');

  fireEvent.click(screen.getByRole('button', { name: 'Filter title' }));
  expect(onFilterClick).toHaveBeenCalledWith('title', expect.anything());

  rerender(<TocValidatorTable {...props} activeFilterColumn="title" />);
  const close = screen.getByRole('button', { name: 'Close filter' });
  expect(scrollArea).not.toContainElement(close);
  fireEvent.click(close);
  expect(onCloseFilter).toHaveBeenCalledTimes(1);
});

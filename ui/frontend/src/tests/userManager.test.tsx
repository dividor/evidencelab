import type { Mocked } from 'vitest';
import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axios from 'axios';

// Mock config
vi.mock('../config', () => ({
  __esModule: true,
  default: '/api',
}));

// Mock useAuth
vi.mock('../hooks/useAuth', () => ({
  useAuth: () => ({
    user: { id: 'admin-1', email: 'admin@test.com', is_superuser: true },
  }),
}));

// Mock axios — note: `delete` is a JS keyword so vi.mock doesn't auto-mock it.
// We manually set it up.
vi.mock('axios');
const mockedAxios = axios as Mocked<typeof axios>;
// Ensure delete is a mock function
if (!mockedAxios.delete) {
  (mockedAxios as any).delete = vi.fn();
}

import UserManager from '../components/admin/UserManager';

const ADMIN_TEST_COM = 'admin@test.com';
const ALICE_TEST_COM = 'alice@test.com';
const TEXT_2024_01_01 = '2024-01-01';
const FAILED_TO_LOAD_USERS = 'Failed to load users';

const mockUsers = [
  {
    id: 'user-1',
    email: ALICE_TEST_COM,
    first_name: 'Alice',
    last_name: null,
    display_name: 'Alice',
    is_active: true,
    is_verified: true,
    is_superuser: false,
    created_at: TEXT_2024_01_01,
    updated_at: TEXT_2024_01_01,
  },
  {
    id: 'admin-1',
    email: ADMIN_TEST_COM,
    first_name: 'Admin',
    last_name: null,
    display_name: 'Admin',
    is_active: true,
    is_verified: true,
    is_superuser: true,
    created_at: TEXT_2024_01_01,
    updated_at: TEXT_2024_01_01,
  },
];

describe('UserManager', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedAxios.get.mockResolvedValue({ data: mockUsers });
  });

  test('shows loading state initially', () => {
    // Don't resolve the promise immediately
    mockedAxios.get.mockReturnValue(new Promise(() => {}));
    render(<UserManager />);
    expect(screen.getByRole('status', { name: 'Loading users' })).toBeInTheDocument();
  });

  test('renders user list after loading', async () => {
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(ALICE_TEST_COM)).toBeInTheDocument();
    });
    expect(screen.getByText(ADMIN_TEST_COM)).toBeInTheDocument();
  });

  test('displays user count', async () => {
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText('2 users')).toBeInTheDocument();
    });
  });

  test('displays display names', async () => {
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText('Alice')).toBeInTheDocument();
    });
  });

  test('shows delete button for non-current users only', async () => {
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(ALICE_TEST_COM)).toBeInTheDocument();
    });
    // Should have exactly one delete button (for alice, not for current admin)
    const deleteButtons = screen.getAllByText('Delete');
    expect(deleteButtons).toHaveLength(1);
  });

  test('shows error message on fetch failure', async () => {
    mockedAxios.get.mockRejectedValue(new Error('Network error'));
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(FAILED_TO_LOAD_USERS)).toBeInTheDocument();
    });
  });

  test('opens confirm modal on delete click', async () => {
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(ALICE_TEST_COM)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('Delete'));
    // The modal title appears in an h3, the confirm button also says "Delete User"
    const deleteUserElements = screen.getAllByText('Delete User');
    expect(deleteUserElements.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Permanently delete alice@test.com/)).toBeInTheDocument();
  });

  test('calls delete API and refreshes on confirm', async () => {
    mockedAxios.delete.mockResolvedValue({});
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(ALICE_TEST_COM)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Delete'));
    // Click the confirm button in the modal (the btn-danger one)
    const confirmBtn = document.querySelector('.confirm-modal-actions .btn-danger') as HTMLElement;
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(mockedAxios.delete).toHaveBeenCalledWith('/api/users/user-1');
    });
  });

  test('toggles user flag via API', async () => {
    mockedAxios.patch.mockResolvedValue({});
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(ALICE_TEST_COM)).toBeInTheDocument();
    });

    const active = screen.getByRole('checkbox', { name: 'Active: alice@test.com' });
    expect(active).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Verified: alice@test.com' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Admin: alice@test.com' })).not.toBeChecked();

    fireEvent.click(active);
    await waitFor(() => {
      expect(mockedAxios.patch).toHaveBeenCalledWith(
        '/api/users/user-1/flags',
        null,
        { params: { is_active: false } }
      );
    });
  });

  test('dismisses error on close click', async () => {
    mockedAxios.get.mockRejectedValue(new Error('fail'));
    render(<UserManager />);
    await waitFor(() => {
      expect(screen.getByText(FAILED_TO_LOAD_USERS)).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText('×'));
    expect(screen.queryByText(FAILED_TO_LOAD_USERS)).not.toBeInTheDocument();
  });
});

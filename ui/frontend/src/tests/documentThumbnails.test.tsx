import React from 'react';
import { render, screen } from '@testing-library/react';
import { DocumentsTableRow } from '../components/documents/DocumentsTableRow';
import API_BASE_URL from '../config';

// Mock all the cell components
vi.mock('../components/documents/DocumentActionsCell', () => ({
  DocumentActionsCell: () => <>Actions</>,
}));
vi.mock('../components/documents/DocumentChunksCell', () => ({
  DocumentChunksCell: () => <>Chunks</>,
}));
vi.mock('../components/documents/DocumentErrorCell', () => ({
  DocumentErrorCell: () => <>Error</>,
}));
vi.mock('../components/documents/DocumentFormatCell', () => ({
  DocumentFormatCell: () => <>Format</>,
}));
vi.mock('../components/documents/DocumentLinksCell', () => ({
  DocumentLinksCell: () => <>Links</>,
}));
vi.mock('../components/documents/DocumentMetadataCell', () => ({
  DocumentMetadataCell: () => <>Metadata</>,
}));
vi.mock('../components/documents/DocumentStatusCell', () => ({
  DocumentStatusCell: () => <>Status</>,
}));
vi.mock('../components/documents/DocumentsSummaryCell', () => ({
  DocumentsSummaryCell: () => <>Summary</>,
}));
vi.mock('../components/documents/TaxonomyCell', () => ({
  TaxonomyCell: () => <>Taxonomy</>,
}));

const IMG_DOC_TITLE_THUMBNAIL = 'img.doc-title-thumbnail';
const DOC_TITLE_THUMBNAIL_PLACEHOLDER = '.doc-title-thumbnail-placeholder';
const NO_PREVIEW = 'No preview';

describe('DocumentsTableRow - Thumbnail Functionality', () => {
  const mockProps = {
    index: 0,
    onOpenSummary: vi.fn(),
    onOpenTaxonomyModal: vi.fn(),
    onOpenToc: vi.fn(),
    onOpenMetadata: vi.fn(),
    onOpenTimeline: vi.fn(),
    onOpenLogs: vi.fn(),
    onViewChunks: vi.fn(),
    onReprocess: vi.fn(),
    onOpenQueue: vi.fn(),
    reprocessingDocId: null,
    dataSource: 'uneg',
  };

  test('shows thumbnail for indexed document', () => {
    const doc = {
      id: 'test-doc-1',
      doc_id: 'test-doc-1',
      title: 'Test Document',
      status: 'indexed',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const img = container.querySelector(IMG_DOC_TITLE_THUMBNAIL);
    expect(img).toBeInTheDocument();
    expect(img).toHaveAttribute(
      'src',
      `${API_BASE_URL}/document/test-doc-1/thumbnail?data_source=uneg`
    );
  });

  test('shows thumbnail for parsed document', () => {
    const doc = {
      id: 'test-doc-2',
      doc_id: 'test-doc-2',
      title: 'Parsed Document',
      status: 'parsed',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const img = container.querySelector(IMG_DOC_TITLE_THUMBNAIL);
    expect(img).toBeInTheDocument();
  });

  test('does NOT show thumbnail for downloaded status', () => {
    const doc = {
      id: 'test-doc-3',
      doc_id: 'test-doc-3',
      title: 'Downloaded Document',
      status: 'downloaded',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const img = container.querySelector(IMG_DOC_TITLE_THUMBNAIL);
    expect(img).not.toBeInTheDocument();

    const placeholder = container.querySelector(DOC_TITLE_THUMBNAIL_PLACEHOLDER);
    expect(placeholder).toBeInTheDocument();
    expect(placeholder).toHaveTextContent(NO_PREVIEW);
  });

  test('does NOT show thumbnail for error status', () => {
    const doc = {
      id: 'test-doc-4',
      doc_id: 'test-doc-4',
      title: 'Error Document',
      status: 'parse_error',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const img = container.querySelector(IMG_DOC_TITLE_THUMBNAIL);
    expect(img).not.toBeInTheDocument();

    const placeholder = container.querySelector(DOC_TITLE_THUMBNAIL_PLACEHOLDER);
    expect(placeholder).toBeInTheDocument();
    expect(placeholder).toHaveTextContent(NO_PREVIEW);
  });

  test('shows "No preview" placeholder when thumbnail URL exists but fails to load', () => {
    const doc = {
      id: 'test-doc-5',
      doc_id: 'test-doc-5',
      title: 'Document with Placeholder',
      status: 'indexed',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const placeholder = container.querySelector(DOC_TITLE_THUMBNAIL_PLACEHOLDER);
    expect(placeholder).toBeInTheDocument();
    expect(placeholder).toHaveTextContent(NO_PREVIEW);
  });

  test('uses doc.data_source if provided, falls back to dataSource prop', () => {
    const doc = {
      id: 'test-doc-6',
      doc_id: 'test-doc-6',
      title: 'Document with Custom Data Source',
      status: 'indexed',
      data_source: 'gcf',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} dataSource="uneg" />
        </tbody>
      </table>
    );

    const img = container.querySelector(IMG_DOC_TITLE_THUMBNAIL);
    expect(img).toHaveAttribute(
      'src',
      `${API_BASE_URL}/document/test-doc-6/thumbnail?data_source=gcf`
    );
  });

  test('handles missing doc_id gracefully', () => {
    const doc = {
      title: 'Document without ID',
      status: 'indexed',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const img = container.querySelector(IMG_DOC_TITLE_THUMBNAIL);
    expect(img).not.toBeInTheDocument();

    const placeholder = container.querySelector(DOC_TITLE_THUMBNAIL_PLACEHOLDER);
    expect(placeholder).toBeInTheDocument();
  });

  test('shows document title alongside thumbnail', () => {
    const doc = {
      id: 'test-doc-7',
      doc_id: 'test-doc-7',
      title: 'Document with Title',
      status: 'indexed',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const titleText = container.querySelector('.doc-title-text');
    expect(titleText).toBeInTheDocument();
    expect(titleText).toHaveTextContent('Document with Title');
  });

  test('shows "Untitled" for documents without title', () => {
    const doc = {
      id: 'test-doc-8',
      doc_id: 'test-doc-8',
      status: 'indexed',
    };

    const { container } = render(
      <table>
        <tbody>
          <DocumentsTableRow doc={doc} {...mockProps} />
        </tbody>
      </table>
    );

    const titleText = container.querySelector('.doc-title-text');
    expect(titleText).toBeInTheDocument();
    expect(titleText).toHaveTextContent('Untitled');
  });
});

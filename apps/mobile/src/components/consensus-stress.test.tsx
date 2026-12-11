import { fireEvent, render, screen } from '@testing-library/react-native';

import type { ValueRow } from '@/api/types';
import { ConsensusStress, ERASES_NOTE, NO_COMPARISON, stressBookLines, stressFooter, stressSummary } from '@/components/consensus-stress';
import { valueRow } from '@/test/fixtures';
import { screenStrings } from '@/test/strings';

type Stress = NonNullable<ValueRow['stress']>;
type Book = Stress['books'][number];

const BANNED = [/guarantee/i, /\block(s|ed)?\b/i, /risk[- ]free/i, /sure thing/i, /can't lose/i, /win either way/i, /\bpicks?\b/i, /profit/i];

function book(key: string, name: string, overrides: Partial<Book> = {}): Book {
  return {
    sportsbook: { key, name },
    role: 'consensus',
    last_updated: '2026-11-15T19:59:00Z',
    age_seconds: 30,
    no_vig_probability: 0.5,
    best_book_without_key: 'book_c',
    consensus_without: 0.5,
    edge_without: 0.025,
    erases: false,
    ...overrides,
  };
}

/** A row where one book drives the comparison: without Driver Book the best price no longer beats the consensus. */
const stress: Stress = {
  as_of: '2026-11-15T19:59:30Z',
  books: [
    book('book_c', 'Cedar Book', { role: 'best', best_book_without_key: 'book_a', consensus_without: 0.5, edge_without: -0.01 }),
    book('book_a', 'Northstar Sports', { age_seconds: 1200, no_vig_probability: 0.5123 }),
    book('book_b', 'Driver Book', { no_vig_probability: 0.47, consensus_without: 0.52, edge_without: -0.004, erases: true }),
    book('book_d', 'Delta Book'),
  ],
  coverage_min_books: 4,
  thin_coverage: true,
  one_book_erases: true,
  fragile: true,
};

const NOW = new Date('2026-11-15T19:59:40Z');

describe('stressSummary', () => {
  it('is null when the row carries no stress test', () => {
    expect(stressSummary(valueRow)).toBeNull();
    expect(stressSummary({ ...valueRow, stress: null })).toBeNull();
  });

  it('names each reason the comparison is fragile, from the API booleans only', () => {
    expect(stressSummary({ books_in_consensus: 3, stress })).toBe(
      'Fragile: few books, and without one book the best price no longer beats the consensus',
    );
    expect(stressSummary({ books_in_consensus: 4, stress: { ...stress, thin_coverage: false } })).toBe(
      'Fragile: without one book, the best price no longer beats the consensus',
    );
    expect(stressSummary({ books_in_consensus: 3, stress: { ...stress, one_book_erases: false } })).toBe(
      'Fragile: 3 books in the consensus, fewer than 4',
    );
    expect(stressSummary({ books_in_consensus: 4, stress: { ...stress, thin_coverage: false, one_book_erases: false } })).toBe('Fragile');
    expect(
      stressSummary({ books_in_consensus: 4, stress: { ...stress, thin_coverage: false, one_book_erases: false, fragile: false } }),
    ).toBe('The best price still beats the consensus with any one of these 4 books removed');
  });

  it('takes the threshold from the API, not from the app', () => {
    expect(stressSummary({ books_in_consensus: 5, stress: { ...stress, one_book_erases: false, coverage_min_books: 6 } })).toBe(
      'Fragile: 5 books in the consensus, fewer than 6',
    );
  });
});

describe('stressBookLines', () => {
  it('formats what the API sent for each book, and says so when no comparison is left', () => {
    const noComparison = { ...stress, books: [book('book_x', 'Xeno Book', { best_book_without_key: null, consensus_without: null, edge_without: null, erases: true })] };
    expect(stressBookLines(noComparison)[0]?.without).toBe(`Without it: ${NO_COMPARISON}`);
    const lines = stressBookLines(stress);
    expect(lines.map((line) => line.title)).toEqual([
      'Cedar Book, best price',
      'Northstar Sports, consensus',
      'Driver Book, consensus',
      'Delta Book, consensus',
    ]);
    expect(lines[0]?.without).toBe('Without it: best price at Northstar Sports, consensus 50.0%, edge −1.00%');
    expect(lines[1]?.age).toBe('Quote age 1200 s');
    expect(lines[1]?.noVig).toBe('No-vig probability 51.2%');
    expect(lines[2]?.note).toBe(ERASES_NOTE);
    expect(lines[3]?.note).toBeNull();
  });

  it('says what the lines are and are not', () => {
    expect(stressFooter(stress, NOW)).toMatch(/^Ages measured 10s ago\. /);
    expect(stressFooter(stress, NOW)).toContain('It is not a prediction.');
  });
});

describe('ConsensusStress', () => {
  it('renders nothing without a stress test', async () => {
    await render(<ConsensusStress row={valueRow} now={NOW} />);
    expect(screen.toJSON()).toBeNull();
  });

  it('is a collapsed button that opens to every book', async () => {
    await render(<ConsensusStress row={{ ...valueRow, stress }} now={NOW} />);
    const toggle = screen.getByRole('button', { name: /^Stress test: Fragile/ });
    expect(toggle.props.accessibilityState).toEqual({ expanded: false });
    expect(screen.queryByText('Driver Book, consensus')).toBeNull();

    await fireEvent.press(toggle);
    expect(screen.getByRole('button', { name: /^Stress test: Fragile/ }).props.accessibilityState).toEqual({ expanded: true });
    expect(screen.getByText('Cedar Book, best price')).toBeOnTheScreen();
    expect(screen.getByText('Driver Book, consensus')).toBeOnTheScreen();
    expect(screen.getAllByText(ERASES_NOTE)).toHaveLength(1);
    expect(screen.getByText(/It is not a prediction\.$/)).toBeOnTheScreen();
    for (const text of screenStrings()) for (const banned of BANNED) expect(text).not.toMatch(banned);
  });
});

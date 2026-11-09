// ABOUTME: Integration tests for LibraryService wired to the in-memory repository.
// ABOUTME: Covers the borrowing rules: availability, the per-member loan limit, and returns.
package dev.agenticfactory.library;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.LocalDate;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class LibraryServiceIntegrationTest {

    private static final LocalDate TODAY = LocalDate.of(2026, 3, 1);

    private LibraryService library;

    @BeforeEach
    void setUp() {
        library = new LibraryService(new InMemoryLibraryRepository());
        library.registerMember("m-1", "Ada");
        for (int i = 1; i <= 4; i++) {
            library.addBook("isbn-" + i, "Book " + i);
        }
    }

    @Test
    void borrowingCreatesAnActiveLoan() {
        Loan loan = library.borrow("m-1", "isbn-1", TODAY);

        assertEquals("isbn-1", loan.isbn());
        assertEquals(1, library.activeLoansOf("m-1").size());
    }

    @Test
    void aBookOnLoanCannotBeBorrowedAgain() {
        library.registerMember("m-2", "Grace");
        library.borrow("m-1", "isbn-1", TODAY);

        LibraryException error =
                assertThrows(LibraryException.class, () -> library.borrow("m-2", "isbn-1", TODAY));
        assertTrue(error.getMessage().contains("already on loan"));
    }

    @Test
    void aMemberCannotHoldMoreThanThreeLoans() {
        library.borrow("m-1", "isbn-1", TODAY);
        library.borrow("m-1", "isbn-2", TODAY);
        library.borrow("m-1", "isbn-3", TODAY);

        LibraryException error =
                assertThrows(LibraryException.class, () -> library.borrow("m-1", "isbn-4", TODAY));
        assertTrue(error.getMessage().contains("loan limit"));
    }

    @Test
    void returningABookMakesItAvailableAgain() {
        library.registerMember("m-2", "Grace");
        library.borrow("m-1", "isbn-1", TODAY);

        library.returnBook("isbn-1", TODAY.plusDays(3));

        assertEquals(0, library.activeLoansOf("m-1").size());
        assertEquals("m-2", library.borrow("m-2", "isbn-1", TODAY.plusDays(4)).memberId());
    }

    @Test
    void unknownMemberOrBookIsRejected() {
        assertThrows(LibraryException.class, () -> library.borrow("nobody", "isbn-1", TODAY));
        assertThrows(LibraryException.class, () -> library.borrow("m-1", "no-such-isbn", TODAY));
    }

    @Test
    void returningABookThatIsNotOnLoanIsRejected() {
        assertThrows(LibraryException.class, () -> library.returnBook("isbn-1", TODAY));
    }
}

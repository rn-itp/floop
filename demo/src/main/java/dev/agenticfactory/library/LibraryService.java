// ABOUTME: Business rules for lending books: registration, borrowing and returning.
// ABOUTME: A book has at most one active loan and a member holds at most MAX_ACTIVE_LOANS.
package dev.agenticfactory.library;

import java.time.LocalDate;
import java.util.List;

public class LibraryService {

    static final int MAX_ACTIVE_LOANS = 3;

    private final LibraryRepository repository;

    public LibraryService(LibraryRepository repository) {
        this.repository = repository;
    }

    public void registerMember(String memberId, String name) {
        repository.saveMember(memberId, name);
    }

    public void addBook(String isbn, String title) {
        repository.saveBook(isbn, title);
    }

    public Loan borrow(String memberId, String isbn, LocalDate today) {
        if (!repository.memberExists(memberId)) {
            throw new LibraryException("unknown member " + memberId);
        }
        if (!repository.bookExists(isbn)) {
            throw new LibraryException("unknown book " + isbn);
        }
        if (repository.activeLoanFor(isbn).isPresent()) {
            throw new LibraryException("book " + isbn + " is already on loan");
        }
        if (repository.activeLoansOf(memberId).size() >= MAX_ACTIVE_LOANS) {
            throw new LibraryException("member " + memberId + " reached the loan limit of " + MAX_ACTIVE_LOANS);
        }
        Loan loan = Loan.start(memberId, isbn, today);
        repository.saveLoan(loan);
        return loan;
    }

    public void returnBook(String isbn, LocalDate today) {
        if (repository.activeLoanFor(isbn).isEmpty()) {
            throw new LibraryException("book " + isbn + " is not on loan");
        }
        repository.removeLoan(isbn);
    }

    public List<Loan> activeLoansOf(String memberId) {
        return repository.activeLoansOf(memberId);
    }
}

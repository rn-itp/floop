// ABOUTME: LibraryRepository kept in memory, for tests and the CLI session.
// ABOUTME: Active loans are keyed by ISBN because a book has at most one active loan.
package dev.agenticfactory.library;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

public class InMemoryLibraryRepository implements LibraryRepository {

    private final Map<String, String> members = new HashMap<>();
    private final Map<String, String> books = new HashMap<>();
    private final Map<String, Loan> loansByIsbn = new HashMap<>();

    @Override
    public void saveMember(String memberId, String name) {
        members.put(memberId, name);
    }

    @Override
    public boolean memberExists(String memberId) {
        return members.containsKey(memberId);
    }

    @Override
    public void saveBook(String isbn, String title) {
        books.put(isbn, title);
    }

    @Override
    public boolean bookExists(String isbn) {
        return books.containsKey(isbn);
    }

    @Override
    public void saveLoan(Loan loan) {
        loansByIsbn.put(loan.isbn(), loan);
    }

    @Override
    public Optional<Loan> activeLoanFor(String isbn) {
        return Optional.ofNullable(loansByIsbn.get(isbn));
    }

    @Override
    public List<Loan> activeLoansOf(String memberId) {
        return loansByIsbn.values().stream()
                .filter(loan -> loan.memberId().equals(memberId))
                .toList();
    }

    @Override
    public void removeLoan(String isbn) {
        loansByIsbn.remove(isbn);
    }
}

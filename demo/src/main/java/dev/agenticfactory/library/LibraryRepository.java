// ABOUTME: Storage port for members, books and active loans.
// ABOUTME: LibraryService depends only on this interface.
package dev.agenticfactory.library;

import java.util.List;
import java.util.Optional;

public interface LibraryRepository {

    void saveMember(String memberId, String name);

    boolean memberExists(String memberId);

    void saveBook(String isbn, String title);

    boolean bookExists(String isbn);

    void saveLoan(Loan loan);

    Optional<Loan> activeLoanFor(String isbn);

    List<Loan> activeLoansOf(String memberId);

    void removeLoan(String isbn);
}

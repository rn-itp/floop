// ABOUTME: Unit tests for the Loan value: due date calculation and overdue detection.
// ABOUTME: Pure domain logic, no repository or service involved.
package dev.agenticfactory.library;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.LocalDate;
import org.junit.jupiter.api.Test;

class LoanTest {

    private static final LocalDate BORROWED = LocalDate.of(2026, 1, 1);

    @Test
    void dueDateIsFourteenDaysAfterBorrowing() {
        Loan loan = Loan.start("m-1", "isbn-1", BORROWED);

        assertEquals(LocalDate.of(2026, 1, 15), loan.dueDate());
    }

    @Test
    void notOverdueOnTheDueDate() {
        Loan loan = Loan.start("m-1", "isbn-1", BORROWED);

        assertFalse(loan.isOverdueOn(LocalDate.of(2026, 1, 15)));
    }

    @Test
    void overdueTheDayAfterTheDueDate() {
        Loan loan = Loan.start("m-1", "isbn-1", BORROWED);

        assertTrue(loan.isOverdueOn(LocalDate.of(2026, 1, 16)));
    }
}

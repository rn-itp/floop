// ABOUTME: A loan of one book to one member, with its due date.
// ABOUTME: Loans run for a fixed period and become overdue the day after they are due.
package dev.agenticfactory.library;

import java.time.LocalDate;

public record Loan(String memberId, String isbn, LocalDate borrowedOn, LocalDate dueDate) {

    static final int LOAN_PERIOD_DAYS = 14;

    public static Loan start(String memberId, String isbn, LocalDate borrowedOn) {
        return new Loan(memberId, isbn, borrowedOn, borrowedOn.plusDays(LOAN_PERIOD_DAYS));
    }

    public boolean isOverdueOn(LocalDate date) {
        return date.isAfter(dueDate);
    }
}

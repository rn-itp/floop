// ABOUTME: Line-based command interface to the library: one command per input line.
// ABOUTME: Commands: member, book, borrow, return, loans. Errors are printed and the session continues.
package dev.agenticfactory.library;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.List;

public final class LibraryCli {

    private LibraryCli() {
    }

    public static void main(String[] args) {
        run(System.in, System.out);
    }

    public static void run(InputStream in, PrintStream out) {
        LibraryService library = new LibraryService(new InMemoryLibraryRepository());
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.isBlank()) {
                    continue;
                }
                try {
                    out.println(execute(library, line.trim().split("\\s+")));
                } catch (LibraryException e) {
                    out.println("ERROR " + e.getMessage());
                }
            }
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    private static String execute(LibraryService library, String[] words) {
        return switch (words[0]) {
            case "member" -> {
                library.registerMember(words[1], rest(words));
                yield "OK member " + words[1];
            }
            case "book" -> {
                library.addBook(words[1], rest(words));
                yield "OK book " + words[1];
            }
            case "borrow" -> {
                Loan loan = library.borrow(words[1], words[2], LocalDate.parse(words[3]));
                yield "OK loan " + loan.isbn() + " due " + loan.dueDate();
            }
            case "return" -> {
                library.returnBook(words[1], LocalDate.parse(words[2]));
                yield "OK returned " + words[1];
            }
            case "loans" -> describeLoans(library.activeLoansOf(words[1]));
            default -> throw new LibraryException("unknown command " + words[0]);
        };
    }

    // Names and titles may contain spaces, so they take every word after the id.
    private static String rest(String[] words) {
        return String.join(" ", List.of(words).subList(2, words.length));
    }

    private static String describeLoans(List<Loan> loans) {
        if (loans.isEmpty()) {
            return "NO LOANS";
        }
        return String.join("\n", loans.stream()
                .map(loan -> "LOAN " + loan.isbn() + " due " + loan.dueDate())
                .toList());
    }
}

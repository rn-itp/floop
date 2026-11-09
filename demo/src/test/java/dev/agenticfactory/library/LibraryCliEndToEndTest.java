// ABOUTME: End-to-end tests that drive the library through its command-line entry point.
// ABOUTME: Feeds a script of commands on stdin and checks the printed output line by line.
package dev.agenticfactory.library;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import org.junit.jupiter.api.Test;

class LibraryCliEndToEndTest {

    private List<String> run(String script) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        LibraryCli.run(
                new ByteArrayInputStream(script.getBytes(StandardCharsets.UTF_8)),
                new PrintStream(out, true, StandardCharsets.UTF_8));
        return out.toString(StandardCharsets.UTF_8).lines().toList();
    }

    @Test
    void borrowAndReturnAWholeSession() {
        List<String> output = run("""
                member m-1 Ada
                book isbn-1 Dune
                borrow m-1 isbn-1 2026-03-01
                loans m-1
                return isbn-1 2026-03-05
                loans m-1
                """);

        assertEquals(List.of(
                "OK member m-1",
                "OK book isbn-1",
                "OK loan isbn-1 due 2026-03-15",
                "LOAN isbn-1 due 2026-03-15",
                "OK returned isbn-1",
                "NO LOANS"), output);
    }

    @Test
    void errorsArePrintedAndTheSessionContinues() {
        List<String> output = run("""
                borrow m-1 isbn-1 2026-03-01
                fly away
                member m-1 Ada
                """);

        assertEquals(List.of(
                "ERROR unknown member m-1",
                "ERROR unknown command fly",
                "OK member m-1"), output);
    }
}

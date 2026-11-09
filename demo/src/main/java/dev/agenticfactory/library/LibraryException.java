// ABOUTME: Raised when a library operation breaks a business rule.
// ABOUTME: The message is shown to the user as-is by the CLI.
package dev.agenticfactory.library;

public class LibraryException extends RuntimeException {

    public LibraryException(String message) {
        super(message);
    }
}

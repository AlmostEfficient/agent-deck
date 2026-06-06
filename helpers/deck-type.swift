// deck-type — inject text as synthesized Unicode keystrokes (no clipboard).
// Usage:
//   deck-type --file /path/to/text.txt
//   deck-type "literal text"
//   echo "text" | deck-type            (reads stdin)
//
// Requires Accessibility permission for the process that runs it
// (System Settings > Privacy & Security > Accessibility).
//
// Build:
//   swiftc -O -o deck-type deck-type.swift
//   codesign -s - -i com.raza.deck-type deck-type

import Foundation
import CoreGraphics
import ApplicationServices

func readInput() -> String? {
    let args = Array(CommandLine.arguments.dropFirst())
    if args.count >= 2 && args[0] == "--file" {
        return try? String(contentsOfFile: args[1], encoding: .utf8)
    }
    if let first = args.first, first != "-" {
        return args.joined(separator: " ")
    }
    // stdin
    let data = FileHandle.standardInput.readDataToEndOfFile()
    return String(data: data, encoding: .utf8)
}

// `deck-type --request` triggers the macOS Accessibility prompt and registers this
// binary in the Accessibility list, so the user only has to flip the toggle.
if CommandLine.arguments.dropFirst().first == "--request" {
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue(): true] as CFDictionary
    let trusted = AXIsProcessTrustedWithOptions(opts)
    print(trusted
        ? "deck-type: already trusted for Accessibility."
        : "deck-type: requested Accessibility — toggle deck-type ON in the panel that opened.")
    exit(trusted ? 0 : 0)
}

guard let text = readInput(), !text.isEmpty else {
    FileHandle.standardError.write("deck-type: no input text\n".data(using: .utf8)!)
    exit(2)
}

if !AXIsProcessTrusted() {
    FileHandle.standardError.write(
        "deck-type: not trusted for Accessibility. Grant this signed binary in System Settings > Privacy & Security > Accessibility.\n"
            .data(using: .utf8)!)
    exit(1)
}

let src = CGEventSource(stateID: .combinedSessionState)
// Chunk the UTF-16 view; CGEventKeyboardSetUnicodeString is reliable in small bursts.
let utf16 = Array(text.utf16)
let chunkSize = 8
var i = 0
while i < utf16.count {
    let end = min(i + chunkSize, utf16.count)
    var chunk = Array(utf16[i..<end])
    if let down = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: true) {
        down.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: &chunk)
        down.post(tap: .cghidEventTap)
    }
    if let up = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: false) {
        up.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: &chunk)
        up.post(tap: .cghidEventTap)
    }
    i = end
    usleep(1500)  // ~1.5ms between bursts; keeps fast targets from dropping chars
}

exit(0)

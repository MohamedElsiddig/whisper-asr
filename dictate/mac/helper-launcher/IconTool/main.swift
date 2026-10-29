// Whisper ASR Helper — build-time icon tool: compiled by ../build.sh together with
// ../../Sources/WhisperDictate/AppIcon.swift (the Whisper Dictate app's own renderer), so the helper's bundle gets
// the same Voice-bars app icon (Spotlight showed a blank one). Offscreen drawing only; never shipped in the bundle.
//   IconTool <dir>    writes <dir>/AppIcon.iconset and prints its path
import AppKit

@main struct IconTool {
    @MainActor static func main() {
        guard CommandLine.arguments.count == 2 else {
            FileHandle.standardError.write(Data("usage: IconTool <dir>\n".utf8))
            exit(2)
        }
        do { print(try AppIcon.writeIconset(into: CommandLine.arguments[1])) } catch {
            FileHandle.standardError.write(Data("IconTool: \(error)\n".utf8))
            exit(1)
        }
    }
}

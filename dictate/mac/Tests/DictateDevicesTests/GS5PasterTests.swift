// GS-5 (review S1): Paster.copy — Retry clean-up's copy-only path never loses the owner's clipboard.
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@MainActor @Suite struct GS5PasterCopyTests {
    func paster(_ pb: FakePasteboard) -> Paster {
        Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 100,
               sleep: { _ in try? await Task.sleep(nanoseconds: 60_000_000_000) })      // the restore stays pending
    }

    @Test func copyIsANormalEntryWithNoCommandV() throws {
        let pb = FakePasteboard(text: "owner")
        try paster(pb).copy("cleaned")
        #expect(pb.string == "cleaned" && !pb.lastTransient)
    }

    @Test func aRefusedCopyPutsBackWhatWasThere() {
        let pb = FakePasteboard(text: "owner")
        pb.refuseWrites = true
        #expect(throws: DictateError.self) { try paster(pb).copy("cleaned") }
        #expect(pb.string == "owner", "snapshot taken before the write")
    }

    @Test func aRefusedCopyDuringAPendingRestorePutsBackTheOwnersItems() async throws {
        let pb = FakePasteboard(text: "owner")
        let p = paster(pb)
        #expect(try await p.deliver("typed", restoreClipboard: true) == .pasted)
        #expect(pb.string == "typed" && p.pendingRestore != nil)
        pb.refuseWrites = true
        #expect(throws: DictateError.self) { try p.copy("cleaned") }
        #expect(pb.string == "owner", "the owner's clipboard, not our transient carrier")
        #expect(p.pendingRestore == nil)
    }
}

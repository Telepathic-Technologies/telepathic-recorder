import XCTest
@testable import TelepathicRecorder

final class StorageTests: XCTestCase {
    func testSessionRoundTripAndClock() throws {
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: parent) }
        let before = hostNS()
        let store = try SessionStore(parent: parent, metadata: ["participant": "test"])
        store.log(["type": "marker", "label": "test"])
        store.finish(state: "closed")
        let beforeLateWrite = try Data(contentsOf: store.directory.appendingPathComponent("events.jsonl"))
        store.log(["type": "late_callback"])
        XCTAssertEqual(try Data(contentsOf: store.directory.appendingPathComponent("events.jsonl")), beforeLateWrite)
        let row = try JSONSerialization.jsonObject(with: Data(contentsOf: store.directory.appendingPathComponent("events.jsonl"))) as! [String: Any]
        XCTAssertGreaterThanOrEqual((row["host_ns"] as! NSNumber).int64Value, before)
        let meta = try JSONSerialization.jsonObject(with: Data(contentsOf: store.directory.appendingPathComponent("session.json"))) as! [String: Any]
        XCTAssertEqual(meta["state"] as? String, "closed")
        XCTAssertEqual(meta["participant"] as? String, "test")
        let attributes = try FileManager.default.attributesOfItem(atPath: store.directory.path)
        XCTAssertEqual((attributes[.posixPermissions] as! NSNumber).intValue & 0o777, 0o700)
    }

    func testStorageFailureIsReported() throws {
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: parent) }
        let store = try SessionStore(parent: parent, metadata: [:])
        var reported = false
        store.onFailure = { _ in reported = true }
        store.append(Data([1]), to: "missing/subdirectory.jsonl")
        XCTAssertTrue(reported)
        XCTAssertTrue(store.failed)
        store.finish(state: "closed")
        let meta = try JSONSerialization.jsonObject(with: Data(contentsOf: store.directory.appendingPathComponent("session.json"))) as! [String: Any]
        XCTAssertEqual(meta["state"] as? String, "storage_error")
    }
}

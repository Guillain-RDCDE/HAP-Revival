import Foundation

/// A small, `Sendable` JSON value.
///
/// The player's replies are loosely typed: numbers arrive as strings
/// (`"frequency": "44100"`), single results are wrapped in a one-element list,
/// and some lists are wrapped twice (`getSoundSettings` answers `[[...]]`).
/// Decoding into fixed structs would turn every one of those surprises into a
/// lost page, so replies are read into this enum and picked apart leniently.
public enum JSON: Sendable, Equatable, Hashable {
    case null
    case bool(Bool)
    case number(Double)
    case string(String)
    case array([JSON])
    case object([String: JSON])

    // MARK: Accessors

    public subscript(key: String) -> JSON {
        if case .object(let dict) = self, let value = dict[key] { return value }
        return .null
    }

    public subscript(index: Int) -> JSON {
        if case .array(let items) = self, items.indices.contains(index) { return items[index] }
        return .null
    }

    public var isNull: Bool { if case .null = self { return true } else { return false } }

    public var object: [String: JSON]? {
        if case .object(let dict) = self { return dict }
        return nil
    }

    public var array: [JSON]? {
        if case .array(let items) = self { return items }
        return nil
    }

    /// A string, also accepting numbers and booleans as their text.
    public var string: String? {
        switch self {
        case .string(let s): return s
        case .number(let n):
            return n.rounded() == n && abs(n) < 1e15 ? String(Int64(n)) : String(n)
        case .bool(let b): return b ? "true" : "false"
        default: return nil
        }
    }

    /// A number, also accepting numeric strings (the player sends both).
    public var double: Double? {
        switch self {
        case .number(let n): return n
        case .string(let s): return Double(s.trimmingCharacters(in: .whitespaces))
        case .bool(let b): return b ? 1 : 0
        default: return nil
        }
    }

    public var int: Int? {
        guard let d = double, d.isFinite else { return nil }
        return Int(d)
    }

    public var bool: Bool? {
        switch self {
        case .bool(let b): return b
        case .string(let s): return ["true", "1", "yes", "on"].contains(s.lowercased())
        case .number(let n): return n != 0
        default: return nil
        }
    }

    public func string(_ key: String, default value: String = "") -> String { self[key].string ?? value }
    public func int(_ key: String, default value: Int = 0) -> Int { self[key].int ?? value }
    public func double(_ key: String, default value: Double = 0) -> Double { self[key].double ?? value }
}

// MARK: - Codable

extension JSON: Codable {
    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let b = try? c.decode(Bool.self) { self = .bool(b) }
        else if let n = try? c.decode(Double.self) { self = .number(n) }
        else if let s = try? c.decode(String.self) { self = .string(s) }
        else if let a = try? c.decode([JSON].self) { self = .array(a) }
        else if let o = try? c.decode([String: JSON].self) { self = .object(o) }
        else {
            throw DecodingError.dataCorruptedError(in: c, debugDescription: "unsupported JSON value")
        }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case .bool(let b): try c.encode(b)
        case .number(let n):
            if n.rounded() == n && abs(n) < 1e15 { try c.encode(Int64(n)) } else { try c.encode(n) }
        case .string(let s): try c.encode(s)
        case .array(let a): try c.encode(a)
        case .object(let o): try c.encode(o)
        }
    }
}

extension JSON: ExpressibleByStringLiteral, ExpressibleByIntegerLiteral, ExpressibleByFloatLiteral,
    ExpressibleByBooleanLiteral, ExpressibleByArrayLiteral, ExpressibleByDictionaryLiteral, ExpressibleByNilLiteral
{
    public init(stringLiteral value: String) { self = .string(value) }
    public init(integerLiteral value: Int) { self = .number(Double(value)) }
    public init(floatLiteral value: Double) { self = .number(value) }
    public init(booleanLiteral value: Bool) { self = .bool(value) }
    public init(arrayLiteral elements: JSON...) { self = .array(elements) }
    public init(dictionaryLiteral elements: (String, JSON)...) {
        self = .object(Dictionary(elements, uniquingKeysWith: { _, last in last }))
    }
    public init(nilLiteral: ()) { self = .null }
}

// MARK: - Bytes in, JSON out

public enum PayloadDecoding {
    /// Decode a response body, tolerating the player's mixed encodings
    /// (docs/16-gotchas.md §8).
    ///
    /// The player hands back whatever bytes its catalogue holds. Most of a reply
    /// is valid UTF-8, but a tag written in Latin-1 leaves a bare high byte in
    /// the middle of it (`Zé Roberto` with a raw 0xE9). A strict decode would
    /// lose the whole page over one character, `replacing` would corrupt the
    /// name, and decoding everything as Latin-1 would mojibake every correct
    /// name. So: strict UTF-8 first, and Latin-1 only for the bytes that fail.
    public static func text(from data: Data) -> String {
        if let strict = String(data: data, encoding: .utf8) { return strict }
        var scalars = String.UnicodeScalarView()
        let bytes = [UInt8](data)
        var i = 0
        while i < bytes.count {
            if let (scalar, length) = utf8Scalar(bytes, at: i) {
                scalars.append(scalar)
                i += length
            } else {
                // Not part of valid UTF-8: it is what a Latin-1 tag left behind.
                scalars.append(Unicode.Scalar(bytes[i]))
                i += 1
            }
        }
        return String(scalars)
    }

    /// One well-formed UTF-8 sequence starting at `i`, or nil.
    static func utf8Scalar(_ bytes: [UInt8], at i: Int) -> (Unicode.Scalar, Int)? {
        let b = bytes[i]
        if b < 0x80 { return (Unicode.Scalar(b), 1) }
        let extra: Int
        var value: UInt32
        switch b {
        case 0xC2...0xDF: extra = 1; value = UInt32(b & 0x1F)
        case 0xE0...0xEF: extra = 2; value = UInt32(b & 0x0F)
        case 0xF0...0xF4: extra = 3; value = UInt32(b & 0x07)
        default: return nil
        }
        guard i + extra < bytes.count else { return nil }
        for k in 1...extra {
            let cb = bytes[i + k]
            guard cb & 0xC0 == 0x80 else { return nil }
            value = (value << 6) | UInt32(cb & 0x3F)
        }
        if extra == 2 && value < 0x800 { return nil }
        if extra == 3 && (value < 0x10000 || value > 0x10FFFF) { return nil }
        guard let scalar = Unicode.Scalar(value) else { return nil }
        return (scalar, extra + 1)
    }

    public static func json(from data: Data) throws -> JSON {
        let text = text(from: data)
        do {
            return try JSONDecoder().decode(JSON.self, from: Data(text.utf8))
        } catch {
            throw HAPError.decoding("not JSON: \(text.prefix(160))")
        }
    }

    public static func data(from json: JSON) -> Data {
        (try? JSONEncoder().encode(json)) ?? Data("null".utf8)
    }
}

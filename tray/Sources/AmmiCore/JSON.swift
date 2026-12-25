import Foundation

/// Reads the hub's answers without trusting their shape: a field that is missing or of another kind is nil, never an error.
/// A hub that is older or newer than this app must still show what it can.
public struct J {
    public let value: Any?
    public init(_ value: Any?) { self.value = value is NSNull ? nil : value }
    public init(data: Data) throws { self.init(try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])) }

    public subscript(_ key: String) -> J { J((value as? [String: Any])?[key]) }
    public var string: String? { value as? String }
    public var strings: [String] { array.compactMap(\.string) }
    /// A number, never a boolean (Foundation holds both as NSNumber).
    public var double: Double? { number?.doubleValue }
    public var int: Int? { number.flatMap { let d = $0.doubleValue; return d.isFinite && abs(d) < 9e15 ? Int(d) : nil } }
    public var bool: Bool? { (value as? NSNumber).flatMap { CFGetTypeID($0) == CFBooleanGetTypeID() ? $0.boolValue : nil } }
    public var array: [J] { (value as? [Any])?.map(J.init) ?? [] }
    public var keys: [String] { (value as? [String: Any]).map { Array($0.keys) } ?? [] }
    public var exists: Bool { value != nil }
    private var number: NSNumber? { (value as? NSNumber).flatMap { CFGetTypeID($0) == CFBooleanGetTypeID() ? nil : $0 } }
}
